from __future__ import annotations

import asyncio
import json
import logging
import os
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import FastAPI, Header, HTTPException, Path, Query, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from api_account_visibility import _require_user_id
from publish_governance import decide_myweb_report_publish, history_retention_window_utc
from response_microcache import get_or_compute
from supabase_client import sb_get
from analysis_summary_reader import get_myweb_home_summary_from_artifacts
from input_summary_reader import get_input_summary_snapshot
from emlis_context_anchor_service import sanitize_content_json_for_public_read
from kokoro_weather_service import (
    build_current_kokoro_weather,
    build_live_kokoro_weather,
    build_live_kokoro_weather_revisions,
    with_previous_available,
)
from api_analysis_reports import _is_kokoro_weather_report_row

try:
    from subscription import SubscriptionTier  # type: ignore
    from subscription_store import get_subscription_tier_for_user  # type: ignore
except Exception:  # pragma: no cover
    SubscriptionTier = None  # type: ignore
    get_subscription_tier_for_user = None  # type: ignore

logger = logging.getLogger("myweb_reads_api")
JST = timezone(timedelta(hours=9))
MYWEB_HOME_SUMMARY_CACHE_TTL_SECONDS = 10.0
ANALYSIS_REPORTS_READ_TABLE = (
    os.getenv("COCOLON_ANALYSIS_REPORTS_READ_TABLE")
    or os.getenv("ANALYSIS_REPORTS_READ_TABLE")
    or os.getenv("COCOLON_MYWEB_REPORTS_READ_TABLE")
    or os.getenv("MYWEB_REPORTS_READ_TABLE")
    or "analysis_reports"
).strip() or "analysis_reports"
MYWEB_WEEKLY_DAYS_ALLOW_COMPUTED_FALLBACK = str(
    os.getenv("MYWEB_WEEKLY_DAYS_ALLOW_COMPUTED_FALLBACK", "false") or "false"
).strip().lower() in {"1", "true", "yes", "y", "on"}

STRENGTH_SCORE: Dict[str, int] = {"weak": 1, "medium": 2, "strong": 3}
JP_TO_KEY: Dict[str, str] = {
    "喜び": "joy",
    "悲しみ": "sadness",
    "不安": "anxiety",
    "怒り": "anger",
    "平穏": "calm",
}
EMOTION_KEYS: Tuple[str, ...] = ("joy", "sadness", "anxiety", "anger", "calm")
SELF_INSIGHT_LABELS = {"自己理解", "SelfInsight"}


class MyWebWeeklySummary(BaseModel):
    count: int = 0
    top: List[List[Any]] = Field(default_factory=list)
    error: str = ""


class MyWebMonthlySummary(BaseModel):
    count: int = 0
    error: str = ""


class MyWebInputStatusSummary(BaseModel):
    today_count: int = 0
    week_count: int = 0
    month_count: int = 0
    streak_days: int = 0
    last_input_at: Optional[str] = None
    error: str = ""


class MyWebHomeSummaryResponse(BaseModel):
    status: str = "ok"
    weekly: MyWebWeeklySummary
    monthly: MyWebMonthlySummary
    input_status: MyWebInputStatusSummary = Field(default_factory=MyWebInputStatusSummary)
    # Additive Phase 1 field for the Analysis top "今のこころグラフ" card.
    # Existing clients can ignore this field safely.
    current_weather: Dict[str, Any] = Field(default_factory=dict)


class MyWebWeeklyDay(BaseModel):
    dateKey: str
    label: str
    joy: int = 0
    sadness: int = 0
    anxiety: int = 0
    anger: int = 0
    calm: int = 0
    dominantKey: Optional[str] = None


class MyWebWeeklyDaysResponse(BaseModel):
    status: str = "ok"
    report_id: str
    source: str = "computed"
    days: List[MyWebWeeklyDay] = Field(default_factory=list)


def _pick_rows(resp) -> List[Dict[str, Any]]:
    try:
        data = resp.json()
    except Exception:
        return []
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        return [data]
    return []


def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        return int(value or default)
    except Exception:
        return int(default)


def _parse_iso(value: str) -> datetime:
    s = str(value or "").strip()
    if not s:
        raise ValueError("missing datetime")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


