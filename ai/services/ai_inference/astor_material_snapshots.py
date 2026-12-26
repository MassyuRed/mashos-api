# -*- coding: utf-8 -*-
"""Authorized stored map sources and read-only period helpers.

Inputs must be rechecked before a map can be returned. No scheduled snapshots,
public copies or background report generation are created here.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID, uuid4

import httpx

class AnalysisSavedSourceError(ValueError):
    """Fixed codes only; source bodies and database errors stay private."""


@dataclass(frozen=True, slots=True, repr=False)
class AnalysisSavedPeriod:
    """Request-local source snapshot, not a durable read/write authorization."""
    request: Any = field(repr=False)
    subscription_tier: str
    report_mode: str
    source_guards: tuple = field(repr=False)


async def _analysis_period_ids(owner: str, start: str, end: str) -> tuple[str, ...]:
    from supabase_client import sb_get
    try:
        response = await sb_get('/rest/v1/emotions', params={
            'select': 'id', 'user_id': 'eq.' + owner,
            'and': '(created_at.gte.' + start + ',created_at.lt.' + end + ')',
            'order': 'created_at.asc,id.asc', 'limit': '101',
        }, prefer='count=exact', timeout=8.0)
        if response.status_code not in (200, 206):
            raise AnalysisSavedSourceError('analysis_saved_source_unavailable')
        rows = response.json()
        total_text = response.headers.get('content-range', '').rsplit('/', 1)[-1]
        if not total_text.isdecimal() or not isinstance(rows, list):
            raise AnalysisSavedSourceError('analysis_period_incomplete')
        total = int(total_text)
        if total > 100 or len(rows) > 100:
            raise AnalysisSavedSourceError('analysis_period_limit_exceeded')
        ids = tuple(str(UUID(row['id'])) for row in rows if type(row) is dict and set(row) == {'id'})
        if total != len(rows) or len(ids) != len(rows) or len(set(ids)) != len(ids):
            raise AnalysisSavedSourceError('analysis_period_incomplete')
        return ids
    except AnalysisSavedSourceError:
        raise
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        raise AnalysisSavedSourceError('analysis_saved_source_unavailable') from None


def _analysis_saved_member(snapshot, *, owner, input_id, tier, start, end, cumulative=False,
                           include_received_answer=False):
    from cocolon_meaning_experience_engine.cores.analysis.source_adapter import (
        AnalysisDeepInsightQuestion, AnalysisSavedRecord, AnalysisSupplement, ORIGINAL_FIELDS,
        analysis_circumstance_control, analysis_received_answer_control, canonical_bytes, commitment, _time,
    )
    from emlis_thread_service import _check, _request
    from emlis_thread_store import ThreadStoreError
    from cocolon_meaning_experience_engine.emlis_thread_source import admit_emlis_thread
    from cocolon_meaning_experience_engine.source_kernel import SourceAdmissionError
    try:
        circumstance = received = None
        direct_feeling_correction_ids = ()
        original = snapshot['original']
        if (type(original) is not dict or set(original) != ORIGINAL_FIELDS
                or original['id'] != input_id or snapshot['tier'] != tier):
            raise AnalysisSavedSourceError('analysis_saved_source_changed')
        created = _time(original['created_at'], saved_utc=True)
        if not start <= created < end:
            raise AnalysisSavedSourceError('analysis_saved_source_changed')
        if cumulative:
            # Older originals can omit the contextual Emlis reply after a plan
            # change. Its absence does not invalidate the signed owner answers.
            if 'context' in snapshot and snapshot['context'] is None:
                snapshot = dict(snapshot, context={})
            # Map scope is all owned inputs, independent of the general input
            # history window. Never impersonate a higher subscription tier.
            thread = snapshot.get('thread')
            if thread and (thread.get('user_id') != owner
                    or thread.get('original_emotion_id') != input_id):
                raise AnalysisSavedSourceError('analysis_saved_owner_mismatch')
            if thread and thread.get('source_snapshot') != original:
                # After an input edit, answers bound to the older original are
                # not answers to its replacement. The current original remains.
                thread = None
                snapshot = dict(snapshot, thread=None, events=[])
            if thread and thread['data']['runtime_profile'] not in {
                    'q2.free.one_round.v1', 'q3.plan.sequential.v1'}:
                raise AnalysisSavedSourceError('analysis_saved_source_invalid')
        else:
            thread = _check(snapshot)
        events = snapshot['events']
        if type(events) is not list or any(type(e) is not dict for e in events):
            raise AnalysisSavedSourceError('analysis_saved_source_invalid')
        deep_insight = None
        if 'deep_insight' in snapshot:
            if (not cumulative or thread is not None or events
                    or type(snapshot['deep_insight']) is not dict):
                raise AnalysisSavedSourceError('analysis_saved_source_invalid')
            deep_insight = AnalysisDeepInsightQuestion(**snapshot['deep_insight'])
            if deep_insight.user_id != owner:
                raise AnalysisSavedSourceError('analysis_saved_owner_mismatch')
        if thread is None:
            if events:
                raise AnalysisSavedSourceError('analysis_saved_source_invalid')
            answers, corrections, guard = (), (), None
        else:
            if (thread['user_id'] != owner or thread['original_emotion_id'] != input_id
                    or type(thread['revision']) is not int or thread['revision'] < 1
                    or any(e['thread_id'] != thread['id'] for e in events)):
                raise AnalysisSavedSourceError('analysis_saved_source_invalid')
            answer_events = [e for e in events if e['kind'] == 'ANSWER']
            request = _request(snapshot, include_context=False, analysis_source_only=True) if cumulative else _request(snapshot, include_context=False)
            admitted = admit_emlis_thread(request)
            corrections = admitted.control.interpretation_corrections
            direct_feeling_correction_ids = admitted.control.direct_feeling_correction_ids
            correction_events = [e for e in events if e['kind'] == 'OPERATION'
                and e['payload'].get('stage') == 'INTERPRETATION_CORRECTION']
            if len(corrections) != len(correction_events):
                raise AnalysisSavedSourceError('analysis_saved_source_invalid')
            for correction, event in zip(corrections, correction_events):
                targets = [e for e in events if e['id'] == correction.target_event_id]
                target = targets[0] if len(targets) == 1 else None
                if (event['id'] != correction.correction_id or target is None
                        or target['kind'] != 'OBSERVATION'
                        or type(target['payload'].get('text')) is not str
                        or target['payload']['text'].count(correction.target_text) != 1
                        or events.index(target) >= events.index(event)):
                    raise AnalysisSavedSourceError('analysis_saved_source_invalid')
            question_events = [e for e in events if e['kind'] == 'QUESTION']
            question_ids = [e['question_id'] for e in question_events]
            if (len(set(question_ids)) != len(question_ids)
                    or len(question_events) != thread['issued_count']
                    or any(e['question_id'] != e['payload']['question_id']
                        or e['thread_id'] != e['payload']['thread_id']
                        or e['round_index'] != index
                        or e['payload']['original_source_ref'] != request.emlis_thread.original_source_ref
                        for index, e in enumerate(question_events, 1))
                    or any(e['question_id'] not in question_ids for e in answer_events)):
                raise AnalysisSavedSourceError('analysis_saved_source_invalid')
            answers = tuple(a.source for a in admitted.answers)
            if len(answers) != len(answer_events) or any(
                    a.answer_id != e['id'] or a.question_id != e['question_id']
                    or a.round_index != e['round_index'] for a, e in zip(answers, answer_events)):
                raise AnalysisSavedSourceError('analysis_saved_source_invalid')
            circumstance = analysis_circumstance_control(admitted, include_corrected=True)
            if include_received_answer:
                received = analysis_received_answer_control(admitted)
            guard = commitment([thread['id'], thread['revision'], question_events,
                                [e['payload']['source'] for e in answer_events]])
            if corrections:
                guard = commitment([guard, correction_events])
        record_version = commitment(original)
        supplements = tuple(AnalysisSupplement(a.answer_id, owner, input_id,
            record_version, a.answer_text_private, commitment(a.answer_text_private), a.source_role,
            circumstance_control=circumstance, received_answer_control=received)
            for a in answers)
        member = AnalysisSavedRecord(owner, input_id, record_version,
            canonical_bytes(original).decode('utf-8'), supplements,
            interpretation_corrections=corrections, deep_insight=deep_insight,
            direct_feeling_correction_ids=direct_feeling_correction_ids)
        return member, (input_id, record_version, guard)
    except AnalysisSavedSourceError:
        raise
    except (ThreadStoreError, SourceAdmissionError, ValueError, TypeError, KeyError, AttributeError):
        raise AnalysisSavedSourceError('analysis_saved_source_invalid') from None


async def load_analysis_saved_period(authorization: Optional[str], *,
        period_start: str, period_end: str, report_mode: str) -> AnalysisSavedPeriod:
    """Authenticate, read the complete retained period, bind original/answers.

    Uses the existing owner/retention-checked saved-input RPC. No caller-owned
    user ID, generated Emlis body, question text or derived snapshot is input.
    This reader does not persist, activate a route or authorize a later write.
    """
    from api_account_visibility import _require_user_id
    from fastapi import HTTPException
    from subscription import SubscriptionTier, MyProfileMode, is_myprofile_mode_allowed
    from subscription_store import get_subscription_tier_for_user
    from emlis_thread_store import EmlisThreadStore, ThreadStoreError
    from cocolon_meaning_experience_engine.cores.analysis.source_adapter import AnalysisObservedMapRequest, _time
    from publish_governance import timestamp_in_history_material_window
    try:
        owner = str(UUID(await _require_user_id(authorization)))
    except (HTTPException, httpx.HTTPError, ValueError, TypeError, AttributeError):
        raise AnalysisSavedSourceError('analysis_auth_unavailable') from None
    try:
        start, end = _time(period_start), _time(period_end)
        if start >= end or end > datetime.now(timezone.utc):
            raise AnalysisSavedSourceError('analysis_period_invalid')
        modes = {'light': MyProfileMode.LIGHT, 'standard': MyProfileMode.STANDARD,
                 'deep': MyProfileMode.STRUCTURAL}
        tier = await get_subscription_tier_for_user(owner, default=SubscriptionTier.FREE)
        if (tier not in tuple(SubscriptionTier) or report_mode not in modes
                or not is_myprofile_mode_allowed(tier, modes[report_mode])):
            raise AnalysisSavedSourceError('analysis_report_mode_unavailable')
        # Never call a partially retained interval a complete period.
        now = datetime.now(timezone.utc)
        if not timestamp_in_history_material_window(start.isoformat(), tier.value, now):
            raise AnalysisSavedSourceError('analysis_period_not_retained')
        ids = await _analysis_period_ids(owner, start.isoformat(), end.isoformat())
        store, semaphore = EmlisThreadStore(), asyncio.Semaphore(4)
        async def read(input_id):
            async with semaphore:
                snapshot = await store.read(owner, input_id=input_id)
                return _analysis_saved_member(snapshot, owner=owner, input_id=input_id,
                    tier=tier.value, start=start, end=end)
        records = await asyncio.gather(*(read(input_id) for input_id in ids))
        request = AnalysisObservedMapRequest('analysis-saved-' + uuid4().hex, owner,
            start.isoformat(), end.isoformat(), tuple(member for member, guard in records))
        return AnalysisSavedPeriod(request, tier.value, report_mode, tuple(guard for member, guard in records))
    except AnalysisSavedSourceError:
        raise
    except (ThreadStoreError, HTTPException, httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
        raise AnalysisSavedSourceError('analysis_saved_source_unavailable') from None


async def recheck_analysis_saved_period(authorization: Optional[str], saved: AnalysisSavedPeriod) -> None:
    """Reject a changed cohort/answer/access before returning a generated view.

    A second read is not an atomic save or an ongoing permission. Durable
    publication must eventually recheck in the storage transaction itself.
    """
    fresh = await load_analysis_saved_period(authorization,
        period_start=saved.request.period_start, period_end=saved.request.period_end,
        report_mode=saved.report_mode)
    if (fresh.request.authenticated_owner_scope != saved.request.authenticated_owner_scope
            or fresh.subscription_tier != saved.subscription_tier
            or fresh.source_guards != saved.source_guards):
        raise AnalysisSavedSourceError('analysis_saved_source_changed')

SUPABASE_URL = (os.getenv("SUPABASE_URL") or "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()

# --- Emotion period scopes (weekly/monthly) ---
# JST fixed (UTC+9) to match MyWeb report definitions.
JST_OFFSET = timedelta(hours=9)
JST = timezone(JST_OFFSET)
DAY = timedelta(days=1)


def _has_supabase_config() -> bool:
    return bool(SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY)


def _sb_headers(*, prefer: str = "") -> Dict[str, str]:
    h = {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
    }
    if prefer:
        h["Prefer"] = prefer
    return h


async def _sb_get_json(path: str, *, params: List[Tuple[str, str]], timeout: float = 8.0,
        strict: bool = False) -> List[Dict[str, Any]]:
    if not _has_supabase_config():
        if strict:
            raise RuntimeError("emotion_period_source_unavailable")
        return []
    url = f"{SUPABASE_URL}{path}"
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.get(url, headers=_sb_headers(), params=params)
    if resp.status_code not in (200, 206):
        if strict:
            if resp.status_code == 404:
                raise FileNotFoundError("emotion_material_source_not_found")
            raise RuntimeError("emotion_period_source_unavailable")
        raise RuntimeError(f"Supabase GET failed: {resp.status_code} {(resp.text or '')[:800]}")
    try:
        data = resp.json()
    except Exception:
        if strict:
            raise RuntimeError("emotion_period_source_unavailable") from None
        return []
    if strict and (not isinstance(data, list) or any(not isinstance(row, dict) for row in data)):
        raise RuntimeError("emotion_period_source_unavailable")
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    return []


def _row_is_secret(row: Dict[str, Any]) -> bool:
    v = row.get("is_secret")
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v or "").strip().lower()
    return s in ("1", "true", "t", "yes", "y", "on")


def _iso_ms_z(dt: datetime) -> str:
    """UTC ISO string with milliseconds (JS-like)."""
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _jst_midnight_utc(year: int, month: int, day: int) -> datetime:
    """JSTの指定日 00:00 を UTC datetime で返す。"""
    jst_dt = datetime(year, month, day, 0, 0, 0, 0, tzinfo=JST)
    return jst_dt.astimezone(timezone.utc)


def _is_emotion_period_scope(scope: str) -> bool:
    sc = str(scope or "").strip()
    return bool(
        sc.startswith("emotion_daily:")
        or sc.startswith("emotion_weekly:")
        or sc.startswith("emotion_monthly:")
    )


def _parse_emotion_period_scope(scope: str) -> Dict[str, Any]:
    """Parse emotion period scope and return period boundaries.

    Supported scopes:
    - emotion_daily:YYYY-MM-DD   (target day in JST)
    - emotion_weekly:YYYY-MM-DD  (dist boundary date in JST, typically Sunday 00:00 JST)
    - emotion_monthly:YYYY-MM    (report month, used for 28-day monthly window)
    """
    sc = str(scope or "").strip()
    if sc.startswith("emotion_daily:"):
        s = sc.split(":", 1)[1].strip()
        try:
            y, m, d = [int(x) for x in s.split("-")]
        except Exception:
            raise ValueError(f"Invalid daily scope: {sc}")

        period_start_utc = _jst_midnight_utc(y, m, d)
        period_end_utc = (period_start_utc + DAY) - timedelta(milliseconds=1)
        prev_period_start_utc = period_start_utc - DAY
        prev_period_end_utc = period_start_utc - timedelta(milliseconds=1)
        return {
            "kind": "daily",
            "scope": sc,
            "timezone": "Asia/Tokyo",
            "report_date": f"{y:04d}-{m:02d}-{d:02d}",
            "period_start_utc": period_start_utc,
            "period_end_utc": period_end_utc,
            "period_start_iso": _iso_ms_z(period_start_utc),
            "period_end_iso": _iso_ms_z(period_end_utc),
            "prev_period_start_utc": prev_period_start_utc,
            "prev_period_end_utc": prev_period_end_utc,
            "prev_period_start_iso": _iso_ms_z(prev_period_start_utc),
            "prev_period_end_iso": _iso_ms_z(prev_period_end_utc),
        }

    if sc.startswith("emotion_weekly:"):
        s = sc.split(":", 1)[1].strip()
        try:
            y, m, d = [int(x) for x in s.split("-")]
        except Exception:
            raise ValueError(f"Invalid weekly scope: {sc}")
        dist_utc = _jst_midnight_utc(y, m, d)
        period_start_utc = dist_utc - 7 * DAY
        period_end_utc = dist_utc - timedelta(milliseconds=1)
        return {
            "kind": "weekly",
            "scope": sc,
            "timezone": "Asia/Tokyo",
            "dist_jst": f"{y:04d}-{m:02d}-{d:02d}",
            "dist_utc": dist_utc,
            "period_start_utc": period_start_utc,
            "period_end_utc": period_end_utc,
            "period_start_iso": _iso_ms_z(period_start_utc),
            "period_end_iso": _iso_ms_z(period_end_utc),
        }

    if sc.startswith("emotion_monthly:"):
        s = sc.split(":", 1)[1].strip()
        try:
            y, m = [int(x) for x in s.split("-")]
        except Exception:
            raise ValueError(f"Invalid monthly scope: {sc}")

        # dist = next month 1st 00:00 JST
        if m == 12:
            ny, nm = y + 1, 1
        else:
            ny, nm = y, m + 1
        dist_utc = _jst_midnight_utc(ny, nm, 1)
        period_start_utc = dist_utc - 28 * DAY
        period_end_utc = dist_utc - timedelta(milliseconds=1)
        return {
            "kind": "monthly_28d",
            "scope": sc,
            "timezone": "Asia/Tokyo",
            "report_month": f"{y:04d}-{m:02d}",
            "dist_jst": f"{ny:04d}-{nm:02d}-01",
            "dist_utc": dist_utc,
            "period_start_utc": period_start_utc,
            "period_end_utc": period_end_utc,
            "period_start_iso": _iso_ms_z(period_start_utc),
            "period_end_iso": _iso_ms_z(period_end_utc),
        }

    raise ValueError(f"Unsupported scope: {sc}")


async def fetch_emotions_in_range(
    user_id: str,
    *,
    start_iso: str,
    end_iso: str,
    include_secret: bool,
    page_size: int = 1000,
    max_rows: Optional[int] = 20000,
) -> List[Dict[str, Any]]:
    """Fetch emotion rows in a period range (for aggregation / period snapshots).

    Uses stable pagination. Period snapshot owners pass None for complete input.
    """
    uid = str(user_id or "").strip()
    if not uid:
        return []

    out: List[Dict[str, Any]] = []
    offset = 0
    ps = max(1, int(page_size or 1000))
    mx = None if max_rows is None else max(ps, int(max_rows or 20000))

    while True:
        limit = ps if mx is None else min(ps, mx - len(out))
        if limit <= 0:
            break

        params: List[Tuple[str, str]] = [
            ("select", "id,created_at,emotions,emotion_details,memo,memo_action,is_secret,emotion_strength_avg,category"),
            ("user_id", f"eq.{uid}"),
            ("created_at", f"gte.{start_iso}"),
            ("created_at", f"lte.{end_iso}"),
            ("order", "created_at.asc,id.asc"),
            ("limit", str(limit)),
            ("offset", str(offset)),
        ]
        if not include_secret:
            params.append(("is_secret", "eq.false"))

        rows = await _sb_get_json("/rest/v1/emotions", params=params, timeout=10.0, strict=True)
        if not rows:
            break

        out.extend(rows)
        offset += len(rows)

    return out


def emotion_row_is_self_insight_only(row: Dict[str, Any]) -> bool:
    """Return True when the row contains only the SELF_INSIGHT label.

    Mixed rows (e.g. 自己理解 + 他感情) are treated as valid emotion inputs.
    """
    if not isinstance(row, dict):
        return False

    details = row.get("emotion_details")
    if isinstance(details, list):
        types: List[str] = []
        for it in details:
            if not isinstance(it, dict):
                continue
            t = str(it.get("type") or "").strip()
            if t:
                types.append(t)
        if types:
            return all(t == "自己理解" for t in types)

    emos = row.get("emotions")
    if isinstance(emos, list):
        types = [str(t or "").strip() for t in emos if str(t or "").strip()]
        if types:
            return all(t == "自己理解" for t in types)

    return False


def filter_self_insight_only_emotion_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Drop rows that are made only of the SELF_INSIGHT label."""
    out: List[Dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if emotion_row_is_self_insight_only(row):
            continue
        out.append(row)
    return out


async def get_emotion_period_public_input_stats(*, user_id: str, scope: str) -> Dict[str, Any]:
    """Return public effective input counts for an emotion period scope.

    This is used by report ensure / worker defensive checks to distinguish
    between a real failure and an intentional skip caused by zero usable input.
    """
    uid = str(user_id or "").strip()
    sc = str(scope or "").strip()
    if not uid:
        raise ValueError("user_id is required")
    if not sc:
        raise ValueError("scope is required")

    info = _parse_emotion_period_scope(sc)
    start_iso = str(info.get("period_start_iso") or "").strip()
    end_iso = str(info.get("period_end_iso") or "").strip()
    if not start_iso or not end_iso:
        raise ValueError(f"Invalid emotion period scope: {sc}")

    public_rows = await fetch_emotions_in_range(
        uid,
        start_iso=start_iso,
        end_iso=end_iso,
        include_secret=False,
        max_rows=None,
    )
    filtered_rows = filter_self_insight_only_emotion_rows(public_rows)

    kind = str(info.get("kind") or "")
    if kind == "daily":
        period_meta = {
            "type": "daily",
            "timezone": info.get("timezone") or "Asia/Tokyo",
            "reportDate": info.get("report_date"),
            "periodStartIso": start_iso,
            "periodEndIso": end_iso,
            "previousPeriodStartIso": str(info.get("prev_period_start_iso") or "").strip(),
            "previousPeriodEndIso": str(info.get("prev_period_end_iso") or "").strip(),
        }
    elif kind == "weekly":
        period_meta = {
            "type": "weekly",
            "timezone": info.get("timezone") or "Asia/Tokyo",
            "distJst": info.get("dist_jst"),
            "periodStartIso": start_iso,
            "periodEndIso": end_iso,
        }
    else:
        period_meta = {
            "type": "monthly_28d",
            "timezone": info.get("timezone") or "Asia/Tokyo",
            "reportMonth": info.get("report_month"),
            "distJst": info.get("dist_jst"),
            "periodStartIso": start_iso,
            "periodEndIso": end_iso,
        }

    return {
        "status": "ok",
        "user_id": uid,
        "scope": sc,
        "fetched_public_rows": len(public_rows),
        "effective_public_rows": len(filtered_rows),
        "has_input": bool(filtered_rows),
        "period": period_meta,
    }


def _is_self_insight_only_row(row: Dict[str, Any]) -> bool:
    """Return True only when the row contains no emotion other than 自己理解."""
    details = row.get("emotion_details")
    if isinstance(details, list):
        types = []
        for it in details:
            if not isinstance(it, dict):
                continue
            t = str(it.get("type") or "").strip()
            if t:
                types.append(t)
        if types:
            return all(t == "自己理解" for t in types)

    emos = row.get("emotions")
    if isinstance(emos, list):
        types = [str(t or "").strip() for t in emos if str(t or "").strip()]
        if types:
            return all(t == "自己理解" for t in types)

    return False


def _exclude_rows_by_ids(rows: List[Dict[str, Any]], excluded_ids: set[str]) -> List[Dict[str, Any]]:
    if not excluded_ids:
        return list(rows or [])
    return [r for r in (rows or []) if str(r.get("id") or "") not in excluded_ids]


async def _load_emotion_period_current_materials(*, user_id: str, scope: str) -> Dict[str, Any]:
    uid = str(user_id or "").strip()
    sc = str(scope or "").strip()
    if not uid:
        raise ValueError("user_id is required")
    if not sc:
        raise ValueError("scope is required")

    info = _parse_emotion_period_scope(sc)
    period_start_iso = str(info.get("period_start_iso") or "").strip()
    period_end_iso = str(info.get("period_end_iso") or "").strip()
    if not period_start_iso or not period_end_iso:
        raise ValueError(f"Invalid period in scope: {sc}")

    internal_rows = await fetch_emotions_in_range(uid, start_iso=period_start_iso,
        end_iso=period_end_iso, include_secret=True, max_rows=None)
    meta = list(internal_rows)
    public_rows_data = [row for row in internal_rows if not _row_is_secret(row)]

    exclude_ids = {str(r.get("id") or "") for r in internal_rows if _is_self_insight_only_row(r)}
    if exclude_ids:
        meta = _exclude_rows_by_ids(meta, exclude_ids)
        internal_rows = _exclude_rows_by_ids(internal_rows, exclude_ids)
        public_rows_data = _exclude_rows_by_ids(public_rows_data, exclude_ids)

    total_rows = len(meta)
    secret_rows = sum(1 for r in meta if bool(r.get("is_secret")))
    public_rows = total_rows - secret_rows

    return {
        "scope_info": info,
        "meta": meta,
        "internal_rows": internal_rows,
        "public_rows_data": public_rows_data,
        "counts": {
            "total": total_rows,
            "public": public_rows,
            "secret": secret_rows,
        },
    }


async def get_emotion_period_public_input_status(*, user_id: str, scope: str) -> Dict[str, Any]:
    loaded = await _load_emotion_period_current_materials(user_id=user_id, scope=scope)
    return {
        "status": "ok",
        "user_id": str(user_id or "").strip(),
        "scope": str(scope or "").strip(),
        "counts": dict(loaded.get("counts") or {}),
        "period": loaded.get("scope_info") or {},
        "has_public_input": int(((loaded.get("counts") or {}).get("public") or 0)) > 0,
    }
