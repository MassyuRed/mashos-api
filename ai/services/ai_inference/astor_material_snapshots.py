# -*- coding: utf-8 -*-
"""astor_material_snapshots.py

Phase X: Central Material Snapshot Generator (v1)
------------------------------------------------

目的
- ユーザーの入力（materials）を「材料スナップショット」としてまとめる。
- internal/public を同時に生成し、後続の生成/公開判定の土台を作る。

v1 のスコープ
- まずは `emotions` テーブル（InputScreen相当）を対象にする。
- MyModelCreate / Echoes / Discoveries は後続フェーズで追加できる設計にする。

重要な方針（国家仕様）
- internal: secret を含む材料
- public  : secret を除外した材料
- source_hash は「材料集合の指紋」として計算し、同じ材料なら再生成をスキップできるようにする。

環境変数
- SUPABASE_URL
- SUPABASE_SERVICE_ROLE_KEY
- MATERIAL_SNAPSHOTS_TABLE (default: material_snapshots)
- SNAPSHOT_SCOPE_DEFAULT (default: global)
- SNAPSHOT_RECENT_EMOTIONS_LIMIT (default: 200)
- SNAPSHOT_META_PAGE_SIZE (default: 1000)
- SNAPSHOT_META_MAX_ROWS (default: 20000)

注意
- material_snapshots テーブルは別途用意する必要がある。
  (このパッチはコード導入のみ。SQLは別ファイルで同梱可)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hashlib
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID, uuid4

import httpx

from piece_text_formatter import sanitize_reflection_context_text

# Downstream jobs are best-effort.
try:
    from astor_job_queue import enqueue_job  # type: ignore
except Exception:  # pragma: no cover
    enqueue_job = None  # type: ignore


logger = logging.getLogger("astor_material_snapshots")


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

MATERIAL_SNAPSHOTS_TABLE = (os.getenv("MATERIAL_SNAPSHOTS_TABLE") or "material_snapshots").strip() or "material_snapshots"

SNAPSHOT_SCOPE_DEFAULT = (os.getenv("SNAPSHOT_SCOPE_DEFAULT") or "global").strip() or "global"

try:
    SNAPSHOT_RECENT_EMOTIONS_LIMIT = int(os.getenv("SNAPSHOT_RECENT_EMOTIONS_LIMIT", "200") or "200")
except Exception:
    SNAPSHOT_RECENT_EMOTIONS_LIMIT = 200

try:
    SNAPSHOT_META_PAGE_SIZE = int(os.getenv("SNAPSHOT_META_PAGE_SIZE", "1000") or "1000")
except Exception:
    SNAPSHOT_META_PAGE_SIZE = 1000

try:
    SNAPSHOT_META_MAX_ROWS = int(os.getenv("SNAPSHOT_META_MAX_ROWS", "20000") or "20000")
except Exception:
    SNAPSHOT_META_MAX_ROWS = 20000



try:
    SNAPSHOT_SELF_STRUCTURE_PAGE_SIZE = int(os.getenv("SNAPSHOT_SELF_STRUCTURE_PAGE_SIZE", "1000") or "1000")
except Exception:
    SNAPSHOT_SELF_STRUCTURE_PAGE_SIZE = 1000

try:
    SNAPSHOT_SELF_STRUCTURE_MAX_ROWS = int(os.getenv("SNAPSHOT_SELF_STRUCTURE_MAX_ROWS", "20000") or "20000")
except Exception:
    SNAPSHOT_SELF_STRUCTURE_MAX_ROWS = 20000


ECHO_INPUTS_TABLE = (
    os.getenv("ECHO_INPUTS_TABLE")
    or os.getenv("COCOLON_MYMODEL_QNA_ECHOES_TABLE")
    or "mymodel_qna_echoes"
).strip()
ECHO_USER_ID_COLUMN = (
    os.getenv("ECHO_USER_ID_COLUMN")
    or "viewer_user_id"
).strip() or "viewer_user_id"

DISCOVERY_INPUTS_TABLE = (
    os.getenv("DISCOVERY_INPUTS_TABLE")
    or os.getenv("COCOLON_MYMODEL_QNA_DISCOVERY_LOGS_TABLE")
    or "mymodel_qna_discovery_logs"
).strip()
DISCOVERY_USER_ID_COLUMN = (
    os.getenv("DISCOVERY_USER_ID_COLUMN")
    or "viewer_user_id"
).strip() or "viewer_user_id"

TODAY_QUESTION_ANSWERS_TABLE = (os.getenv("TODAY_QUESTION_ANSWERS_TABLE") or "today_question_answers").strip() or "today_question_answers"




# --- Emotion period scopes (weekly/monthly) ---
# JST fixed (UTC+9) to match MyWeb report definitions.
JST_OFFSET = timedelta(hours=9)
JST = timezone(JST_OFFSET)
DAY = timedelta(days=1)

# Strength weights (match client / api_analysis_reports)
STRENGTH_SCORE: Dict[str, int] = {"weak": 1, "medium": 2, "strong": 3}

# Emotion mapping (JP labels -> keys)
JP_TO_KEY: Dict[str, str] = {
    "喜び": "joy",
    "悲しみ": "sadness",
    "不安": "anxiety",
    "怒り": "anger",
    "平穏": "calm",
}
EMOTION_KEYS: Tuple[str, ...] = ("joy", "sadness", "anxiety", "anger", "calm")
KEY_TO_JP: Dict[str, str] = {v: k for k, v in JP_TO_KEY.items()}

def _now_iso_z() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _has_supabase_config() -> bool:
    return bool(SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY)


def _sb_headers_json(*, prefer: str = "return=minimal") -> Dict[str, str]:
    return {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
        "Prefer": prefer,
    }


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


async def _sb_post_json(path: str, *, json_body: Any, timeout: float = 8.0, prefer: str = "return=minimal") -> httpx.Response:
    if not _has_supabase_config():
        raise RuntimeError("Supabase config missing")
    url = f"{SUPABASE_URL}{path}"
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, headers=_sb_headers_json(prefer=prefer), json=json_body)
    return resp


async def _fetch_latest_snapshot_meta(
    user_id: str,
    *,
    scope: str,
    snapshot_type: str,
) -> Optional[Dict[str, Any]]:
    """Fetch latest snapshot row meta (id/source_hash/created_at) for downstream jobs."""
    uid = str(user_id or "").strip()
    if not uid:
        return None
    sc = str(scope or "").strip() or SNAPSHOT_SCOPE_DEFAULT
    st = str(snapshot_type or "").strip() or "public"

    rows = await _sb_get_json(
        f"/rest/v1/{MATERIAL_SNAPSHOTS_TABLE}",
        params=[
            ("select", "id,source_hash,created_at"),
            ("user_id", f"eq.{uid}"),
            ("scope", f"eq.{sc}"),
            ("snapshot_type", f"eq.{st}"),
            ("order", "created_at.desc"),
            ("limit", "1"),
        ],
        timeout=8.0,
    )
    if rows:
        return rows[0]
    return None


def _latest_weekly_scope_for_now(now_utc: Optional[datetime] = None) -> str:
    dt = (now_utc or datetime.now(timezone.utc)).astimezone(JST)
    days_back = (dt.weekday() + 1) % 7  # Sunday=0 boundary
    last_sun = dt.date() - timedelta(days=days_back)
    return f"emotion_weekly:{last_sun.year:04d}-{last_sun.month:02d}-{last_sun.day:02d}"


def _latest_monthly_scope_for_now(now_utc: Optional[datetime] = None) -> str:
    dt = (now_utc or datetime.now(timezone.utc)).astimezone(JST)
    if dt.month == 1:
        y, m = dt.year - 1, 12
    else:
        y, m = dt.year, dt.month - 1
    return f"emotion_monthly:{y:04d}-{m:02d}"


async def fetch_emotion_meta_for_hash(user_id: str, *, start_iso: Optional[str] = None, end_iso: Optional[str] = None) -> List[Dict[str, Any]]:
    """Fetch source fields used by the emotion material identity.

    Uses pagination and caps at SNAPSHOT_META_MAX_ROWS to avoid runaway loads.
    """
    uid = str(user_id or "").strip()
    if not uid:
        return []

    out: List[Dict[str, Any]] = []
    offset = 0
    page_size = max(1, int(SNAPSHOT_META_PAGE_SIZE))
    max_rows = max(1000, int(SNAPSHOT_META_MAX_ROWS))

    while True:
        limit = min(page_size, max_rows - len(out))
        if limit <= 0:
            break

        
        params: List[Tuple[str, str]] = [
            ("select", "id,created_at,is_secret,memo,memo_action,category,emotions,emotion_details,emotion_strength_avg"),
            ("user_id", f"eq.{uid}"),
        ]
        if start_iso:
            params.append(("created_at", f"gte.{start_iso}"))
        if end_iso:
            params.append(("created_at", f"lte.{end_iso}"))
        params.extend(
            [
                ("order", "created_at.asc,id.asc"),
                ("limit", str(limit)),
                ("offset", str(offset)),
            ]
        )

        rows = await _sb_get_json(
            "/rest/v1/emotions",
            params=params,
            strict=True,
        )
        if not rows:
            break

        out.extend(rows)
        offset += len(rows)

    return out


async def fetch_recent_emotions(user_id: str, *, include_secret: bool) -> List[Dict[str, Any]]:
    """Fetch recent emotion rows (for snapshot payload)."""
    uid = str(user_id or "").strip()
    if not uid:
        return []

    rows: List[Dict[str, Any]] = []
    maximum = max(1, int(SNAPSHOT_RECENT_EMOTIONS_LIMIT))
    while len(rows) < maximum:
        params: List[Tuple[str, str]] = [
            ("select", "id,created_at,emotions,emotion_details,memo,memo_action,is_secret,emotion_strength_avg,category"),
            ("user_id", f"eq.{uid}"),
            ("order", "created_at.desc,id.desc"),
            ("limit", str(maximum - len(rows))),
            ("offset", str(len(rows))),
        ]
        if not include_secret:
            params.append(("is_secret", "eq.false"))
        page = await _sb_get_json("/rest/v1/emotions", params=params, strict=True)
        if not page:
            break
        rows.extend(page)
    # order is desc; make it asc for readability
    return list(reversed(rows))


def _emotion_input_content_signature(row: Dict[str, Any]) -> str:
    """Fingerprint every input dimension without retaining source text in metadata."""
    content = {key: row.get(key) for key in (
        "memo", "memo_action", "category", "emotions", "emotion_details", "emotion_strength_avg",
    )}
    encoded = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def compute_source_hash_from_emotion_meta(
    *,
    user_id: str,
    scope: str,
    snapshot_type: str,
    meta_rows: List[Dict[str, Any]],
) -> str:
    """Fingerprint membership, visibility and complete emotion input contents."""
    uid = str(user_id or "").strip()
    sc = str(scope or "").strip() or SNAPSHOT_SCOPE_DEFAULT
    st = str(snapshot_type or "").strip() or "internal"

    h = hashlib.sha256()
    h.update(f"v2|{uid}|{sc}|{st}|".encode("utf-8"))

    for r in sorted(meta_rows, key=lambda row: (str(row.get("created_at") or ""), str(row.get("id") or ""))):
        rid = str(r.get("id") or "")
        created_at = str(r.get("created_at") or "")
        is_secret = bool(r.get("is_secret"))
        # public snapshots should exclude secret rows entirely
        if st == "public" and is_secret:
            continue
        content_sig = _emotion_input_content_signature(r)
        h.update((rid + "|" + created_at + "|" + ("1" if is_secret else "0") + "|" + content_sig + "\n").encode("utf-8"))

    return h.hexdigest()


def build_snapshot_payload(
    *,
    scope: str,
    snapshot_type: str,
    source_hash: str,
    summary: Dict[str, Any],
    views: Dict[str, Any],
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "version": "v2",
        "scope": scope,
        "snapshot_type": snapshot_type,
        "source_hash": source_hash,
        "generated_at": _now_iso_z(),
        "summary": summary or {},
        "views": views or {},
    }
    # Worker compatibility: expose aliases at payload root as well.
    if isinstance(views, dict):
        if "self_structure_view" in views:
            payload["self_structure_view"] = views.get("self_structure_view")
        if "premium_reflection_view" in views:
            payload["premium_reflection_view"] = views.get("premium_reflection_view")
        if "reflection_reaction_view" in views:
            payload["reflection_reaction_view"] = views.get("reflection_reaction_view")
        if "emotions_recent" in views:
            payload["emotions_recent"] = views.get("emotions_recent")
    return payload


async def _safe_optional_sb_get_json(path: str, *, params: List[Tuple[str, str]], timeout: float = 8.0) -> List[Dict[str, Any]]:
    try:
        return await _sb_get_json(path, params=params, timeout=timeout)
    except Exception as exc:
        logger.debug("optional Supabase GET failed: path=%s err=%s", path, exc)
        return []


def _row_is_secret(row: Dict[str, Any]) -> bool:
    v = row.get("is_secret")
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v or "").strip().lower()
    return s in ("1", "true", "t", "yes", "y", "on")


def _row_created_at(row: Dict[str, Any]) -> str:
    return str(row.get("created_at") or row.get("updated_at") or "")


def _row_updated_at(row: Dict[str, Any]) -> str:
    return str(row.get("updated_at") or row.get("created_at") or "")


def _row_timestamp(row: Dict[str, Any]) -> str:
    return str(row.get("created_at") or row.get("updated_at") or _now_iso_z())


def _pick_first_text(row: Dict[str, Any], keys: List[str]) -> str:
    for k in keys:
        v = row.get(k)
        if v is None:
            continue
        s = str(v).strip()
        if s:
            return s
    return ""


def _normalize_category_values(value: Any) -> List[str]:
    raw_items: List[str] = []

    if isinstance(value, list):
        raw_items = [str(x or "").strip() for x in value]
    elif isinstance(value, (tuple, set)):
        raw_items = [str(x or "").strip() for x in list(value)]
    elif isinstance(value, str):
        s = value.strip()
        if not s:
            raw_items = []
        else:
            # JSON array fallback
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    raw_items = [str(x or "").strip() for x in parsed]
                else:
                    raw_items = [s]
            except Exception:
                # PostgREST / PG array-ish fallback: {a,b} or a,b
                if s.startswith("{") and s.endswith("}"):
                    inner = s[1:-1]
                    raw_items = [part.strip().strip('\"') for part in inner.split(",")]
                elif "," in s:
                    raw_items = [part.strip() for part in s.split(",")]
                else:
                    raw_items = [s]
    elif value is None:
        raw_items = []
    else:
        raw_items = [str(value).strip()]

    out: List[str] = []
    seen = set()
    for item in raw_items:
        s = str(item or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def _category_signature(value: Any) -> str:
    cats = _normalize_category_values(value)
    return "|".join(cats)


def _normalize_emotion_signals_all(row: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    details = row.get("emotion_details")
    if isinstance(details, list):
        for it in details:
            if not isinstance(it, dict):
                continue
            t = str(it.get("type") or "").strip()
            if t:
                out.append(t)
    emos = row.get("emotions")
    if isinstance(emos, list):
        for it in emos:
            s = str(it or "").strip()
            if s:
                out.append(s)
    seen = set()
    uniq: List[str] = []
    for s in out:
        if s in seen:
            continue
        seen.add(s)
        uniq.append(s)
    return uniq


def compute_source_hash_from_material_meta(
    *,
    user_id: str,
    scope: str,
    snapshot_type: str,
    meta_rows: List[Dict[str, Any]],
) -> str:
    uid = str(user_id or "").strip()
    sc = str(scope or "").strip() or SNAPSHOT_SCOPE_DEFAULT
    st = str(snapshot_type or "").strip() or "internal"

    h = hashlib.sha256()
    h.update(f"v2|{uid}|{sc}|{st}|".encode("utf-8"))

    rows = sorted(
        meta_rows or [],
        key=lambda r: (
            str(r.get("material_kind") or ""),
            str(r.get("created_at") or ""),
            str(r.get("updated_at") or ""),
            str(r.get("id") or ""),
        ),
    )
    for r in rows:
        is_secret = _row_is_secret(r)
        if st == "public" and is_secret:
            continue
        h.update(
            (
                str(r.get("material_kind") or "") + "|"
                + str(r.get("id") or "") + "|"
                + str(r.get("created_at") or "") + "|"
                + str(r.get("updated_at") or "") + "|"
                + ("1" if is_secret else "0") + "|"
                + str(r.get("content_sig") or "") + "\n"
            ).encode("utf-8")
        )

    return h.hexdigest()


async def _fetch_optional_rows_by_user(
    *,
    table: str,
    user_id: str,
    user_id_column: str = "user_id",
    include_secret: bool = True,
    page_size: int = SNAPSHOT_SELF_STRUCTURE_PAGE_SIZE,
    max_rows: int = SNAPSHOT_SELF_STRUCTURE_MAX_ROWS,
) -> List[Dict[str, Any]]:
    tbl = str(table or "").strip()
    uid = str(user_id or "").strip()
    col = str(user_id_column or "user_id").strip() or "user_id"
    if not tbl or not uid:
        return []

    out: List[Dict[str, Any]] = []
    offset = 0
    ps = max(1, int(page_size or 1000))
    mx = max(ps, int(max_rows or 20000))

    while True:
        limit = min(ps, mx - offset)
        if limit <= 0:
            break

        try:
            rows = await _sb_get_json(
                f"/rest/v1/{tbl}",
                params=[
                    ("select", "*"),
                    (col, f"eq.{uid}"),
                    ("order", "created_at.asc,id.asc"),
                    ("limit", str(limit)),
                    ("offset", str(offset)),
                ],
                timeout=10.0,
                strict=True,
            )
        except FileNotFoundError:
            # An optional source may be absent, but a failed later page is
            # never evidence that the source ended successfully.
            if offset == 0:
                return []
            raise
        if not rows:
            break

        offset += len(rows)
        if not include_secret:
            rows = [r for r in rows if not _row_is_secret(r)]

        out.extend(rows)

    out.sort(key=lambda r: (_row_created_at(r), str(r.get("id") or "")))
    return out


async def fetch_emotions_for_self_structure(
    user_id: str,
    *,
    include_secret: bool,
    page_size: int = SNAPSHOT_SELF_STRUCTURE_PAGE_SIZE,
    max_rows: int = SNAPSHOT_SELF_STRUCTURE_MAX_ROWS,
) -> List[Dict[str, Any]]:
    uid = str(user_id or "").strip()
    if not uid:
        return []

    out: List[Dict[str, Any]] = []
    offset = 0
    ps = max(1, int(page_size or 1000))
    mx = max(ps, int(max_rows or 20000))

    while True:
        limit = min(ps, mx - len(out))
        if limit <= 0:
            break

        params: List[Tuple[str, str]] = [
            ("select", "id,created_at,emotions,emotion_details,memo,memo_action,is_secret,emotion_strength_avg,category"),
            ("user_id", f"eq.{uid}"),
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


async def fetch_emotions_for_premium_reflection(
    user_id: str,
    *,
    include_secret: bool,
    page_size: int = SNAPSHOT_SELF_STRUCTURE_PAGE_SIZE,
    max_rows: int = SNAPSHOT_SELF_STRUCTURE_MAX_ROWS,
) -> List[Dict[str, Any]]:
    """Fetch InputScreen rows for Premium Reflections.

    Intentionally uses `select=*` so future category fields added to emotions
    are automatically available without further snapshot patches.
    """
    uid = str(user_id or "").strip()
    if not uid:
        return []

    out: List[Dict[str, Any]] = []
    offset = 0
    ps = max(1, int(page_size or 1000))
    mx = max(ps, int(max_rows or 20000))

    while True:
        limit = min(ps, mx - len(out))
        if limit <= 0:
            break

        params: List[Tuple[str, str]] = [
            ("select", "*"),
            ("user_id", f"eq.{uid}"),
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



async def fetch_echo_rows_for_self_structure(user_id: str, *, include_secret: bool) -> List[Dict[str, Any]]:
    rows = await _fetch_optional_rows_by_user(
        table=ECHO_INPUTS_TABLE,
        user_id=user_id,
        user_id_column=ECHO_USER_ID_COLUMN,
        include_secret=include_secret,
    )
    if include_secret:
        return rows
    return [_sanitize_public_reaction_context_row(row) for row in (rows or []) if isinstance(row, dict)]


async def fetch_discovery_rows_for_self_structure(user_id: str, *, include_secret: bool) -> List[Dict[str, Any]]:
    rows = await _fetch_optional_rows_by_user(
        table=DISCOVERY_INPUTS_TABLE,
        user_id=user_id,
        user_id_column=DISCOVERY_USER_ID_COLUMN,
        include_secret=include_secret,
    )
    if include_secret:
        return rows
    return [_sanitize_public_reaction_context_row(row) for row in (rows or []) if isinstance(row, dict)]


async def fetch_today_question_rows_for_self_structure(user_id: str, *, include_secret: bool) -> List[Dict[str, Any]]:
    return await _fetch_optional_rows_by_user(
        table=TODAY_QUESTION_ANSWERS_TABLE,
        user_id=user_id,
        user_id_column="user_id",
        include_secret=include_secret,
    )



def _sanitize_public_reaction_context_row(row: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(row, dict):
        return {}
    out = dict(row)
    out["context_answer"] = sanitize_reflection_context_text(row.get("context_answer"))
    return out


def _material_meta_rows_from_rows(material_kind: str, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    mk = str(material_kind or "").strip()
    out: List[Dict[str, Any]] = []
    for r in rows or []:
        row: Dict[str, Any] = {
            "material_kind": mk,
            "id": str(r.get("id") or ""),
            "created_at": _row_created_at(r),
            "updated_at": _row_updated_at(r),
            "is_secret": _row_is_secret(r),
        }
        if mk == "emotion_input":
            row["content_sig"] = _emotion_input_content_signature(r)
        elif mk == "echo":
            row["content_sig"] = "|".join([
                str(r.get("q_instance_id") or ""),
                str(r.get("q_key") or ""),
                str(r.get("strength") or ""),
                str(r.get("memo") or ""),
                str(r.get("context_source_type") or ""),
                str(r.get("context_question") or ""),
                str(r.get("context_answer") or ""),
                str(r.get("context_topic_key") or ""),
                str(r.get("context_category") or ""),
            ])
        elif mk == "discovery":
            row["content_sig"] = "|".join([
                str(r.get("q_instance_id") or ""),
                str(r.get("q_key") or ""),
                str(r.get("category") or ""),
                str(r.get("memo") or ""),
                str(r.get("context_source_type") or ""),
                str(r.get("context_question") or ""),
                str(r.get("context_answer") or ""),
                str(r.get("context_topic_key") or ""),
                str(r.get("context_category") or ""),
            ])
        elif mk == "today_question":
            row["content_sig"] = "|".join([
                str(r.get("service_day_key") or ""),
                str(r.get("question_key") or ""),
                str(r.get("question_version") or ""),
                str(r.get("answer_mode") or ""),
                str(r.get("selected_choice_key") or ""),
                str(r.get("free_text") or ""),
                str(r.get("question_origin") or ""),
                str(r.get("personal_question_id") or ""),
                str(r.get("source_id") or ""),
                str(r.get("anchor_text") or ""),
                str(r.get("question_type") or ""),
                str(r.get("edited_at") or r.get("answered_at") or ""),
            ])
        out.append(row)
    return out


def _dedupe_material_meta_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    for r in rows or []:
        key = (str(r.get("material_kind") or ""), str(r.get("id") or ""))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def _emotion_row_to_self_structure_item(row: Dict[str, Any]) -> Dict[str, Any]:
    categories = _normalize_category_values(row.get("category"))
    return {
        "source_type": "emotion_input",
        "source_id": str(row.get("id") or ""),
        "timestamp": _row_timestamp(row),
        "text_primary": str(row.get("memo") or ""),
        "text_secondary": str(row.get("memo_action") or ""),
        "prompt_key": None,
        "question_text": None,
        "category": categories[0] if categories else None,
        "categories": categories,
        "emotion_signals": _normalize_emotion_signals_all(row),
        "action_signals": [],
        "social_signals": [],
        "source_weight": 1.0,
    }



def _extract_reflection_categories(row: Dict[str, Any]) -> List[str]:
    for key in [
        "category",
        "category_key",
        "category_name",
        "input_category",
        "selected_category",
        "context_category",
    ]:
        if key in row:
            cats = _normalize_category_values(row.get(key))
            if cats:
                return cats
    return []


def _emotion_row_to_premium_reflection_items(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    categories = _extract_reflection_categories(row)
    if not categories:
        return []

    base_source_id = str(row.get("id") or "")
    out: List[Dict[str, Any]] = []
    for cat in categories:
        out.append({
            "source_type": "emotion_input",
            "source_id": f"{base_source_id}:{cat}",
            "material_source_id": base_source_id,
            "timestamp": _row_timestamp(row),
            "category": cat,
            "categories": categories,
            "text_primary": str(row.get("memo") or ""),
            "text_secondary": str(row.get("memo_action") or ""),
            "emotion_signals": _normalize_emotion_signals_all(row),
            "question_text": None,
            "source_weight": 1.0,
        })
    return out



def build_premium_reflection_view(
    *,
    emotion_rows: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Build public-safe material view for Premium Reflection generation.

    Premium Reflections are generated only from secret-OFF InputScreen rows,
    so this view is intentionally public-safe.
    """
    items: List[Dict[str, Any]] = []

    for row in emotion_rows or []:
        items.extend(_emotion_row_to_premium_reflection_items(row))

    items = [
        it for it in items
        if str(it.get("text_primary") or "").strip() or str(it.get("text_secondary") or "").strip()
    ]
    items.sort(key=lambda r: (str(r.get("timestamp") or ""), str(r.get("source_id") or "")))

    timestamps = [str(it.get("timestamp") or "") for it in items if str(it.get("timestamp") or "").strip()]
    category_counts: Dict[str, int] = {}
    for it in items:
        cat = str(it.get("category") or "").strip()
        if not cat:
            continue
        category_counts[cat] = category_counts.get(cat, 0) + 1

    return {
        "version": "premium_reflection_view.v1",
        "items": items,
        "source_counts": {
            "emotion_input": len(emotion_rows or []),
        },
        "category_counts": category_counts,
        "time_span_start": timestamps[0] if timestamps else None,
        "time_span_end": timestamps[-1] if timestamps else None,
    }