async def _resolve_viewer_tier(user_id: str) -> str:
    tier_str = "free"
    if user_id and SubscriptionTier is not None and get_subscription_tier_for_user is not None:
        try:
            tier_enum = await get_subscription_tier_for_user(user_id, default=SubscriptionTier.FREE)
            tier_str = tier_enum.value if hasattr(tier_enum, "value") else str(tier_enum)
        except Exception:
            tier_str = "free"
    return str(tier_str or "free")


def _jst_week_range_for_now() -> Tuple[str, str]:
    now_jst = _now_utc().astimezone(JST)
    end_jst = now_jst.replace(hour=23, minute=59, second=59, microsecond=999000)
    start_jst = (end_jst - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    return (
        start_jst.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        end_jst.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
    )


def _jst_month_range_for_now() -> Tuple[str, str]:
    now_jst = _now_utc().astimezone(JST)
    start_jst = datetime(now_jst.year, now_jst.month, 1, tzinfo=JST)
    if now_jst.month == 12:
        next_jst = datetime(now_jst.year + 1, 1, 1, tzinfo=JST)
    else:
        next_jst = datetime(now_jst.year, now_jst.month + 1, 1, tzinfo=JST)
    return (
        start_jst.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        next_jst.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
    )


async def _fetch_emotions(
    user_id: str,
    *,
    select: str,
    start_iso: str,
    end_iso: str,
    end_op: str = "lte",
    include_secret: bool = True,
    ascending: bool = False,
    limit: int = 5000,
) -> List[Dict[str, Any]]:
    clauses = [
        f"created_at.gte.{start_iso}",
        f"created_at.{end_op}.{end_iso}",
    ]
    if not include_secret:
        clauses.append("is_secret.eq.false")

    resp = await sb_get(
        "/rest/v1/emotions",
        params={
            "select": select,
            "user_id": f"eq.{user_id}",
            "and": f"({','.join(clauses)})",
            "order": f"created_at.{'asc' if ascending else 'desc'}",
            "limit": str(max(1, int(limit or 5000))),
        },
        timeout=8.0,
    )
    if resp.status_code >= 300:
        logger.warning("emotions select failed: %s %s", resp.status_code, (resp.text or "")[:800])
        raise HTTPException(status_code=502, detail="Failed to load emotions")
    return _pick_rows(resp)


def _summarize_weekly(rows: List[Dict[str, Any]]) -> MyWebWeeklySummary:
    counter: Counter[str] = Counter()
    for row in rows:
        emotions = row.get("emotions") if isinstance(row.get("emotions"), list) else []
        for value in emotions:
            token = str(value or "").strip()
            if token:
                counter[token] += 1
    top = [[name, count] for name, count in counter.most_common(3)]
    return MyWebWeeklySummary(count=len(rows), top=top, error="")


def _normalize_content_json(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return sanitize_content_json_for_public_read(raw)
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
            return sanitize_content_json_for_public_read(data) if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def _map_key(value: Any) -> Optional[str]:
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw in JP_TO_KEY:
        return JP_TO_KEY[raw]
    if raw in EMOTION_KEYS:
        return raw
    return None


def _normalize_saved_days(raw_days: Any) -> List[MyWebWeeklyDay]:
    if not isinstance(raw_days, list):
        return []
    out: List[MyWebWeeklyDay] = []
    for item in raw_days:
        if not isinstance(item, dict):
            continue
        out.append(
            MyWebWeeklyDay(
                dateKey=str(item.get("dateKey") or item.get("date_key") or ""),
                label=str(item.get("label") or ""),
                joy=_coerce_int(item.get("joy")),
                sadness=_coerce_int(item.get("sadness")),
                anxiety=_coerce_int(item.get("anxiety")),
                anger=_coerce_int(item.get("anger")),
                calm=_coerce_int(item.get("calm")),
                dominantKey=(str(item.get("dominantKey") or item.get("dominant_key") or "").strip() or None),
            )
        )
    return out


def _extract_saved_days(content_json: Dict[str, Any]) -> List[MyWebWeeklyDay]:
    candidates: List[Any] = []
    candidates.append(content_json.get("days"))
    standard_report = content_json.get("standardReport") if isinstance(content_json.get("standardReport"), dict) else {}
    standard_report_alt = content_json.get("standard_report") if isinstance(content_json.get("standard_report"), dict) else {}
    features = standard_report.get("features") if isinstance(standard_report.get("features"), dict) else {}
    features_alt = standard_report_alt.get("features") if isinstance(standard_report_alt.get("features"), dict) else {}
    candidates.append(features.get("days"))
    candidates.append(features_alt.get("days"))
    for raw in candidates:
        days = _normalize_saved_days(raw)
        if days:
            return days
    return []


def _build_days_from_rows(rows: List[Dict[str, Any]]) -> List[MyWebWeeklyDay]:
    buckets: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        try:
            created = _parse_iso(str(row.get("created_at") or "")).astimezone(JST)
        except Exception:
            continue
        date_key = f"{created.year}-{created.month:02d}-{created.day:02d}"
        label = f"{created.month}/{created.day}"
        bucket = buckets.setdefault(
            date_key,
            {
                "dateKey": date_key,
                "label": label,
                "sortKey": created.replace(hour=0, minute=0, second=0, microsecond=0),
                "joy": 0,
                "sadness": 0,
                "anxiety": 0,
                "anger": 0,
                "calm": 0,
            },
        )

        details = row.get("emotion_details") if isinstance(row.get("emotion_details"), list) else None
        if not isinstance(details, list):
            emotions = row.get("emotions") if isinstance(row.get("emotions"), list) else []
            details = [{"type": token, "strength": "medium"} for token in emotions]

        for item in details:
            if not isinstance(item, dict):
                continue
            t = str(item.get("type") or "").strip()
            if t in SELF_INSIGHT_LABELS:
                continue
            key = _map_key(t)
            if not key:
                continue
            weight = STRENGTH_SCORE.get(str(item.get("strength") or "").strip(), 0)
            bucket[key] += weight

    ordered = sorted(buckets.values(), key=lambda x: x["sortKey"])
    out: List[MyWebWeeklyDay] = []
    for bucket in ordered:
        dominant_key: Optional[str] = None
        max_val = 0
        for key in EMOTION_KEYS:
            val = _coerce_int(bucket.get(key))
            if val > max_val:
                max_val = val
                dominant_key = key if val > 0 else None
        out.append(
            MyWebWeeklyDay(
                dateKey=str(bucket.get("dateKey") or ""),
                label=str(bucket.get("label") or ""),
                joy=_coerce_int(bucket.get("joy")),
                sadness=_coerce_int(bucket.get("sadness")),
                anxiety=_coerce_int(bucket.get("anxiety")),
                anger=_coerce_int(bucket.get("anger")),
                calm=_coerce_int(bucket.get("calm")),
                dominantKey=dominant_key,
            )
        )
    return out


async def _fetch_myweb_report_row(user_id: str, report_id: str, *, tier_str: str) -> Dict[str, Any]:
    resp = await sb_get(
        f"/rest/v1/{ANALYSIS_REPORTS_READ_TABLE}",
        params={
            "select": "id,report_type,period_start,period_end,content_json",
            "id": f"eq.{report_id}",
            "user_id": f"eq.{user_id}",
            "limit": "1",
        },
        timeout=8.0,
    )
    if resp.status_code >= 300:
        logger.warning("myweb_reports select failed: %s %s", resp.status_code, (resp.text or "")[:800])
        raise HTTPException(status_code=502, detail="Failed to load MyWeb report")
    rows = _pick_rows(resp)
    if not rows:
        raise HTTPException(status_code=404, detail="MyWeb report not found")
    published_row = decide_myweb_report_publish(rows[0], tier_str=tier_str)
    if not published_row:
        raise HTTPException(status_code=404, detail="MyWeb report not found")
    return published_row


def _input_status_from_payload(payload: Dict[str, Any]) -> MyWebInputStatusSummary:
    raw = payload if isinstance(payload, dict) else {}
    return MyWebInputStatusSummary(
        today_count=_coerce_int(raw.get("today_count")),
        week_count=_coerce_int(raw.get("week_count")),
        month_count=_coerce_int(raw.get("month_count")),
        streak_days=_coerce_int(raw.get("streak_days")),
        last_input_at=(str(raw.get("last_input_at") or "").strip() or None),
        error="",
    )


async def get_myweb_home_summary_payload_for_user(user_id: str) -> Dict[str, Any]:
    uid = str(user_id or "").strip()
    if not uid:
        return jsonable_encoder(
            MyWebHomeSummaryResponse(
                weekly=MyWebWeeklySummary(error="missing_user_id"),
                monthly=MyWebMonthlySummary(error="missing_user_id"),
                input_status=MyWebInputStatusSummary(error="missing_user_id"),
                current_weather={
                    "status": "error",
                    "period_mode": "today_jst",
                    "label": "今のこころグラフ",
                    "error": "missing_user_id",
                },
            )
        )

    async def _build_payload() -> Dict[str, Any]:
        analysis_summary_task = get_myweb_home_summary_from_artifacts(uid)
        input_status_task = get_input_summary_snapshot(uid)
        current_weather_task = build_current_kokoro_weather(uid)

        analysis_summary_res, input_status_res, current_weather_res = await asyncio.gather(
            analysis_summary_task,
            input_status_task,
            current_weather_task,
            return_exceptions=True,
        )

        if isinstance(analysis_summary_res, Exception):
            logger.warning(
                "myweb home summary: artifact summary load failed user_id=%s err=%r",
                uid,
                analysis_summary_res,
            )
            weekly = MyWebWeeklySummary(error="failed_to_load_weekly_summary")
            monthly = MyWebMonthlySummary(error="failed_to_load_monthly_summary")
        else:
            weekly_raw = analysis_summary_res.get("weekly") if isinstance(analysis_summary_res, dict) else {}
            monthly_raw = analysis_summary_res.get("monthly") if isinstance(analysis_summary_res, dict) else {}
            weekly = MyWebWeeklySummary(
                count=_coerce_int((weekly_raw or {}).get("count"), 0),
                top=list((weekly_raw or {}).get("top") or []),
                error=str((weekly_raw or {}).get("error") or "").strip(),
            )
            monthly = MyWebMonthlySummary(
                count=_coerce_int((monthly_raw or {}).get("count"), 0),
                error=str((monthly_raw or {}).get("error") or "").strip(),
            )

        if isinstance(input_status_res, Exception):
            logger.warning(
                "myweb home summary: input status load failed user_id=%s err=%r",
                uid,
                input_status_res,
            )
            input_status = MyWebInputStatusSummary(error="failed_to_load_input_status")
        else:
            input_status = _input_status_from_payload(input_status_res)

        if isinstance(current_weather_res, Exception):
            logger.warning(
                "myweb home summary: current weather load failed user_id=%s err=%r",
                uid,
                current_weather_res,
            )
            current_weather = {
                "status": "error",
                "period_mode": "today_jst",
                "label": "今のこころグラフ",
                "error": "failed_to_load_current_weather",
            }
        else:
            current_weather = current_weather_res if isinstance(current_weather_res, dict) else {}

        current_weather = with_previous_available(
            current_weather,
            previous_available=bool(input_status.last_input_at),
        )

        return jsonable_encoder(
            MyWebHomeSummaryResponse(
                weekly=weekly,
                monthly=monthly,
                input_status=input_status,
                current_weather=current_weather,
            )
        )

    return await get_or_compute(
        f"myweb_home_summary:{uid}",
        MYWEB_HOME_SUMMARY_CACHE_TTL_SECONDS,
        _build_payload,
    )



# Current-vocabulary aliases. DB/table names stay MyWeb-compatible until the DB rename phase.
AnalysisWeeklySummary = MyWebWeeklySummary
AnalysisMonthlySummary = MyWebMonthlySummary
AnalysisInputStatusSummary = MyWebInputStatusSummary
AnalysisHomeSummaryResponse = MyWebHomeSummaryResponse
AnalysisWeeklyDay = MyWebWeeklyDay
AnalysisWeeklyDaysResponse = MyWebWeeklyDaysResponse
get_analysis_home_summary_payload_for_user = get_myweb_home_summary_payload_for_user
_fetch_analysis_report_row = _fetch_myweb_report_row


def register_analysis_read_routes(app: FastAPI) -> None:
    """Register current Analysis read routes on the given FastAPI app."""

    @app.get("/analysis/kokoro-weather")
    async def get_analysis_kokoro_weather(
        response: Response,
        period: Literal["today", "week", "month"] = "today",
        anchor: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
        revisions_only: bool = False,
        include_records: bool = False,
        start_date: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
        end_date: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> Dict[str, Any]:
        me = await _require_user_id(authorization)
        now = _now_utc()
        tier = await _resolve_viewer_tier(me)
        bounds = history_retention_window_utc(tier, now_utc=now)
        response.headers["Cache-Control"] = "private, no-store"
        try:
            selected_range = None
            if start_date is not None or end_date is not None:
                if not (start_date and end_date and include_records and period == "month"
                        and anchor is None and not revisions_only):
                    raise ValueError("a weather export needs two dates")
                selected_range = date.fromisoformat(start_date), date.fromisoformat(end_date)
            if revisions_only:
                if anchor is not None or include_records:
                    raise ValueError("revisions do not include dated records")
                return await build_live_kokoro_weather_revisions(
                    me, now_utc=now, history_start_utc=bounds.get("start_utc")
                )
            return await build_live_kokoro_weather(
                me, period=period, anchor=anchor, now_utc=now, history_start_utc=bounds.get("start_utc"),
                include_records=include_records, selected_range=selected_range,
            )
        except PermissionError:
            raise HTTPException(status_code=403, detail="history_retention")
        except (ValueError, OverflowError):
            raise HTTPException(status_code=422, detail="invalid_weather_period")
        except Exception:
            logger.warning("failed to load live kokoro weather", exc_info=False)
            raise HTTPException(status_code=503, detail="failed_to_load_kokoro_weather")

    @app.get("/analysis/home-summary", response_model=AnalysisHomeSummaryResponse)
    async def get_analysis_home_summary(
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> AnalysisHomeSummaryResponse:
        me = await _require_user_id(authorization)
        payload = await get_myweb_home_summary_payload_for_user(me)
        return AnalysisHomeSummaryResponse(**payload)

    @app.get("/analysis/reports/{report_id}/weekly-days", response_model=AnalysisWeeklyDaysResponse)
    async def get_analysis_report_weekly_days(
        report_id: str = Path(..., min_length=1),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> AnalysisWeeklyDaysResponse:
        me = await _require_user_id(authorization)
        tier_str = await _resolve_viewer_tier(me)
        row = await _fetch_myweb_report_row(me, str(report_id or "").strip(), tier_str=tier_str)
        report_type = str(row.get("report_type") or "").strip().lower()
        if report_type != "weekly":
            raise HTTPException(status_code=400, detail="weekly report only")
        if not _is_kokoro_weather_report_row(row):
            raise HTTPException(status_code=404, detail="Kokoro weather report not found")

        content_json = _normalize_content_json(row.get("content_json"))
        saved_days = _extract_saved_days(content_json)
        if saved_days:
            return AnalysisWeeklyDaysResponse(
                report_id=str(row.get("id") or report_id),
                source="saved",
                days=saved_days,
            )

        return AnalysisWeeklyDaysResponse(
            report_id=str(row.get("id") or report_id),
            source="artifact_missing",
            days=[],
        )



def register_myweb_read_routes(app: FastAPI) -> None:
    """Legacy MyWeb registrar kept for direct legacy imports."""
    register_analysis_read_routes(app)


__all__ = [
    "AnalysisWeeklySummary",
    "AnalysisMonthlySummary",
    "AnalysisInputStatusSummary",
    "AnalysisHomeSummaryResponse",
    "AnalysisWeeklyDay",
    "AnalysisWeeklyDaysResponse",
    "MyWebWeeklySummary",
    "MyWebMonthlySummary",
    "MyWebInputStatusSummary",
    "MyWebHomeSummaryResponse",
    "MyWebWeeklyDay",
    "MyWebWeeklyDaysResponse",
    "get_analysis_home_summary_payload_for_user",
    "get_myweb_home_summary_payload_for_user",
    "register_analysis_read_routes",
    "register_myweb_read_routes",
]
