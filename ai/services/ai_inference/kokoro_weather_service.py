from __future__ import annotations

import hashlib
import json
import logging
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from supabase_client import sb_get

logger = logging.getLogger("kokoro_weather_service")
JST = timezone(timedelta(hours=9))
DAY = timedelta(days=1)
COMPARISON_RECENT_LIMIT = 33

EMOTION_KEYS: Tuple[str, ...] = ("joy", "sadness", "anxiety", "anger", "calm")
KEY_TO_JP = {"joy": "喜び", "sadness": "悲しみ", "anxiety": "不安", "anger": "怒り", "calm": "平穏"}
JP_TO_KEY = {v: k for k, v in KEY_TO_JP.items()}
STRENGTH_SCORE = {"weak": 1, "medium": 2, "strong": 3}

LABEL_CURRENT_WEATHER = "今のこころグラフ"
EMPTY_TITLE = "今日はまだ観測がありません"
EMPTY_ACTION_LABEL = "前回のこころグラフを見る"

WEATHER_LABELS = {
    "clear": "ひらけ気味",
    "partly_cloudy": "うすぐもり",
    "cloudy": "くもり",
    "soft_rain": "しっとり",
    "windy": "風あり",
    "mixed": "変化多め",
    "unknown": "観測少なめ",
}
BUCKET_DEFS: Tuple[Tuple[str, str, int, int], ...] = (
    ("late_night", "深夜", 0, 6),
    ("morning", "朝", 6, 12),
    ("daytime", "昼", 12, 18),
    ("night", "夜", 18, 24),
)

TEMPERATURE_SPREAD_THRESHOLD = 6.0
TRANSITION_COUNT_THRESHOLD = 2
TOP2_MIN_SHARE_FOR_MIX = 15
TOP2_MAX_GAP_FOR_MIX = 15
PEAK_BUCKET_SHARE_THRESHOLD = 0.50
PEAK_BUCKET_MIN_INPUTS = 3


def _round1(value: Any) -> float:
    try:
        return round(float(value), 1)
    except Exception:
        return 0.0


def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        if value is None:
            return int(default)
        if isinstance(value, bool):
            return int(value)
        return int(round(float(value)))
    except Exception:
        return int(default)


def _clamp(value: float, low: float, high: float) -> float:
    return max(float(low), min(float(high), float(value)))


def _format_degree(value: Any) -> str:
    n = _round1(value)
    return f"{int(n)}°" if float(n).is_integer() else f"{n:.1f}°"


def _parse_iso_utc(value: Any) -> Optional[datetime]:
    s = str(value or "").strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _iso_z(dt: datetime) -> str:
    value = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _iso_jst(dt: datetime) -> str:
    value = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    return value.astimezone(JST).isoformat()


def get_today_jst_period(now_utc: Optional[datetime] = None) -> Tuple[datetime, datetime]:
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    now_jst = now.astimezone(JST)
    start_jst = datetime(now_jst.year, now_jst.month, now_jst.day, tzinfo=JST)
    return start_jst.astimezone(timezone.utc), now


def _period_payload(start_utc: datetime, end_utc: datetime) -> Dict[str, Any]:
    return {
        "start": _iso_jst(start_utc),
        "end": _iso_jst(end_utc),
        "start_utc": _iso_z(start_utc),
        "end_utc": _iso_z(end_utc),
    }


def build_no_observation_current_weather(
    *,
    start_utc: Optional[datetime] = None,
    end_utc: Optional[datetime] = None,
    previous_available: bool = False,
) -> Dict[str, Any]:
    if start_utc is None or end_utc is None:
        start_utc, end_utc = get_today_jst_period()
    return {
        "status": "no_observation",
        "period_mode": "today_jst",
        "label": LABEL_CURRENT_WEATHER,
        "period": _period_payload(start_utc, end_utc),
        "empty_title": EMPTY_TITLE,
        "empty_action_label": EMPTY_ACTION_LABEL,
        "previous_available": bool(previous_available),
    }


def build_error_current_weather(
    *,
    start_utc: Optional[datetime] = None,
    end_utc: Optional[datetime] = None,
    error: str = "failed_to_load_current_weather",
) -> Dict[str, Any]:
    if start_utc is None or end_utc is None:
        start_utc, end_utc = get_today_jst_period()
    return {
        "status": "error",
        "period_mode": "today_jst",
        "label": LABEL_CURRENT_WEATHER,
        "period": _period_payload(start_utc, end_utc),
        "error": str(error or "failed_to_load_current_weather"),
        "empty_title": EMPTY_TITLE,
        "empty_action_label": EMPTY_ACTION_LABEL,
        "previous_available": False,
    }


def with_previous_available(current_weather: Dict[str, Any], previous_available: bool) -> Dict[str, Any]:
    out = dict(current_weather or {})
    if str(out.get("status") or "") == "no_observation":
        out["previous_available"] = bool(previous_available)
    return out


def _map_emotion_key(value: Any) -> Optional[str]:
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw in JP_TO_KEY:
        return JP_TO_KEY[raw]
    if raw in EMOTION_KEYS:
        return raw
    return None