def _echo_row_to_self_structure_item(row: Dict[str, Any]) -> Dict[str, Any]:
    strength = str(row.get("strength") or "").strip().lower()
    signals = ["echo"]
    if strength in {"small", "medium", "large"}:
        signals.append(f"echo_{strength}")

    return {
        "source_type": "echo",
        "source_id": str(row.get("id") or ""),
        "timestamp": _row_timestamp(row),
        "text_primary": _pick_first_text(row, ["memo", "text", "content", "body", "comment_text"]),
        "text_secondary": _pick_first_text(row, ["context_answer", "text_secondary", "context_text", "notes"]),
        "prompt_key": _pick_first_text(row, ["context_topic_key", "prompt_key", "question_key", "q_key"]) or None,
        "question_text": _pick_first_text(row, ["context_question", "question_text", "question", "prompt", "title"]) or None,
        "emotion_signals": [],
        "action_signals": [],
        "social_signals": signals,
        "source_weight": 0.4,
    }


def _discovery_row_to_self_structure_item(row: Dict[str, Any]) -> Dict[str, Any]:
    category = str(row.get("category") or "").strip()
    signals = ["discovery"]
    if category:
        signals.append(f"discovery_{category}")

    return {
        "source_type": "discovery",
        "source_id": str(row.get("id") or ""),
        "timestamp": _row_timestamp(row),
        "text_primary": _pick_first_text(row, ["memo", "text", "content", "body", "comment_text"]),
        "text_secondary": _pick_first_text(row, ["context_answer", "text_secondary", "context_text", "notes"]),
        "prompt_key": _pick_first_text(row, ["context_topic_key", "prompt_key", "question_key", "q_key"]) or None,
        "question_text": _pick_first_text(row, ["context_question", "question_text", "question", "prompt", "title"]) or None,
        "emotion_signals": [],
        "action_signals": [],
        "social_signals": signals,
        "source_weight": 0.4,
    }


def _today_question_row_to_self_structure_item(row: Dict[str, Any]) -> Dict[str, Any]:
    selected_hidden = row.get("selected_choice_hidden_meta_snapshot_json")
    meta: Dict[str, Any] = {}
    if isinstance(selected_hidden, dict):
        meta = selected_hidden
    elif isinstance(selected_hidden, str) and selected_hidden.strip():
        try:
            parsed = json.loads(selected_hidden)
            if isinstance(parsed, dict):
                meta = parsed
        except Exception:
            meta = {}

    analysis_tags = meta.get("analysis_tags")
    if not isinstance(analysis_tags, list):
        if isinstance(analysis_tags, str) and analysis_tags.strip():
            analysis_tags = [analysis_tags.strip()]
        else:
            analysis_tags = []

    answer_mode = str(row.get("answer_mode") or "").strip() or "choice"
    optional_free_text = str(row.get("free_text") or "").strip() or None
    text_primary = ""
    if answer_mode == "free_text":
        text_primary = optional_free_text or ""
    if not text_primary:
        text_primary = str(row.get("selected_choice_label_snapshot") or row.get("selected_choice_key") or "").strip()

    source_anchor = row.get("source_anchor_snapshot_json")
    if isinstance(source_anchor, str) and source_anchor.strip():
        try:
            parsed_anchor = json.loads(source_anchor)
            source_anchor = parsed_anchor if isinstance(parsed_anchor, dict) else None
        except Exception:
            source_anchor = None
    if not isinstance(source_anchor, dict):
        source_anchor = {}

    return {
        "source_type": "today_question",
        "source_id": str(row.get("id") or ""),
        "timestamp": str(row.get("edited_at") or row.get("answered_at") or row.get("created_at") or _now_iso_z()),
        "text_primary": text_primary,
        "text_secondary": str(row.get("question_text_snapshot") or "").strip(),
        "prompt_key": str(row.get("question_key") or "").strip() or None,
        "question_text": str(row.get("question_text_snapshot") or "").strip() or None,
        "emotion_signals": [],
        "action_signals": [],
        "social_signals": [],
        "source_weight": 1.05,
        "answer_mode": answer_mode,
        "choice_key": str(row.get("selected_choice_key") or "").strip() or None,
        "optional_free_text": optional_free_text,
        "question_origin": str(row.get("question_origin") or "static_role_probe").strip() or "static_role_probe",
        "personal_question_id": str(row.get("personal_question_id") or "").strip() or None,
        "source_anchor": source_anchor or None,
        "source_anchor_text": str(row.get("anchor_text") or source_anchor.get("anchor_text") or "").strip() or None,
        "source_anchor_id": str(row.get("source_id") or source_anchor.get("source_id") or "").strip() or None,
        "source_anchor_field": str(row.get("source_field") or source_anchor.get("source_field") or "").strip() or None,
        "question_type": str(row.get("question_type") or source_anchor.get("question_type") or "").strip() or None,
        "role_hint": str(meta.get("role_hint") or "").strip() or None,
        "target_hint": str(meta.get("target_hint") or "").strip() or None,
        "world_kind_hint": str(meta.get("world_kind_hint") or "").strip() or None,
        "analysis_tags": [str(x).strip() for x in (analysis_tags or []) if str(x).strip()],
    }