def _normalize_details(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    details = row.get("emotion_details") if isinstance(row.get("emotion_details"), list) else None
    if isinstance(details, list) and details:
        return [item for item in details if isinstance(item, dict)]
    emotions = row.get("emotions") if isinstance(row.get("emotions"), list) else []
    return [{"type": token} for token in emotions if str(token or "").strip()]


def _row_emotion_selection(row: Dict[str, Any]) -> Dict[str, Optional[str]]:
    selected: Dict[str, Optional[str]] = {}
    for item in _normalize_details(row):
        key = _map_emotion_key(item.get("type") or item.get("emotion") or item.get("key"))
        if not key:
            continue
        selected.setdefault(key, None)
        strength = str(item.get("strength") or item.get("level") or "").strip().lower()
        # Legacy aliases can repeat a selection. Keep the strongest explicit
        # choice, independent of the chart's fallback for an unstated strength.
        if STRENGTH_SCORE.get(strength, 0) > STRENGTH_SCORE.get(selected[key] or "", 0):
            selected[key] = strength
    return selected


def _row_emotion_weights(row: Dict[str, Any]) -> Dict[str, int]:
    selected = _row_emotion_selection(row)
    return {key: STRENGTH_SCORE[selected[key] or "medium"] if key in selected else 0 for key in EMOTION_KEYS}


def _dominant_key_from_weights(weights: Dict[str, int]) -> Optional[str]:
    best_key: Optional[str] = None
    best_value = 0
    for key in EMOTION_KEYS:
        value = int(weights.get(key) or 0)
        if value > best_value:
            best_key = key
            best_value = value
    return best_key if best_value > 0 else None


def _row_temperature(weights: Dict[str, int]) -> Optional[float]:
    total = sum(int(weights.get(key) or 0) for key in EMOTION_KEYS)
    if total <= 0:
        return None
    active_count = sum(1 for key in EMOTION_KEYS if int(weights.get(key) or 0) > 0)
    return _round1(_clamp(12.0 + (total * 3.0) + max(0, active_count - 1) * 1.5, 8.0, 32.0))


def _bucket_key_for_created_at(value: Any) -> Optional[str]:
    dt = _parse_iso_utc(value)
    if dt is None:
        return None
    hour = dt.astimezone(JST).hour
    for key, _label, start, end in BUCKET_DEFS:
        if start <= hour < end:
            return key
    return None


def _bucket_label(bucket_key: str) -> str:
    for key, label, _start, _end in BUCKET_DEFS:
        if key == bucket_key:
            return label
    return "時間帯"


def _share_pct(totals: Dict[str, int]) -> Dict[str, int]:
    total_all = sum(int(totals.get(key) or 0) for key in EMOTION_KEYS)
    if total_all <= 0:
        return {key: 0 for key in EMOTION_KEYS}
    return {key: int(round((int(totals.get(key) or 0) / total_all) * 100)) for key in EMOTION_KEYS}


def _transition_count(row_dominants: Iterable[Optional[str]]) -> int:
    count = 0
    prev: Optional[str] = None
    for item in row_dominants:
        key = str(item or "").strip() or None
        if not key:
            continue
        if prev is not None and key != prev:
            count += 1
        prev = key
    return count


def _top_pairs(share_pct: Dict[str, int]) -> List[Tuple[str, int]]:
    return sorted(((key, int(share_pct.get(key) or 0)) for key in EMOTION_KEYS), key=lambda item: item[1], reverse=True)


def _is_mixed(share_pct: Dict[str, int]) -> bool:
    pairs = _top_pairs(share_pct)
    if len(pairs) < 2:
        return False
    _top_key, top1 = pairs[0]
    _second_key, top2 = pairs[1]
    return top2 >= TOP2_MIN_SHARE_FOR_MIX and (top1 - top2) <= TOP2_MAX_GAP_FOR_MIX


def _classify_weather(
    *,
    share_pct: Dict[str, int],
    transition_count: int,
    temperature_spread: float,
    input_count: int,
) -> Tuple[str, str]:
    if input_count <= 0:
        return "unknown", WEATHER_LABELS["unknown"]
    pairs = _top_pairs(share_pct)
    dominant_key, dominant_share = pairs[0] if pairs else ("", 0)
    if _is_mixed(share_pct):
        return "mixed", WEATHER_LABELS["mixed"]
    if transition_count >= TRANSITION_COUNT_THRESHOLD or temperature_spread >= 8.0:
        return "windy", WEATHER_LABELS["windy"]
    if dominant_key == "calm" and dominant_share >= 45 and temperature_spread <= 5.0:
        return "clear", WEATHER_LABELS["clear"]
    if dominant_key in {"calm", "joy"}:
        return "partly_cloudy", WEATHER_LABELS["partly_cloudy"]
    if dominant_key == "sadness" and dominant_share >= 45 and temperature_spread <= 5.0:
        return "soft_rain", WEATHER_LABELS["soft_rain"]
    return "cloudy", WEATHER_LABELS["cloudy"]


def _build_observation_memo(
    *,
    temperature_high: float,
    temperature_low: float,
    transition_count: int,
    share_pct: Dict[str, int],
    bucket_counts: Dict[str, int],
    input_count: int,
) -> Dict[str, Any]:
    temperature_spread = _round1(temperature_high - temperature_low)
    memo_score = 0
    reasons: List[str] = []
    if temperature_spread >= TEMPERATURE_SPREAD_THRESHOLD:
        memo_score += 1
        reasons.append("spread")
    if transition_count >= TRANSITION_COUNT_THRESHOLD:
        memo_score += 1
        reasons.append("transition")
    if _is_mixed(share_pct):
        memo_score += 1
        reasons.append("mixed")
    peak_bucket_key = None
    if input_count > 0 and bucket_counts:
        peak_bucket_key, peak_count = max(bucket_counts.items(), key=lambda item: item[1])
        peak_bucket_share = float(peak_count) / float(max(1, input_count))
        if peak_bucket_share >= PEAK_BUCKET_SHARE_THRESHOLD and input_count >= PEAK_BUCKET_MIN_INPUTS:
            memo_score += 1
            reasons.append("peak_bucket")
    visible = memo_score >= 2
    if not visible:
        return {"visible": False, "label": "", "detail": "", "score": memo_score, "reasons": reasons}
    if "spread" in reasons:
        detail = "大きなゆらぎを観測しました。"
    elif "transition" in reasons:
        detail = "気持ちの切り替わりが多く見えていました。"
    elif "mixed" in reasons:
        detail = "複数の気持ちが近い強さで重なっていました。"
    elif peak_bucket_key:
        detail = f"{_bucket_label(peak_bucket_key)}にこころの動きが大きく見えていました。"
    else:
        detail = "流れの変化が見えていました。"
    return {"visible": True, "label": "観測メモあり", "detail": detail, "score": memo_score, "reasons": reasons}


def build_current_kokoro_weather_from_rows(
    rows: List[Dict[str, Any]],
    *,
    start_utc: Optional[datetime] = None,
    end_utc: Optional[datetime] = None,
    previous_available: bool = False,
) -> Dict[str, Any]:
    if start_utc is None or end_utc is None:
        start_utc, end_utc = get_today_jst_period()
    usable_rows = [row for row in rows or [] if isinstance(row, dict)]
    if not usable_rows:
        return build_no_observation_current_weather(start_utc=start_utc, end_utc=end_utc, previous_available=previous_available)

    totals = {key: 0 for key in EMOTION_KEYS}
    row_dominants: List[Optional[str]] = []
    row_temperatures: List[float] = []
    bucket_counts: Counter[str] = Counter()
    for row in usable_rows:
        weights = _row_emotion_weights(row)
        dominant = _dominant_key_from_weights(weights)
        if dominant:
            row_dominants.append(dominant)
        temp = _row_temperature(weights)
        if temp is not None:
            row_temperatures.append(temp)
        for key in EMOTION_KEYS:
            totals[key] += int(weights.get(key) or 0)
        bucket_key = _bucket_key_for_created_at(row.get("created_at"))
        if bucket_key:
            bucket_counts[bucket_key] += 1

    total_all = sum(int(totals.get(key) or 0) for key in EMOTION_KEYS)
    if total_all <= 0 or not row_temperatures:
        return build_no_observation_current_weather(start_utc=start_utc, end_utc=end_utc, previous_available=previous_available)

    shares = _share_pct(totals)
    pairs = _top_pairs(shares)
    dominant_key = pairs[0][0] if pairs else None
    dominant_share = int(shares.get(dominant_key or "") or 0)
    transition_count = _transition_count(row_dominants)
    temperature_current = _round1(sum(row_temperatures) / max(1, len(row_temperatures)))
    temperature_high = _round1(max(row_temperatures))
    temperature_low = _round1(min(row_temperatures))
    temperature_spread = _round1(temperature_high - temperature_low)
    weather_key, weather_label = _classify_weather(
        share_pct=shares,
        transition_count=transition_count,
        temperature_spread=temperature_spread,
        input_count=len(usable_rows),
    )
    observation_memo = _build_observation_memo(
        temperature_high=temperature_high,
        temperature_low=temperature_low,
        transition_count=transition_count,
        share_pct=shares,
        bucket_counts=dict(bucket_counts),
        input_count=len(usable_rows),
    )
    if temperature_spread >= 8.0 or transition_count >= TRANSITION_COUNT_THRESHOLD:
        fluctuation_level = "high"
        fluctuation_label = "ゆらぎ大きめ"
    elif temperature_spread >= 4.0 or _is_mixed(shares):
        fluctuation_level = "medium"
        fluctuation_label = "ゆらぎ中くらい"
    else:
        fluctuation_level = "low"
        fluctuation_label = "ゆらぎ少なめ"

    return {
        "status": "ok",
        "period_mode": "today_jst",
        "label": LABEL_CURRENT_WEATHER,
        "period": _period_payload(start_utc, end_utc),
        "weather": {"key": weather_key, "label": weather_label},
        "temperature": {
            "current": temperature_current,
            "high": temperature_high,
            "low": temperature_low,
            "unit": "kokoro_degree",
            "display": _format_degree(temperature_current),
            "high_display": _format_degree(temperature_high),
            "low_display": _format_degree(temperature_low),
        },
        "dominant_emotion": {"key": dominant_key, "label": KEY_TO_JP.get(dominant_key or "", ""), "share_pct": dominant_share},
        "emotion_share_pct": shares,
        "fluctuation": {"level": fluctuation_level, "label": fluctuation_label, "temperature_spread": temperature_spread, "transition_count": transition_count},
        "observation_memo": observation_memo,
        "input_count": len(usable_rows),
    }


async def _fetch_today_emotion_rows(user_id: str, *, start_utc: datetime, end_utc: datetime) -> List[Dict[str, Any]]:
    uid = str(user_id or "").strip()
    if not uid:
        return []
    start_iso = _iso_z(start_utc)
    end_iso = _iso_z(end_utc)
    resp = await sb_get(
        "/rest/v1/emotions",
        params={
            "select": "created_at,emotions,emotion_details,is_secret",
            "user_id": f"eq.{uid}",
            "and": f"(created_at.gte.{start_iso},created_at.lte.{end_iso},is_secret.eq.false)",
            "order": "created_at.asc",
            "limit": "5000",
        },
        timeout=8.0,
    )
    if resp.status_code >= 300:
        logger.warning("kokoro current weather emotions select failed: status=%s body=%s", resp.status_code, (getattr(resp, "text", "") or "")[:800])
        raise RuntimeError("failed_to_load_current_weather")
    try:
        data = resp.json()
    except Exception:
        return []
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        return [data]
    return []


async def build_current_kokoro_weather(
    user_id: str,
    *,
    now_utc: Optional[datetime] = None,
    previous_available: bool = False,
) -> Dict[str, Any]:
    start_utc, end_utc = get_today_jst_period(now_utc)
    try:
        rows = await _fetch_today_emotion_rows(user_id, start_utc=start_utc, end_utc=end_utc)
        return build_current_kokoro_weather_from_rows(rows, start_utc=start_utc, end_utc=end_utc, previous_available=previous_available)
    except Exception as exc:
        logger.warning("failed to build current kokoro weather user_id=%s err=%r", str(user_id or "")[:12], exc)
        return build_error_current_weather(start_utc=start_utc, end_utc=end_utc)


# -----------------------------------------------------------------------------
# Live input-based weather. Saved report projections above/below remain compatible.
# -----------------------------------------------------------------------------

def _live_period(period: str, anchor: Optional[str], now_utc: datetime):
    today = now_utc.astimezone(JST).date()
    selected = date.fromisoformat(anchor) if anchor else today
    if selected > today:
        raise ValueError("future weather is not available")
    start = datetime.combine(selected, datetime.min.time(), JST)
    if period == "today":
        end = start + DAY
        previous, following = start - DAY, end
    elif period == "week":
        start -= timedelta(days=start.weekday())
        end = start + timedelta(days=7)
        previous, following = start - timedelta(days=7), end
    elif period == "month":
        start = start.replace(day=1)
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        previous, following = (start - DAY).replace(day=1), end
    else:
        raise ValueError("invalid weather period")
    return start, end, previous.date(), following.date()


def _live_export_period(selected_range: Tuple[date, date], now_utc: datetime,
                        history_start_utc: Optional[datetime]):
    first, last = selected_range
    if not 0 <= (last - first).days < 31 or last > now_utc.astimezone(JST).date():
        raise ValueError("invalid weather export date range")
    if history_start_utc and first < history_start_utc.astimezone(JST).date():
        raise PermissionError("outside history retention")
    return datetime.combine(first, datetime.min.time(), JST), datetime.combine(last + DAY, datetime.min.time(), JST)


def _live_aggregate(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    weights = {key: sum(_row_emotion_weights(row)[key] for row in rows) for key in EMOTION_KEYS}
    total = sum(weights.values())
    # Largest remainders keep the displayed five shares at exactly 100 percent.
    shares = {key: weights[key] * 100 // total if total else 0 for key in EMOTION_KEYS}
    if total:
        ranked = sorted(EMOTION_KEYS, key=lambda key: -(weights[key] * 100 % total))
        for key in ranked[:100 - sum(shares.values())]:
            shares[key] += 1
    top = max(weights.values())
    leaders = [KEY_TO_JP[key] for key in EMOTION_KEYS if top and weights[key] == top]
    return {
        "status": "ok" if rows else "no_observation",
        "input_count": len(rows),
        "emotion_weights": weights,
        "emotion_share_pct": shares,
        "description": f"{'・'.join(leaders)}の割合が多く記録されています。" if rows else "この期間の感情の記録はありません。",
    }


def _live_weather_rows(rows, read_start, end, now):
    usable = []
    for row in rows:
        if not isinstance(row, dict) or row.get("is_secret") is not False:
            continue
        created = _parse_iso_utc(row.get("created_at"))
        if created is not None and read_start <= created < end and created <= now:
            if sum(_row_emotion_weights(row).values()):
                usable.append(row)
    return sorted(usable, key=lambda row: (_parse_iso_utc(row["created_at"]), str(row.get("id", ""))))


def _live_weather_revision(rows):
    observed = []
    for row in rows:
        entry = (str(row.get("id") or ""), _iso_z(_parse_iso_utc(row["created_at"])), _row_emotion_weights(row))
        unrecorded = [key for key, strength in _row_emotion_selection(row).items() if strength is None]
        # An unrecorded strength and an explicit medium have the same weight
        # but different detail text. Keep existing revisions for explicit rows.
        observed.append((*entry, sorted(unrecorded)) if unrecorded else entry)
    return hashlib.sha256(json.dumps(observed, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def _live_weather_record(row: Dict[str, Any]) -> Dict[str, Any]:
    selected = _row_emotion_selection(row)
    return {
        "created_at": _iso_jst(_parse_iso_utc(row["created_at"])),
        "emotions": [
            {"key": key, "weight": STRENGTH_SCORE[selected[key] or "medium"], "strength": selected[key]}
            for key in EMOTION_KEYS if key in selected
        ],
    }


def build_live_kokoro_weather_from_rows(
    rows: List[Dict[str, Any]], *, period: str = "today", anchor: Optional[str] = None,
    now_utc: Optional[datetime] = None, history_start_utc: Optional[datetime] = None,
    include_records: bool = False, selected_range: Optional[Tuple[date, date]] = None,
) -> Dict[str, Any]:
    now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if selected_range is None:
        start, end, previous, following = _live_period(period, anchor, now)
    else:
        start, end = _live_export_period(selected_range, now, history_start_utc)
        previous = following = None
    read_start = max(start.astimezone(timezone.utc), history_start_utc) if history_start_utc else start.astimezone(timezone.utc)
    if read_start >= end or read_start > now:
        raise PermissionError("outside history retention")
    usable = _live_weather_rows(rows, read_start, end, now)
    summary = _live_aggregate(usable)
    summary["recorded_days"] = len({_parse_iso_utc(row["created_at"]).astimezone(JST).date() for row in usable})
    days = []
    day = start
    # Current month ends at today. A week retains its seven labelled day slots.
    display_end = min(end, datetime.combine(now.astimezone(JST).date() + DAY, datetime.min.time(), JST)) if period == "month" else end
    while day < display_end:
        next_day = day + DAY
        day_rows = [row for row in usable if day <= _parse_iso_utc(row["created_at"]) < next_day]
        item = dict(_live_aggregate(day_rows), date=day.date().isoformat())
        if next_day <= read_start:
            item["status"] = "outside_history"
        elif day > now:
            item["status"] = "future"
        item["partial_history"] = day < read_start < next_day
        if include_records:
            item["records"] = [_live_weather_record(row) for row in day_rows]
        days.append(item)
        day = next_day
    buckets = []
    if period == "today":
        for key, label, hour_start, hour_end in BUCKET_DEFS:
            bucket_start = start + timedelta(hours=hour_start)
            bucket_end = start + timedelta(hours=hour_end)
            bucket_rows = [row for row in usable if bucket_start <= _parse_iso_utc(row["created_at"]) < bucket_end]
            item = dict(_live_aggregate(bucket_rows), key=key, label=label, hours=f"{hour_start}:00–{hour_end}:00")
            if bucket_start > now:
                item["status"] = "future"
            elif bucket_end <= read_start:
                item["status"] = "outside_history"
            item["records"] = [_live_weather_record(row) for row in bucket_rows]
            buckets.append(item)
    return {
        "version": "kokoro.weather.live.v1", "period": period, "revision": _live_weather_revision(usable),
        "start_date": start.date().isoformat(), "end_date": (display_end - DAY).date().isoformat(),
        "observed_through": _iso_jst(min(now, end)), "read_at": _iso_jst(now), "history_start": _iso_jst(read_start),
        "available_start_date": history_start_utc.astimezone(JST).date().isoformat() if history_start_utc else None,
        "available_end_date": now.astimezone(JST).date().isoformat(),
        "partial_history": read_start > start,
        "previous_anchor": previous.isoformat() if previous and (history_start_utc is None or start > history_start_utc) else None,
        "next_anchor": following.isoformat() if following and following <= now.astimezone(JST).date() else None,
        "summary": summary, "items": days, "time_buckets": buckets,
    }


async def _fetch_live_weather_rows(user_id, read_start, end, now, *, record_id=None,
                                   recent_limit=None, current_id=None, previous_day_id=None):
    rows, cursor = [], None
    exact_ids = [identity for identity in (record_id, current_id, previous_day_id) if identity is not None]
    while True:
        cutoff = f"created_at.lt.{_iso_z(end)}"
        if current_id is not None:
            cutoff = f"or({cutoff},id.eq.{current_id})"
        clauses = [f"created_at.gte.{_iso_z(read_start)}", f"created_at.lte.{_iso_z(now)}", cutoff, "is_secret.eq.false"]
        if cursor:
            clauses.append(f"or(created_at.gt.{cursor[0]},and(created_at.eq.{cursor[0]},id.gt.{cursor[1]}))")
        params = {
            "select": "id,user_id,created_at,emotions,emotion_details,is_secret", "user_id": f"eq.{user_id}",
            "and": f"({','.join(clauses)})",
            "order": "created_at.desc,id.desc" if recent_limit else "created_at.asc,id.asc",
            "limit": str(recent_limit or 1000),
        }
        if record_id is not None:
            params['id'] = f"in.({','.join(exact_ids)})" if len(exact_ids) > 1 else f'eq.{record_id}'
            params['limit'] = str(len(exact_ids))
        response = await sb_get("/rest/v1/emotions", params=params, timeout=8.0)
        if response.status_code >= 300:
            raise RuntimeError("failed_to_load_kokoro_weather")
        try:
            batch = response.json()
        except (ValueError, TypeError) as exc:
            raise RuntimeError("invalid_kokoro_weather_rows") from exc
        if not isinstance(batch, list) or any(not isinstance(row, dict) for row in batch):
            raise RuntimeError("invalid_kokoro_weather_rows")
        if any(row.get("user_id") != user_id for row in batch):
            raise RuntimeError("invalid_kokoro_weather_owner")
        if record_id is not None:
            received_ids = {row.get('id') for row in batch}
            if len(received_ids) != len(batch) or not received_ids <= set(exact_ids):
                raise RuntimeError("invalid_kokoro_weather_record")
        rows.extend(batch)
        # A deployment may cap PostgREST below our requested page size.
        if not batch or record_id is not None or recent_limit is not None:
            break
        last = batch[-1]
        next_cursor = (last.get("created_at"), last.get("id"))
        if not all(next_cursor) or _parse_iso_utc(next_cursor[0]) is None or (cursor and (
            _parse_iso_utc(next_cursor[0]), str(next_cursor[1])
        ) <= (_parse_iso_utc(cursor[0]), str(cursor[1]))):
            raise RuntimeError("invalid_kokoro_weather_cursor")
        cursor = next_cursor
    return rows


def _recorded_emotion_selection(row):
    selected = _row_emotion_selection(row)
    return {KEY_TO_JP[key]: selected[key] for key in EMOTION_KEYS if key in selected}


async def build_emlis_kokoro_comparison(user_id, before, *, current_record, history_start_utc, source_id=None,
                                       previous_day_id=None, saved_version=None):
    """Compare recorded selections, without using any memo."""
    as_of = before.astimezone(JST)
    current = _recorded_emotion_selection(current_record)
    start = datetime.combine(as_of.date() - DAY, datetime.min.time(), JST)
    if history_start_utc is not None:
        start = max(start, history_start_utc)
    if (not current or start >= before or current_record.get('is_secret') is True
            or (previous_day_id is not None and source_id is None)):
        return None
    current_id = current_record['id']
    exact_day = {'previous_day_id': previous_day_id} if previous_day_id else {}
    fetched = await _fetch_live_weather_rows(user_id, start, before, before, record_id=source_id,
                                            recent_limit=COMPARISON_RECENT_LIMIT if source_id is None else None,
                                            current_id=current_id, **exact_day)
    if source_id is None and len(fetched) >= COMPARISON_RECENT_LIMIT:
        # The recent page can fill with other selections before reaching a
        # matching record. Finish the same two-day, owner-scoped read.
        fetched = await _fetch_live_weather_rows(user_id, start, before, before, current_id=current_id)
    # The ordinary thread snapshot does not carry is_secret. Confirm the
    # anchor's current visibility and selection in the same owner-scoped read.
    anchor = next((row for row in fetched if row.get('id') == current_id), None)
    if (anchor is None or anchor.get('is_secret') is not False
            or _parse_iso_utc(anchor.get('created_at')) != before
            or _recorded_emotion_selection(anchor) != current):
        return None
    rows = _live_weather_rows(fetched, start, before, before)
    if not rows:
        return None

    # Reopen the actual evidence used by a saved response. Another eligible
    # recording may select a different comparison for a new response only.
    earlier = next((row for row in rows if row["id"] == source_id), None) if source_id else rows[-1]
    if earlier is None:
        return None
    if not source_id and _parse_iso_utc(earlier["created_at"]).astimezone(JST).date() == as_of.date():
        # A repeated selection can be witnessed even when another emotion
        # was selected in a more recent record that day.
        for row in reversed(rows):
            if _parse_iso_utc(row["created_at"]).astimezone(JST).date() != as_of.date():
                break
            if set(current).intersection(_recorded_emotion_selection(row)):
                earlier = row
                break
    previous_at = _parse_iso_utc(earlier["created_at"]).astimezone(JST)
    previous = _recorded_emotion_selection(earlier)
    same_day = previous_at.date() == as_of.date()
    version = "emlis.kokoro.comparison.v1"
    evidence = [version, user_id, (current_id, as_of.isoformat(), current),
                (earlier["id"], previous_at.isoformat(), previous)]
    repeat = {}
    if same_day and (source_id is None or previous_day_id is not None):
        legacy_version = 'emlis.kokoro.comparison.v4'
        legacy_labels = (current.keys() & previous.keys()) or current.keys()
        # A saved v4 paragraph used the same-day overlap to limit what it said
        # about yesterday. New paragraphs compare each day with today directly.
        matching_labels = legacy_labels if saved_version == legacy_version else current.keys()
        yesterday = as_of.date() - DAY
        for row in reversed(rows):
            if previous_day_id is not None and row['id'] != previous_day_id:
                continue
            at = _parse_iso_utc(row['created_at']).astimezone(JST)
            if at.date() != yesterday:
                continue
            selected = _recorded_emotion_selection(row)
            labels = [label for label in current if label in matching_labels and label in selected]
            if labels:
                version = (legacy_version if all(label in legacy_labels for label in labels)
                           else 'emlis.kokoro.comparison.v5')
                evidence[0] = version
                evidence.append((row['id'], at.isoformat(), selected))
                repeat = {'previous_day_id': row['id'], 'repeated_labels': labels}
                break
    if previous_day_id is not None and not repeat:
        return None
    revision = hashlib.sha256(json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"version": version, "revision": revision, "source_id": earlier["id"],
            "same_day": same_day, "previous": previous, "current": current, **repeat}


async def build_live_kokoro_weather_revisions(
    user_id: str, *, now_utc: datetime, history_start_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    now = now_utc.astimezone(timezone.utc)
    bounds = {period: _live_period(period, None, now)[:2] for period in ("today", "week", "month")}
    start = min(start for start, _ in bounds.values()).astimezone(timezone.utc)
    # Only the owner, timestamp, ID and the chart's category/strength columns
    # are selected. Reuse one bounded scan and skip every chart projection.
    rows = await _fetch_live_weather_rows(user_id, max(start, history_start_utc or start),
                                         max(end for _, end in bounds.values()), now)
    revisions = {}
    for period, (start, end) in bounds.items():
        usable = _live_weather_rows(rows, max(start, history_start_utc or start), end, now)
        revisions[period] = {"start_date": start.date().isoformat(),
                             "revision": _live_weather_revision(usable), "has_records": bool(usable)}
    return {"version": "kokoro.weather.revisions.v1", "read_at": _iso_jst(now), "periods": revisions}


async def build_live_kokoro_weather(
    user_id: str, *, period: str = "today", anchor: Optional[str] = None,
    now_utc: Optional[datetime] = None, history_start_utc: Optional[datetime] = None,
    include_records: bool = False, selected_range: Optional[Tuple[date, date]] = None,
) -> Dict[str, Any]:
    now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if selected_range is None:
        start, end, _, _ = _live_period(period, anchor, now)
    else:
        start, end = _live_export_period(selected_range, now, history_start_utc)
    read_start = max(start.astimezone(timezone.utc), history_start_utc) if history_start_utc else start.astimezone(timezone.utc)
    if read_start >= end or read_start > now:
        raise PermissionError("outside history retention")
    rows = await _fetch_live_weather_rows(user_id, read_start, end, now)
    return build_live_kokoro_weather_from_rows(
        rows, period=period, anchor=anchor, now_utc=now, history_start_utc=history_start_utc,
        include_records=include_records, selected_range=selected_range,
    )


# -----------------------------------------------------------------------------
# Report kokoroWeather payloads
# -----------------------------------------------------------------------------

def _normalize_dt_utc(value: Any, fallback: Optional[datetime] = None) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        dt = _parse_iso_utc(value)
        if dt is None:
            dt = fallback or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _period_label(start_utc: datetime, end_utc: datetime, report_type: str) -> str:
    start_jst = _normalize_dt_utc(start_utc).astimezone(JST)
    end_jst = _normalize_dt_utc(end_utc).astimezone(JST)
    if report_type == "daily":
        return f"{start_jst.month}/{start_jst.day}"
    return f"{start_jst.month}/{start_jst.day} 〜 {end_jst.month}/{end_jst.day}"


def _weekday_ja(dt: datetime) -> str:
    return "月火水木金土日"[dt.astimezone(JST).weekday()]


def _day_label(dt: datetime) -> str:
    jst = dt.astimezone(JST)
    return f"{jst.month}/{jst.day}({_weekday_ja(jst)})"


def _normalize_emotion_counts(raw: Any) -> Dict[str, int]:
    out = {key: 0 for key in EMOTION_KEYS}
    if isinstance(raw, dict):
        for key in EMOTION_KEYS:
            out[key] = max(0, _coerce_int(raw.get(key), 0))
    return out


def _row_weights_total(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    totals = {key: 0 for key in EMOTION_KEYS}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        weights = _row_emotion_weights(row)
        for key in EMOTION_KEYS:
            totals[key] += int(weights.get(key) or 0)
    return totals


def _counts_from_item(item: Any) -> Dict[str, int]:
    if not isinstance(item, dict):
        return {key: 0 for key in EMOTION_KEYS}
    for candidate_key in ("weightedCounts", "weighted_counts", "totals", "counts", "emotionCounts", "emotion_counts"):
        candidate = item.get(candidate_key)
        counts = _normalize_emotion_counts(candidate)
        if sum(counts.values()) > 0:
            return counts
    return _normalize_emotion_counts(item)


def _dominant_from_counts(counts: Dict[str, int]) -> Optional[str]:
    return _dominant_key_from_weights(counts)


def _temperature_from_counts(counts: Dict[str, int]) -> Optional[float]:
    total = sum(int(counts.get(key) or 0) for key in EMOTION_KEYS)
    if total <= 0:
        return None
    active_count = sum(1 for key in EMOTION_KEYS if int(counts.get(key) or 0) > 0)
    return _round1(_clamp(12.0 + (total * 1.4) + max(0, active_count - 1) * 1.2, 8.0, 32.0))


def _summary_from_counts(
    counts: Dict[str, int],
    *,
    input_count: int,
    temperatures: Optional[List[float]] = None,
    transition_count: int = 0,
    bucket_counts: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    totals = _normalize_emotion_counts(counts)
    total_all = sum(totals.values())
    shares = _share_pct(totals)
    dominant_key = _dominant_key_from_weights(totals)
    dominant_share = int(shares.get(dominant_key or "") or 0)
    temps = [float(t) for t in (temperatures or []) if isinstance(t, (int, float))]
    fallback_temp = _temperature_from_counts(totals)
    if not temps and fallback_temp is not None:
        temps = [fallback_temp]
    if temps:
        temperature_current = _round1(sum(temps) / max(1, len(temps)))
        temperature_high = _round1(max(temps))
        temperature_low = _round1(min(temps))
    else:
        temperature_current = 0.0
        temperature_high = 0.0
        temperature_low = 0.0
    spread = _round1(temperature_high - temperature_low)
    weather_key, weather_label = _classify_weather(
        share_pct=shares,
        transition_count=transition_count,
        temperature_spread=spread,
        input_count=input_count if input_count > 0 else total_all,
    )
    observation_memo = _build_observation_memo(
        temperature_high=temperature_high,
        temperature_low=temperature_low,
        transition_count=transition_count,
        share_pct=shares,
        bucket_counts=bucket_counts or {},
        input_count=max(input_count, 1 if total_all > 0 else 0),
    )
    if spread >= 8.0 or transition_count >= TRANSITION_COUNT_THRESHOLD:
        fluctuation = {"level": "high", "label": "ゆらぎ大きめ", "temperature_spread": spread, "transition_count": transition_count}
    elif spread >= 4.0 or _is_mixed(shares):
        fluctuation = {"level": "medium", "label": "ゆらぎ中くらい", "temperature_spread": spread, "transition_count": transition_count}
    else:
        fluctuation = {"level": "low", "label": "ゆらぎ少なめ", "temperature_spread": spread, "transition_count": transition_count}
    return {
        "weather_key": weather_key,
        "weather_label": weather_label,
        "temperature_current": temperature_current,
        "temperature_high": temperature_high,
        "temperature_low": temperature_low,
        "temperature_display": _format_degree(temperature_current),
        "temperature_high_display": _format_degree(temperature_high),
        "temperature_low_display": _format_degree(temperature_low),
        "dominant_emotion": {"key": dominant_key, "label": KEY_TO_JP.get(dominant_key or "", ""), "share_pct": dominant_share},
        "emotion_share_pct": shares,
        "total_all": total_all,
        "input_count": input_count,
        "fluctuation": fluctuation,
        "observation_memo": observation_memo,
    }


def _rows_in_range(rows: List[Dict[str, Any]], start_utc: datetime, end_utc: datetime) -> List[Dict[str, Any]]:
    start = _normalize_dt_utc(start_utc)
    end = _normalize_dt_utc(end_utc)
    out: List[Dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        dt = _parse_iso_utc(row.get("created_at"))
        if dt is None:
            continue
        if start <= dt < end:
            out.append(row)
    return out


def _time_bucket_weather_from_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    bucket_rows: Dict[str, List[Dict[str, Any]]] = {key: [] for key, _label, _start, _end in BUCKET_DEFS}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        bucket_key = _bucket_key_for_created_at(row.get("created_at"))
        if bucket_key in bucket_rows:
            bucket_rows[bucket_key].append(row)
    items: List[Dict[str, Any]] = []
    for bucket_key, label, _start, _end in BUCKET_DEFS:
        bucket_values = bucket_rows.get(bucket_key, [])
        counts = _row_weights_total(bucket_values)
        row_dominants = [_dominant_key_from_weights(_row_emotion_weights(row)) for row in bucket_values]
        row_temperatures = [temp for row in bucket_values for temp in [_row_temperature(_row_emotion_weights(row))] if temp is not None]
        summary = _summary_from_counts(
            counts,
            input_count=len(bucket_values),
            temperatures=row_temperatures,
            transition_count=_transition_count(row_dominants),
            bucket_counts={bucket_key: len(bucket_values)} if bucket_values else {},
        )
        items.append(
            {
                "kind": "time_bucket",
                "bucket_key": bucket_key,
                "label": label,
                "weather_key": summary["weather_key"],
                "weather_label": summary["weather_label"],
                "temperature": summary["temperature_current"],
                "temperature_display": summary["temperature_display"],
                "temperature_high": summary["temperature_high"],
                "temperature_low": summary["temperature_low"],
                "dominant_emotion": summary["dominant_emotion"],
                "emotion_share_pct": summary["emotion_share_pct"],
                "input_count": len(bucket_values),
                "observation_memo": summary["observation_memo"],
            }
        )
    return items


def _time_bucket_weather_from_existing(raw_buckets: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_buckets, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw_buckets:
        if not isinstance(item, dict):
            continue
        bucket_key = str(item.get("bucket") or item.get("bucket_key") or item.get("key") or "").strip()
        label = str(item.get("label") or _bucket_label(bucket_key)).strip() or "時間帯"
        counts = _counts_from_item(item)
        input_count = _coerce_int(item.get("inputCount") or item.get("input_count") or item.get("count"), 0)
        summary = _summary_from_counts(counts, input_count=input_count)
        out.append(
            {
                "kind": "time_bucket",
                "bucket_key": bucket_key or None,
                "label": label,
                "weather_key": summary["weather_key"],
                "weather_label": summary["weather_label"],
                "temperature": summary["temperature_current"],
                "temperature_display": summary["temperature_display"],
                "temperature_high": summary["temperature_high"],
                "temperature_low": summary["temperature_low"],
                "dominant_emotion": summary["dominant_emotion"],
                "emotion_share_pct": summary["emotion_share_pct"],
                "input_count": input_count,
                "observation_memo": summary["observation_memo"],
            }
        )
    return out


def _day_weather_item(
    *,
    dt_utc: datetime,
    rows: Optional[List[Dict[str, Any]]] = None,
    existing_day: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    row_values = rows or []
    counts = _row_weights_total(row_values) if row_values else _counts_from_item(existing_day or {})
    row_dominants = [_dominant_key_from_weights(_row_emotion_weights(row)) for row in row_values]
    row_temperatures = [temp for row in row_values for temp in [_row_temperature(_row_emotion_weights(row))] if temp is not None]
    summary = _summary_from_counts(
        counts,
        input_count=len(row_values) if row_values else _coerce_int((existing_day or {}).get("inputCount") or (existing_day or {}).get("count"), 0),
        temperatures=row_temperatures,
        transition_count=_transition_count(row_dominants),
    )
    date_key = str((existing_day or {}).get("dateKey") or (existing_day or {}).get("date_key") or "").strip()
    if not date_key:
        j = dt_utc.astimezone(JST)
        date_key = f"{j.year:04d}-{j.month:02d}-{j.day:02d}"
    label = str((existing_day or {}).get("label") or _day_label(dt_utc)).strip()
    return {
        "kind": "day",
        "date_key": date_key,
        "label": label,
        "weather_key": summary["weather_key"],
        "weather_label": summary["weather_label"],
        "temperature": summary["temperature_current"],
        "temperature_display": summary["temperature_display"],
        "temperature_high": summary["temperature_high"],
        "temperature_high_display": summary["temperature_high_display"],
        "temperature_low": summary["temperature_low"],
        "temperature_low_display": summary["temperature_low_display"],
        "dominant_emotion": summary["dominant_emotion"],
        "emotion_share_pct": summary["emotion_share_pct"],
        "input_count": summary["input_count"],
        "observation_memo": summary["observation_memo"],
        "time_buckets": _time_bucket_weather_from_rows(row_values) if row_values else [],
    }


def _week_weather_item(*, index: int, rows: Optional[List[Dict[str, Any]]] = None, existing_week: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    row_values = rows or []
    counts = _row_weights_total(row_values) if row_values else _counts_from_item(existing_week or {})
    row_dominants = [_dominant_key_from_weights(_row_emotion_weights(row)) for row in row_values]
    row_temperatures = [temp for row in row_values for temp in [_row_temperature(_row_emotion_weights(row))] if temp is not None]
    summary = _summary_from_counts(
        counts,
        input_count=len(row_values) if row_values else _coerce_int((existing_week or {}).get("inputCount") or (existing_week or {}).get("count"), 0),
        temperatures=row_temperatures,
        transition_count=_transition_count(row_dominants),
    )
    label = str((existing_week or {}).get("label") or f"第{index + 1}週").strip()
    return {
        "kind": "week",
        "week_index": index,
        "label": label,
        "weather_key": summary["weather_key"],
        "weather_label": summary["weather_label"],
        "temperature": summary["temperature_current"],
        "temperature_display": summary["temperature_display"],
        "temperature_high": summary["temperature_high"],
        "temperature_high_display": summary["temperature_high_display"],
        "temperature_low": summary["temperature_low"],
        "temperature_low_display": summary["temperature_low_display"],
        "dominant_emotion": summary["dominant_emotion"],
        "emotion_share_pct": summary["emotion_share_pct"],
        "input_count": summary["input_count"],
        "observation_memo": summary["observation_memo"],
        "time_buckets": _time_bucket_weather_from_rows(row_values) if row_values else [],
    }


def build_time_bucket_weather(
    rows: Optional[List[Dict[str, Any]]] = None,
    *,
    existing_time_buckets: Any = None,
) -> List[Dict[str, Any]]:
    if rows:
        return _time_bucket_weather_from_rows([row for row in rows if isinstance(row, dict)])
    return _time_bucket_weather_from_existing(existing_time_buckets)


def build_report_kokoro_weather(
    *,
    report_type: str,
    rows: Optional[List[Dict[str, Any]]] = None,
    period_start_utc: Any,
    period_end_utc: Any,
    existing_metrics: Optional[Dict[str, Any]] = None,
    existing_days: Optional[List[Dict[str, Any]]] = None,
    existing_weeks: Optional[List[Dict[str, Any]]] = None,
    existing_time_buckets: Any = None,
    movement: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build additive content_json.kokoroWeather for daily / weekly / monthly reports.

    The payload is intentionally display-oriented and fail-closed.  It never changes
    the report body, publish policy, DB names, or daily/weekly/monthly internal keys.
    """
    rt = str(report_type or "").strip().lower()
    if rt not in {"daily", "weekly", "monthly"}:
        rt = "weekly"
    start = _normalize_dt_utc(period_start_utc)
    end = _normalize_dt_utc(period_end_utc, fallback=start + DAY)
    row_values = [row for row in (rows or []) if isinstance(row, dict)]
    metrics = existing_metrics if isinstance(existing_metrics, dict) else {}
    metric_counts = _normalize_emotion_counts(metrics.get("totals") or metrics.get("weightedCounts") or metrics.get("counts"))
    if sum(metric_counts.values()) <= 0 and row_values:
        metric_counts = _row_weights_total(row_values)
    summary_temperatures = [temp for row in row_values for temp in [_row_temperature(_row_emotion_weights(row))] if temp is not None]
    summary_dominants = [_dominant_key_from_weights(_row_emotion_weights(row)) for row in row_values]
    bucket_counts: Counter[str] = Counter()
    for row in row_values:
        bucket_key = _bucket_key_for_created_at(row.get("created_at"))
        if bucket_key:
            bucket_counts[bucket_key] += 1
    summary = _summary_from_counts(
        metric_counts,
        input_count=len(row_values) if row_values else _coerce_int(metrics.get("inputCount") or metrics.get("totalInputs") or metrics.get("totalAll"), 0),
        temperatures=summary_temperatures,
        transition_count=_transition_count(summary_dominants),
        bucket_counts=dict(bucket_counts),
    )
    if isinstance(movement, dict) and str(movement.get("key") or "").strip() and not summary.get("observation_memo", {}).get("visible"):
        memo = dict(summary.get("observation_memo") or {})
        memo.update({"visible": True, "label": "観測メモあり", "detail": "流れの変化が見えていました。", "reasons": ["movement"]})
        summary["observation_memo"] = memo

    items: List[Dict[str, Any]] = []
    if rt == "daily":
        time_buckets = build_time_bucket_weather(row_values, existing_time_buckets=existing_time_buckets)
        items = time_buckets
    elif rt == "weekly":
        day_map: Dict[str, List[Dict[str, Any]]] = {}
        for row in row_values:
            dt = _parse_iso_utc(row.get("created_at"))
            if dt is None:
                continue
            j = dt.astimezone(JST)
            key = f"{j.year:04d}-{j.month:02d}-{j.day:02d}"
            day_map.setdefault(key, []).append(row)
        if isinstance(existing_days, list) and existing_days:
            for idx, day in enumerate(existing_days[:7]):
                dt = start + idx * DAY
                key = str((day or {}).get("dateKey") or (day or {}).get("date_key") or "").strip()
                items.append(_day_weather_item(dt_utc=dt, rows=day_map.get(key, []), existing_day=day if isinstance(day, dict) else None))
        else:
            for idx in range(7):
                dt = start + idx * DAY
                j = dt.astimezone(JST)
                key = f"{j.year:04d}-{j.month:02d}-{j.day:02d}"
                items.append(_day_weather_item(dt_utc=dt, rows=day_map.get(key, [])))
    else:
        week_map: Dict[int, List[Dict[str, Any]]] = {}
        for row in row_values:
            dt = _parse_iso_utc(row.get("created_at"))
            if dt is None:
                continue
            idx_raw = int(((dt - start).total_seconds()) // (7 * 86400))
            idx = max(0, min(3, idx_raw))
            week_map.setdefault(idx, []).append(row)
        if isinstance(existing_weeks, list) and existing_weeks:
            for idx, week in enumerate(existing_weeks[:4]):
                items.append(_week_weather_item(index=idx, rows=week_map.get(idx, []), existing_week=week if isinstance(week, dict) else None))
        else:
            for idx in range(4):
                items.append(_week_weather_item(index=idx, rows=week_map.get(idx, [])))

    has_observation = bool(
        (summary.get("input_count") or 0) > 0
        or sum(_coerce_int(item.get("weighted_total") or item.get("input_count"), 0) for item in items) > 0
        or sum(_coerce_int(v, 0) for v in metric_counts.values()) > 0
    )
    payload = {
        "version": "kokoro.weather.v1",
        "status": "ok" if has_observation else "no_observation",
        "report_type": rt,
        "period_label": _period_label(start, end, rt),
        "period": _period_payload(start, end),
        "summary": summary,
        "items": items,
    }
    if rt == "daily":
        payload["time_buckets"] = items
    return payload


__all__ = [
    "build_current_kokoro_weather",
    "build_current_kokoro_weather_from_rows",
    "build_report_kokoro_weather",
    "build_time_bucket_weather",
    "build_error_current_weather",
    "build_no_observation_current_weather",
    "get_today_jst_period",
    "with_previous_available",
]