def build_reflection_reaction_view(
    *,
    echo_rows: List[Dict[str, Any]],
    discovery_rows: List[Dict[str, Any]],
) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []

    for row in echo_rows or []:
        items.append({
            "reaction_type": "echo",
            "source_id": str(row.get("id") or ""),
            "viewer_user_id": str(row.get("viewer_user_id") or ""),
            "target_user_id": str(row.get("target_user_id") or ""),
            "q_instance_id": str(row.get("q_instance_id") or ""),
            "q_key": str(row.get("q_key") or ""),
            "reaction_strength": str(row.get("strength") or "").strip() or None,
            "reaction_category": None,
            "reaction_memo": _pick_first_text(row, ["memo", "text", "content", "body", "comment_text"]) or None,
            "context_source_type": str(row.get("context_source_type") or "").strip() or None,
            "context_question": _pick_first_text(row, ["context_question", "question_text", "question", "prompt", "title"]) or None,
            "context_answer": _pick_first_text(row, ["context_answer", "text_secondary", "context_text", "notes"]) or None,
            "context_topic_key": _pick_first_text(row, ["context_topic_key", "prompt_key", "question_key", "q_key"]) or None,
            "context_category": str(row.get("context_category") or "").strip() or None,
            "timestamp": _row_timestamp(row),
        })

    for row in discovery_rows or []:
        items.append({
            "reaction_type": "discovery",
            "source_id": str(row.get("id") or ""),
            "viewer_user_id": str(row.get("viewer_user_id") or ""),
            "target_user_id": str(row.get("target_user_id") or ""),
            "q_instance_id": str(row.get("q_instance_id") or ""),
            "q_key": str(row.get("q_key") or ""),
            "reaction_strength": None,
            "reaction_category": str(row.get("category") or "").strip() or None,
            "reaction_memo": _pick_first_text(row, ["memo", "text", "content", "body", "comment_text"]) or None,
            "context_source_type": str(row.get("context_source_type") or "").strip() or None,
            "context_question": _pick_first_text(row, ["context_question", "question_text", "question", "prompt", "title"]) or None,
            "context_answer": _pick_first_text(row, ["context_answer", "text_secondary", "context_text", "notes"]) or None,
            "context_topic_key": _pick_first_text(row, ["context_topic_key", "prompt_key", "question_key", "q_key"]) or None,
            "context_category": str(row.get("context_category") or "").strip() or None,
            "timestamp": _row_timestamp(row),
        })

    items.sort(key=lambda r: (str(r.get("timestamp") or ""), str(r.get("source_id") or "")))
    timestamps = [str(it.get("timestamp") or "") for it in items if str(it.get("timestamp") or "").strip()]

    return {
        "version": "reflection_reaction_view.v1",
        "items": items,
        "source_counts": {
            "echo": len(echo_rows or []),
            "discovery": len(discovery_rows or []),
        },
        "time_span_start": timestamps[0] if timestamps else None,
        "time_span_end": timestamps[-1] if timestamps else None,
    }


def build_self_structure_view(
    *,
    emotion_rows: List[Dict[str, Any]],
    echo_rows: List[Dict[str, Any]],
    discovery_rows: List[Dict[str, Any]],
    today_question_rows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []

    for row in emotion_rows or []:
        items.append(_emotion_row_to_self_structure_item(row))
    for row in echo_rows or []:
        items.append(_echo_row_to_self_structure_item(row))
    for row in discovery_rows or []:
        items.append(_discovery_row_to_self_structure_item(row))
    for row in today_question_rows or []:
        items.append(_today_question_row_to_self_structure_item(row))

    items.sort(key=lambda r: (str(r.get("timestamp") or ""), str(r.get("source_id") or "")))
    timestamps = [str(it.get("timestamp") or "") for it in items if str(it.get("timestamp") or "").strip()]
    source_counts = {
        "emotion_input": len(emotion_rows or []),
        "echo": len(echo_rows or []),
        "discovery": len(discovery_rows or []),
        "today_question": len(today_question_rows or []),
    }

    return {
        "version": "self_structure_view.v1",
        "items": items,
        "source_counts": source_counts,
        "time_span_start": timestamps[0] if timestamps else None,
        "time_span_end": timestamps[-1] if timestamps else None,
    }


def _build_global_views(
    *,
    recent_emotions: List[Dict[str, Any]],
    self_structure_view: Dict[str, Any],
    premium_reflection_view: Optional[Dict[str, Any]] = None,
    reflection_reaction_view: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return {
        "emotions_recent": recent_emotions or [],
        "self_structure_view": self_structure_view or {
            "version": "self_structure_view.v1",
            "items": [],
            "source_counts": {},
            "time_span_start": None,
            "time_span_end": None,
        },
        "premium_reflection_view": premium_reflection_view or {
            "version": "premium_reflection_view.v1",
            "items": [],
            "source_counts": {},
            "category_counts": {},
            "time_span_start": None,
            "time_span_end": None,
        },
        "reflection_reaction_view": reflection_reaction_view or {
            "version": "reflection_reaction_view.v1",
            "items": [],
            "source_counts": {},
            "time_span_start": None,
            "time_span_end": None,
        },
    }


def _build_global_summary(
    *,
    material_meta: List[Dict[str, Any]],
    emotion_total_rows: int,
    emotion_public_rows: int,
    emotion_secret_rows: int,
    self_structure_view: Dict[str, Any],
    premium_reflection_view: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    source_counts: Dict[str, int] = {}
    secret_total = 0
    for r in material_meta or []:
        mk = str(r.get("material_kind") or "")
        source_counts[mk] = source_counts.get(mk, 0) + 1
        if _row_is_secret(r):
            secret_total += 1

    total_materials = len(material_meta or [])
    public_materials = total_materials - secret_total

    return {
        "materials_total": int(total_materials),
        "materials_public": int(public_materials),
        "materials_secret": int(secret_total),
        "source_counts": source_counts,
        "emotions_total": int(emotion_total_rows),
        "emotions_public": int(emotion_public_rows),
        "emotions_secret": int(emotion_secret_rows),
        "recent_limit": int(SNAPSHOT_RECENT_EMOTIONS_LIMIT),
        "self_structure_items": int(len((self_structure_view or {}).get("items") or [])),
        "premium_reflection_items": int(len(((premium_reflection_view or {}).get("items") or []))),
    }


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


def _normalize_details(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Normalize emotion details into [{type, strength}, ...]. (Match MyWeb logic)"""
    details = row.get("emotion_details")
    if isinstance(details, list) and details:
        out = []
        for it in details:
            if isinstance(it, dict):
                t = str(it.get("type") or "").strip()
                s = str(it.get("strength") or "medium").strip().lower()
                if not t:
                    continue
                if t == "自己理解":
                    continue
                if s not in STRENGTH_SCORE:
                    s = "medium"
                out.append({"type": t, "strength": s})
        return out

    emos = row.get("emotions")
    if isinstance(emos, list):
        out = []
        for t in emos:
            tt = str(t or "").strip()
            if not tt:
                continue
            if tt == "自己理解":
                continue
            out.append({"type": tt, "strength": "medium"})
        return out

    return []


def _map_key(jp: str) -> Optional[str]:
    return JP_TO_KEY.get(str(jp).strip())


def _parse_created_at_utc(row: Dict[str, Any]) -> Optional[datetime]:
    """Parse row.created_at into timezone-aware UTC datetime."""
    try:
        t = row.get("created_at")
        if not t:
            return None
        s = str(t)
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _build_days_fixed7(rows: List[Dict[str, Any]], period_start_utc: datetime) -> List[Dict[str, Any]]:
    buckets: List[Dict[str, Any]] = []
    for i in range(7):
        utc_start = period_start_utc + i * DAY
        j = utc_start.astimezone(JST)
        date_key = f"{j.year:04d}-{j.month:02d}-{j.day:02d}"
        buckets.append(
            {
                "dateKey": date_key,
                "label": f"{j.month}/{j.day}",
                "utcStartMs": int(utc_start.timestamp() * 1000),
                "joy": 0,
                "sadness": 0,
                "anxiety": 0,
                "anger": 0,
                "calm": 0,
                "dominantKey": None,
            }
        )

    for row in rows:
        dt = _parse_created_at_utc(row)
        if dt is None:
            continue

        idx = int(((dt - period_start_utc).total_seconds()) // 86400)
        if idx < 0 or idx >= 7:
            continue
        bucket = buckets[idx]
        for it in _normalize_details(row):
            k = _map_key(it.get("type", ""))
            if not k:
                continue
            w = STRENGTH_SCORE.get(str(it.get("strength", "medium")).lower(), 0)
            bucket[k] += w

    # dominant key per day
    for b in buckets:
        dom = None
        maxv = 0
        for k in EMOTION_KEYS:
            v = int(b.get(k, 0))
            if v > maxv:
                maxv = v
                dom = k if v > 0 else None
        b["dominantKey"] = dom

    return buckets


def _build_day_single(rows: List[Dict[str, Any]], period_start_utc: datetime) -> Dict[str, Any]:
    j = period_start_utc.astimezone(JST)
    bucket: Dict[str, Any] = {
        "dateKey": f"{j.year:04d}-{j.month:02d}-{j.day:02d}",
        "label": f"{j.month}/{j.day}",
        "utcStartMs": int(period_start_utc.timestamp() * 1000),
        "joy": 0,
        "sadness": 0,
        "anxiety": 0,
        "anger": 0,
        "calm": 0,
        "dominantKey": None,
    }

    for row in rows:
        for it in _normalize_details(row):
            k = _map_key(it.get("type", ""))
            if not k:
                continue
            w = STRENGTH_SCORE.get(str(it.get("strength", "medium")).lower(), 0)
            bucket[k] += w

    dom = None
    maxv = 0
    for k in EMOTION_KEYS:
        v = int(bucket.get(k, 0))
        if v > maxv:
            maxv = v
            dom = k if v > 0 else None
    bucket["dominantKey"] = dom
    return bucket


def _build_weeks_fixed4(rows: List[Dict[str, Any]], period_start_utc: datetime) -> List[Dict[str, Any]]:
    buckets: List[Dict[str, Any]] = [
        {"index": 0, "label": "第1週", "joy": 0, "sadness": 0, "anxiety": 0, "anger": 0, "calm": 0, "total": 0},
        {"index": 1, "label": "第2週", "joy": 0, "sadness": 0, "anxiety": 0, "anger": 0, "calm": 0, "total": 0},
        {"index": 2, "label": "第3週", "joy": 0, "sadness": 0, "anxiety": 0, "anger": 0, "calm": 0, "total": 0},
        {"index": 3, "label": "第4週", "joy": 0, "sadness": 0, "anxiety": 0, "anger": 0, "calm": 0, "total": 0},
    ]

    for row in rows:
        dt = _parse_created_at_utc(row)
        if dt is None:
            continue

        idx_raw = int(((dt - period_start_utc).total_seconds()) // (7 * 86400))
        idx = max(0, min(3, idx_raw))
        bucket = buckets[idx]

        for it in _normalize_details(row):
            k = _map_key(it.get("type", ""))
            if not k:
                continue
            w = STRENGTH_SCORE.get(str(it.get("strength", "medium")).lower(), 0)
            bucket[k] += w
            bucket["total"] += w

    return buckets


def _compute_weekly_metrics(days: List[Dict[str, Any]]) -> Dict[str, Any]:
    totals = {k: 0 for k in EMOTION_KEYS}
    for d in days:
        for k in EMOTION_KEYS:
            totals[k] += int(d.get(k, 0))
    total_all = sum(totals.values())
    share_pct = {k: 0 for k in EMOTION_KEYS}
    if total_all > 0:
        for k in EMOTION_KEYS:
            share_pct[k] = int(round((totals[k] / total_all) * 100))
    top = sorted([[k, totals[k]] for k in EMOTION_KEYS], key=lambda x: x[1], reverse=True)
    return {
        "totals": totals,
        "totalAll": total_all,
        "sharePct": share_pct,
        "top": top,
        "hasData": total_all > 0,
    }


def _compute_monthly_metrics(weeks: List[Dict[str, Any]]) -> Dict[str, Any]:
    totals = {k: 0 for k in EMOTION_KEYS}
    for w in weeks:
        for k in EMOTION_KEYS:
            totals[k] += int(w.get(k, 0))
    total_all = sum(totals.values())
    share_pct = {k: 0 for k in EMOTION_KEYS}
    if total_all > 0:
        for k in EMOTION_KEYS:
            share_pct[k] = int(round((totals[k] / total_all) * 100))
    return {
        "weeks": weeks,
        "totals": totals,
        "totalAll": total_all,
        "sharePct": share_pct,
        "hasData": total_all > 0,
    }


def _compute_daily_metrics(day: Dict[str, Any]) -> Dict[str, Any]:
    totals = {k: int(day.get(k, 0)) for k in EMOTION_KEYS}
    total_all = sum(totals.values())
    share_pct = {k: 0 for k in EMOTION_KEYS}
    if total_all > 0:
        for k in EMOTION_KEYS:
            share_pct[k] = int(round((totals[k] / total_all) * 100))
    top = sorted([[k, totals[k]] for k in EMOTION_KEYS], key=lambda x: x[1], reverse=True)
    return {
        "totals": totals,
        "totalAll": total_all,
        "sharePct": share_pct,
        "top": top,
        "hasData": total_all > 0,
    }


def _compute_daily_movement(today_metrics: Dict[str, Any], prev_metrics: Dict[str, Any], *, dominant_today: Optional[str], dominant_yesterday: Optional[str]) -> Dict[str, Any]:
    total_today = int((today_metrics or {}).get("totalAll") or 0)
    total_yesterday = int((prev_metrics or {}).get("totalAll") or 0)
    diff_total = total_today - total_yesterday
    abs_diff = abs(diff_total)

    dominant_changed = bool(dominant_today and dominant_yesterday and dominant_today != dominant_yesterday)
    if dominant_changed:
        motion_key = "swing"
        motion_label = "揺れ"
    else:
        ratio = (abs_diff / max(total_yesterday, 1)) if abs_diff > 0 else 0.0
        if abs_diff <= 1 or ratio <= 0.2:
            motion_key = "stable"
            motion_label = "安定"
        elif diff_total > 0:
            motion_key = "up"
            motion_label = "上昇"
        elif diff_total < 0:
            motion_key = "down"
            motion_label = "減少"
        else:
            motion_key = "stable"
            motion_label = "安定"

    return {
        "ruleVersion": "daily_motion.v1",
        "key": motion_key,
        "label": motion_label,
        "totalToday": total_today,
        "totalYesterday": total_yesterday,
        "diffTotal": diff_total,
        "dominantToday": dominant_today,
        "dominantYesterday": dominant_yesterday,
        "thresholds": {
            "absStableMax": 1,
            "ratioStableMax": 0.2,
            "dominantChangeFirst": True,
        },
    }


def build_emotion_period_payload(
    *,
    scope: str,
    snapshot_type: str,
    source_hash: str,
    total_rows: int,
    public_rows: int,
    secret_rows: int,
    period_meta: Dict[str, Any],
    views: Dict[str, Any],
) -> Dict[str, Any]:
    """Build payload for emotion period snapshots (weekly/monthly)."""
    return {
        "version": "emotion_period.v1",
        "scope": scope,
        "snapshot_type": snapshot_type,
        "source_hash": source_hash,
        "generated_at": _now_iso_z(),
        "period": period_meta,
        "summary": {
            "emotions_total": int(total_rows),
            "emotions_public": int(public_rows),
            "emotions_secret": int(secret_rows),
        },
        "views": views or {},
    }


def _is_self_insight_only_emotion_row(row: Dict[str, Any]) -> bool:
    """Return True when the row only contains self-insight labels.

    Emotion structure / MyWeb materials should exclude rows whose effective
    emotion labels are only ``自己理解`` / ``SelfInsight``.
    """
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
            return all(t in {"自己理解", "SelfInsight"} for t in types)

    emos = row.get("emotions")
    if isinstance(emos, list):
        types = [str(t or "").strip() for t in emos if str(t or "").strip()]
        if types:
            return all(t in {"自己理解", "SelfInsight"} for t in types)

    return False


def _exclude_self_insight_only_rows(rows: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], set[str]]:
    exclude_ids = {str(r.get("id") or "") for r in (rows or []) if _is_self_insight_only_emotion_row(r)}
    if not exclude_ids:
        return list(rows or []), set()
    return [r for r in (rows or []) if str(r.get("id") or "") not in exclude_ids], exclude_ids


def _build_emotion_period_meta(
    *,
    kind: str,
    info: Dict[str, Any],
    period_start_iso: str,
    period_end_iso: str,
    prev_period_start_iso: str = "",
    prev_period_end_iso: str = "",
) -> Dict[str, Any]:
    if kind == "daily":
        return {
            "type": "daily",
            "timezone": info.get("timezone") or "Asia/Tokyo",
            "reportDate": info.get("report_date"),
            "periodStartIso": period_start_iso,
            "periodEndIso": period_end_iso,
            "previousPeriodStartIso": prev_period_start_iso,
            "previousPeriodEndIso": prev_period_end_iso,
        }
    if kind == "weekly":
        return {
            "type": "weekly",
            "timezone": info.get("timezone") or "Asia/Tokyo",
            "distJst": info.get("dist_jst"),
            "periodStartIso": period_start_iso,
            "periodEndIso": period_end_iso,
        }
    return {
        "type": "monthly_28d",
        "timezone": info.get("timezone") or "Asia/Tokyo",
        "reportMonth": info.get("report_month"),
        "distJst": info.get("dist_jst"),
        "periodStartIso": period_start_iso,
        "periodEndIso": period_end_iso,
    }


async def _generate_and_store_emotion_period_snapshots(
    *,
    user_id: str,
    scope: str,
    trigger: str,
) -> Dict[str, Any]:
    """Generate internal/public emotion period snapshots (daily/weekly/monthly) and store them."""
    uid = str(user_id or "").strip()
    if not uid:
        raise ValueError("user_id is required")

    sc = str(scope or "").strip()
    info = _parse_emotion_period_scope(sc)
    kind = str(info.get("kind") or "")
    period_start_iso = str(info.get("period_start_iso") or "").strip()
    period_end_iso = str(info.get("period_end_iso") or "").strip()
    period_start_utc = info.get("period_start_utc")
    if not isinstance(period_start_utc, datetime):
        raise ValueError(f"Invalid period_start_utc for scope: {sc}")

    prev_period_start_iso = str(info.get("prev_period_start_iso") or "").strip()
    prev_period_end_iso = str(info.get("prev_period_end_iso") or "").strip()
    prev_period_start_utc = info.get("prev_period_start_utc")

    # Fingerprint and aggregate exactly the same complete, request-local rows.
    internal_rows = await fetch_emotions_in_range(uid, start_iso=period_start_iso,
        end_iso=period_end_iso, include_secret=True, max_rows=None)
    meta = list(internal_rows)
    public_rows_data = [row for row in internal_rows if not _row_is_secret(row)]

    # 2) Exclude self-insight-only rows from emotion structure materials.
    exclude_ids = {str(r.get("id") or "") for r in internal_rows if emotion_row_is_self_insight_only(r)}
    if exclude_ids:
        meta = [r for r in meta if str(r.get("id") or "") not in exclude_ids]
        internal_rows = [r for r in internal_rows if str(r.get("id") or "") not in exclude_ids]
        public_rows_data = [r for r in public_rows_data if str(r.get("id") or "") not in exclude_ids]

    total_rows = len(meta)
    secret_rows = sum(1 for r in meta if bool(r.get("is_secret")))
    public_rows = total_rows - secret_rows

    if kind == "daily":
        base_period_meta = {
            "type": "daily",
            "timezone": info.get("timezone") or "Asia/Tokyo",
            "reportDate": info.get("report_date"),
            "periodStartIso": period_start_iso,
            "periodEndIso": period_end_iso,
            "previousPeriodStartIso": prev_period_start_iso,
            "previousPeriodEndIso": prev_period_end_iso,
        }
    elif kind == "weekly":
        base_period_meta = {
            "type": "weekly",
            "timezone": info.get("timezone") or "Asia/Tokyo",
            "distJst": info.get("dist_jst"),
            "periodStartIso": period_start_iso,
            "periodEndIso": period_end_iso,
        }
    else:
        base_period_meta = {
            "type": "monthly_28d",
            "timezone": info.get("timezone") or "Asia/Tokyo",
            "reportMonth": info.get("report_month"),
            "distJst": info.get("dist_jst"),
            "periodStartIso": period_start_iso,
            "periodEndIso": period_end_iso,
        }

    if public_rows <= 0:
        logger.info(
            "emotion_period snapshot skipped (no public inputs). user=%s scope=%s trigger=%s",
            uid,
            sc,
            trigger,
        )
        return {
            "status": "skipped_no_input",
            "user_id": uid,
            "scope": sc,
            "trigger": trigger,
            "skip_reason": "no_public_emotion_entries",
            "counts": {"total": total_rows, "public": public_rows, "secret": secret_rows},
            "period": base_period_meta,
        }

    # 3) Fetch previous period only when needed after the zero-input gate.
    prev_meta: List[Dict[str, Any]] = []
    prev_internal_rows: List[Dict[str, Any]] = []
    prev_public_rows_data: List[Dict[str, Any]] = []
    if kind == "daily" and prev_period_start_iso and prev_period_end_iso:
        prev_internal_rows = await fetch_emotions_in_range(uid, start_iso=prev_period_start_iso,
            end_iso=prev_period_end_iso, include_secret=True, max_rows=None)
        prev_meta = list(prev_internal_rows)
        prev_public_rows_data = [row for row in prev_internal_rows if not _row_is_secret(row)]

        prev_exclude_ids = {str(r.get("id") or "") for r in prev_internal_rows if emotion_row_is_self_insight_only(r)}
        if prev_exclude_ids:
            prev_meta = [r for r in prev_meta if str(r.get("id") or "") not in prev_exclude_ids]
            prev_internal_rows = [r for r in prev_internal_rows if str(r.get("id") or "") not in prev_exclude_ids]
            prev_public_rows_data = [r for r in prev_public_rows_data if str(r.get("id") or "") not in prev_exclude_ids]

    # 4) Compute hashes for this scope (after filtering)
    hash_meta = meta
    if kind == "daily" and prev_meta:
        hash_meta = sorted(
            [*prev_meta, *meta],
            key=lambda r: (str(r.get("created_at") or ""), str(r.get("id") or "")),
        )

    internal_hash = compute_source_hash_from_emotion_meta(user_id=uid, scope=sc, snapshot_type="internal", meta_rows=hash_meta)
    public_hash = compute_source_hash_from_emotion_meta(user_id=uid, scope=sc, snapshot_type="public", meta_rows=hash_meta)

    # 5) Build views (match MyWeb structure)
    if kind == "daily":
        if not isinstance(prev_period_start_utc, datetime):
            raise ValueError(f"Invalid prev_period_start_utc for scope: {sc}")

        internal_day = _build_day_single(internal_rows, period_start_utc)
        public_day = _build_day_single(public_rows_data, period_start_utc)
        prev_internal_day = _build_day_single(prev_internal_rows, prev_period_start_utc)
        prev_public_day = _build_day_single(prev_public_rows_data, prev_period_start_utc)

        internal_metrics = _compute_daily_metrics(internal_day)
        public_metrics = _compute_daily_metrics(public_day)
        prev_internal_metrics = _compute_daily_metrics(prev_internal_day)
        prev_public_metrics = _compute_daily_metrics(prev_public_day)

        internal_movement = _compute_daily_movement(
            internal_metrics,
            prev_internal_metrics,
            dominant_today=internal_day.get("dominantKey"),
            dominant_yesterday=prev_internal_day.get("dominantKey"),
        )
        public_movement = _compute_daily_movement(
            public_metrics,
            prev_public_metrics,
            dominant_today=public_day.get("dominantKey"),
            dominant_yesterday=prev_public_day.get("dominantKey"),
        )

        internal_views = {
            "day": internal_day,
            "metrics": internal_metrics,
            "movement": internal_movement,
        }
        public_views = {
            "day": public_day,
            "metrics": public_metrics,
            "movement": public_movement,
        }
        period_meta = dict(base_period_meta)
    elif kind == "weekly":
        internal_days = _build_days_fixed7(internal_rows, period_start_utc)
        public_days = _build_days_fixed7(public_rows_data, period_start_utc)
        internal_metrics = _compute_weekly_metrics(internal_days)
        public_metrics = _compute_weekly_metrics(public_days)
        internal_views = {"days": internal_days, "metrics": internal_metrics}
        public_views = {"days": public_days, "metrics": public_metrics}
        period_meta = dict(base_period_meta)
    else:
        internal_weeks = _build_weeks_fixed4(internal_rows, period_start_utc)
        public_weeks = _build_weeks_fixed4(public_rows_data, period_start_utc)
        internal_metrics = _compute_monthly_metrics(internal_weeks)
        public_metrics = _compute_monthly_metrics(public_weeks)
        internal_views = {"weeks": internal_weeks, "metrics": internal_metrics}
        public_views = {"weeks": public_weeks, "metrics": public_metrics}
        period_meta = dict(base_period_meta)

    internal_payload = build_emotion_period_payload(
        scope=sc,
        snapshot_type="internal",
        source_hash=internal_hash,
        total_rows=total_rows,
        public_rows=public_rows,
        secret_rows=secret_rows,
        period_meta=period_meta,
        views=internal_views,
    )
    public_payload = build_emotion_period_payload(
        scope=sc,
        snapshot_type="public",
        source_hash=public_hash,
        total_rows=total_rows,
        public_rows=public_rows,
        secret_rows=secret_rows,
        period_meta=period_meta,
        views=public_views,
    )

    # 6) Store snapshots
    inserted_internal = await _insert_snapshot_row(user_id=uid, scope=sc, snapshot_type="internal", source_hash=internal_hash, payload=internal_payload)
    inserted_public = await _insert_snapshot_row(user_id=uid, scope=sc, snapshot_type="public", source_hash=public_hash, payload=public_payload)

    # 6.5) Downstream: enqueue emotion structure analysis (standard) for latest public snapshot.
    #      Best-effort and safe to call multiple times because job_key coalesces.
    try:
        if callable(enqueue_job):
            latest_public = await _fetch_latest_snapshot_meta(uid, scope=sc, snapshot_type="public")
            latest_public_hash = str((latest_public or {}).get("source_hash") or "").strip()
            latest_public_snapshot_id = str((latest_public or {}).get("id") or "").strip()
            if latest_public_hash:
                await enqueue_job(
                    job_key=f"analysis_emotion_structure_standard:{uid}:{sc}:{latest_public_hash}",
                    job_type="analyze_emotion_structure_standard_v1",
                    user_id=uid,
                    payload={
                        "trigger": "material_snapshot_emotion_period",
                        "scope": sc,
                        "source_hash": latest_public_hash,
                        "snapshot_id": latest_public_snapshot_id,
                        "requested_at": _now_iso_z(),
                    },
                    priority=18,
                )
    except Exception as exc:
        logger.error("Failed to enqueue analyze_emotion_structure_standard_v1: %s", exc)

    logger.info(
        "emotion_period snapshots generated. user=%s scope=%s internal=%s public=%s trigger=%s",
        uid,
        sc,
        internal_hash[:10],
        public_hash[:10],
        trigger,
    )

    return {
        "status": "ok",
        "user_id": uid,
        "scope": sc,
        "trigger": trigger,
        "internal": {"source_hash": internal_hash, "inserted": bool(inserted_internal)},
        "public": {"source_hash": public_hash, "inserted": bool(inserted_public)},
        "counts": {"total": total_rows, "public": public_rows, "secret": secret_rows},
        "period": period_meta,
    }


async def _fetch_latest_snapshot_hash(user_id: str, *, scope: str, snapshot_type: str) -> Optional[str]:
    """Fetch latest snapshot source_hash (if table exists)."""
    uid = str(user_id or "").strip()
    if not uid:
        return None
    sc = str(scope or "").strip() or SNAPSHOT_SCOPE_DEFAULT
    st = str(snapshot_type or "").strip() or "internal"

    rows = await _sb_get_json(
        f"/rest/v1/{MATERIAL_SNAPSHOTS_TABLE}",
        params=[
            ("select", "source_hash,created_at"),
            ("user_id", f"eq.{uid}"),
            ("scope", f"eq.{sc}"),
            ("snapshot_type", f"eq.{st}"),
            ("order", "created_at.desc"),
            ("limit", "1"),
        ],
    )
    if rows:
        return str(rows[0].get("source_hash") or "") or None
    return None


async def _insert_snapshot_row(
    *,
    user_id: str,
    scope: str,
    snapshot_type: str,
    source_hash: str,
    payload: Dict[str, Any],
) -> bool:
    """Insert a snapshot row. Returns True if inserted, False if skipped."""
    uid = str(user_id or "").strip()
    if not uid:
        return False
    sc = str(scope or "").strip() or SNAPSHOT_SCOPE_DEFAULT
    st = str(snapshot_type or "").strip() or "internal"
    sh = str(source_hash or "").strip()
    if not sh:
        return False

    # If the latest hash is identical, skip insert (idempotent)
    try:
        latest = await _fetch_latest_snapshot_hash(uid, scope=sc, snapshot_type=st)
        if latest and latest == sh:
            return False
    except Exception:
        # If we can't read latest, continue to insert (best-effort)
        pass

    row = {
        "user_id": uid,
        "scope": sc,
        "snapshot_type": st,
        "source_hash": sh,
        "payload": payload or {},
        "created_at": _now_iso_z(),
    }

    resp = await _sb_post_json(f"/rest/v1/{MATERIAL_SNAPSHOTS_TABLE}", json_body=row, prefer="return=minimal")
    if resp.status_code in (200, 201, 204):
        return True
    # Common when table missing: 404
    raise RuntimeError(f"Supabase insert snapshot failed: {resp.status_code} {(resp.text or '')[:800]}")


async def generate_and_store_material_snapshots(
    *,
    user_id: str,
    scope: str = SNAPSHOT_SCOPE_DEFAULT,
    trigger: str = "worker",
) -> Dict[str, Any]:
    """Generate internal/public snapshots for a user and store them.

    Global snapshots now include:
    - views.emotions_recent
    - views.self_structure_view
    - views.premium_reflection_view
    """
    uid = str(user_id or "").strip()
    if not uid:
        raise ValueError("user_id is required")
    if not _has_supabase_config():
        raise RuntimeError("Supabase config missing")

    sc = str(scope or "").strip() or SNAPSHOT_SCOPE_DEFAULT

    if _is_emotion_period_scope(sc):
        return await _generate_and_store_emotion_period_snapshots(user_id=uid, scope=sc, trigger=trigger)

    # Legacy emotion stats / recent view
    emotion_meta = await fetch_emotion_meta_for_hash(uid)
    emotion_total_rows = len(emotion_meta)
    emotion_secret_rows = sum(1 for r in emotion_meta if _row_is_secret(r))
    emotion_public_rows = emotion_total_rows - emotion_secret_rows

    internal_recent = await fetch_recent_emotions(uid, include_secret=True)
    public_recent = await fetch_recent_emotions(uid, include_secret=False)

    # Global cumulative materials for self structure analysis
    internal_emotion_rows = await fetch_emotions_for_self_structure(uid, include_secret=True)
    public_emotion_rows = await fetch_emotions_for_self_structure(uid, include_secret=False)


    # Premium reflections now use Home/Input-originated emotion materials only.
    premium_reflection_emotion_rows = await fetch_emotions_for_premium_reflection(uid, include_secret=False)

    internal_echo_rows = await fetch_echo_rows_for_self_structure(uid, include_secret=True)
    public_echo_rows = await fetch_echo_rows_for_self_structure(uid, include_secret=False)

    internal_discovery_rows = await fetch_discovery_rows_for_self_structure(uid, include_secret=True)
    public_discovery_rows = await fetch_discovery_rows_for_self_structure(uid, include_secret=False)

    internal_self_structure_view = build_self_structure_view(
        emotion_rows=internal_emotion_rows,
        echo_rows=internal_echo_rows,
        discovery_rows=internal_discovery_rows,
    )
    public_self_structure_view = build_self_structure_view(
        emotion_rows=public_emotion_rows,
        echo_rows=public_echo_rows,
        discovery_rows=public_discovery_rows,
    )

    premium_reflection_view = build_premium_reflection_view(
        emotion_rows=premium_reflection_emotion_rows,
    )

    internal_reflection_reaction_view = build_reflection_reaction_view(
        echo_rows=internal_echo_rows,
        discovery_rows=internal_discovery_rows,
    )
    public_reflection_reaction_view = build_reflection_reaction_view(
        echo_rows=public_echo_rows,
        discovery_rows=public_discovery_rows,
    )

    internal_material_meta: List[Dict[str, Any]] = []
    internal_material_meta.extend(_material_meta_rows_from_rows("emotion_input", internal_emotion_rows))
    internal_material_meta.extend(_material_meta_rows_from_rows("echo", internal_echo_rows))
    internal_material_meta.extend(_material_meta_rows_from_rows("discovery", internal_discovery_rows))
    internal_material_meta = _dedupe_material_meta_rows(internal_material_meta)

    public_material_meta: List[Dict[str, Any]] = []
    public_material_meta.extend(_material_meta_rows_from_rows("emotion_input", public_emotion_rows))
    public_material_meta.extend(_material_meta_rows_from_rows("echo", public_echo_rows))
    public_material_meta.extend(_material_meta_rows_from_rows("discovery", public_discovery_rows))
    public_material_meta = _dedupe_material_meta_rows(public_material_meta)

    internal_hash = compute_source_hash_from_material_meta(
        user_id=uid,
        scope=sc,
        snapshot_type="internal",
        meta_rows=internal_material_meta,
    )
    public_hash = compute_source_hash_from_material_meta(
        user_id=uid,
        scope=sc,
        snapshot_type="public",
        meta_rows=public_material_meta,
    )

    internal_views = _build_global_views(
        recent_emotions=internal_recent,
        self_structure_view=internal_self_structure_view,
        premium_reflection_view=premium_reflection_view,
        reflection_reaction_view=internal_reflection_reaction_view,
    )
    public_views = _build_global_views(
        recent_emotions=public_recent,
        self_structure_view=public_self_structure_view,
        premium_reflection_view=premium_reflection_view,
        reflection_reaction_view=public_reflection_reaction_view,
    )

    internal_summary = _build_global_summary(
        material_meta=internal_material_meta,
        emotion_total_rows=emotion_total_rows,
        emotion_public_rows=emotion_public_rows,
        emotion_secret_rows=emotion_secret_rows,
        self_structure_view=internal_self_structure_view,
        premium_reflection_view=premium_reflection_view,
    )
    public_summary = _build_global_summary(
        material_meta=public_material_meta,
        emotion_total_rows=emotion_total_rows,
        emotion_public_rows=emotion_public_rows,
        emotion_secret_rows=emotion_secret_rows,
        self_structure_view=public_self_structure_view,
        premium_reflection_view=premium_reflection_view,
    )

    internal_payload = build_snapshot_payload(
        scope=sc,
        snapshot_type="internal",
        source_hash=internal_hash,
        summary=internal_summary,
        views=internal_views,
    )
    public_payload = build_snapshot_payload(
        scope=sc,
        snapshot_type="public",
        source_hash=public_hash,
        summary=public_summary,
        views=public_views,
    )

    inserted_internal = await _insert_snapshot_row(user_id=uid, scope=sc, snapshot_type="internal", source_hash=internal_hash, payload=internal_payload)
    inserted_public = await _insert_snapshot_row(user_id=uid, scope=sc, snapshot_type="public", source_hash=public_hash, payload=public_payload)

    # Keep existing emotion_period downstream only; self structure analysis is enqueued by worker.
    try:
        if sc == SNAPSHOT_SCOPE_DEFAULT and callable(enqueue_job):
            requested_at = _now_iso_z()
            weekly_scope = _latest_weekly_scope_for_now()
            monthly_scope = _latest_monthly_scope_for_now()

            await enqueue_job(
                job_key=f"snapshot_generate_v1:{uid}:{weekly_scope}",
                job_type="snapshot_generate_v1",
                user_id=uid,
                payload={
                    "scope": weekly_scope,
                    "trigger": "material_snapshot_global",
                    "requested_at": requested_at,
                },
                priority=12,
            )
            await enqueue_job(
                job_key=f"snapshot_generate_v1:{uid}:{monthly_scope}",
                job_type="snapshot_generate_v1",
                user_id=uid,
                payload={
                    "scope": monthly_scope,
                    "trigger": "material_snapshot_global",
                    "requested_at": requested_at,
                },
                priority=12,
            )
    except Exception as exc:
        logger.error("Failed to enqueue downstream emotion_period snapshots: %s", exc)

    logger.info(
        "material_snapshots generated. user=%s scope=%s internal=%s public=%s trigger=%s self_items=%s premium_items=%s",
        uid,
        sc,
        internal_hash[:10],
        public_hash[:10],
        trigger,
        len((internal_self_structure_view or {}).get("items") or []),
        len((premium_reflection_view or {}).get("items") or []),
    )

    material_secret_rows = sum(1 for r in internal_material_meta if _row_is_secret(r))
    material_total_rows = len(internal_material_meta)

    return {
        "status": "ok",
        "user_id": uid,
        "scope": sc,
        "trigger": trigger,
        "internal": {"source_hash": internal_hash, "inserted": bool(inserted_internal)},
        "public": {"source_hash": public_hash, "inserted": bool(inserted_public)},
        "counts": {
            "total": material_total_rows,
            "public": len(public_material_meta),
            "secret": material_secret_rows,
            "source_counts": (internal_self_structure_view or {}).get("source_counts") or {},
            "self_structure_items": len((internal_self_structure_view or {}).get("items") or []),
            "premium_reflection_items": len((premium_reflection_view or {}).get("items") or []),
        },
    }
def _merge_text_parts(parts: List[str]) -> str:
    cleaned = [str(x).strip() for x in parts if str(x or "").strip()]
    return "\n".join(cleaned) if cleaned else ""
