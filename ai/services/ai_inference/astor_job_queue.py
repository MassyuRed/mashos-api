# -*- coding: utf-8 -*-
"""astor_job_queue.py

Phase 6: DB-backed job queue for ASTOR heavy processing
------------------------------------------------------

Why
- API プロセス内で重い処理（例: MyProfile latest レポート生成）を実行すると、
  リクエスト数が増えた時に CPU/メモリが詰まりやすく、全体が不安定になりやすい。
- いったん最小実装として「Supabase(Postgres) のテーブルをキューにする」方式で分離する。

Design (minimal, no RPC)
- Table: public.astor_jobs (service_role で読み書き)
- API: enqueue は job_key をユニークにして「同種ジョブを自然に潰す (coalesce)」
- Worker: 2-step claim
    1) select queued job
    2) patch status=running (status=queued 条件付き) で claim
    3) process
    4) patch done / queued / failed

Worker operation additions
- debounce_seconds: callers can request a delayed run without manually building run_after.
- queue stats: ops scripts / worker logs can see backlog, delayed jobs, running jobs, and stale jobs.
- stale running requeue: if a worker process dies while a job is running, another worker can put
  old running jobs back into queued without touching active jobs.

Important: running 中に enqueue が来た場合
- enqueue は status を勝手に queued に戻さない（= 二重実行を避ける）
- 代わりに payload と updated_at だけ更新する
- Worker は「claim 時点の updated_at と一致する場合のみ done にする」
  一致しない (= 実行中に更新が入った) 場合は queued に戻して再実行できる
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

import httpx

from astor_job_types import PUSH_JOB_TYPES, WEB_PUSH_JOB_TYPE, RETIRED_BACKGROUND_JOBS
from analysis_job_progress import MapJobClaimChanged, MapJobClaimUnavailable
from supabase_client import ensure_supabase_config, sb_get, sb_post, sb_patch, sb_post_rpc

logger = logging.getLogger("astor_job_queue")

JOBS_TABLE = (os.getenv("ASTOR_JOBS_TABLE", "astor_jobs") or "astor_jobs").strip() or "astor_jobs"
QUEUE_STATS_LIMIT = int(os.getenv("ASTOR_QUEUE_STATS_LIMIT", "5000") or "5000")

MAP_JOB_TYPES = frozenset({'myprofile_latest_refresh_v1', 'analyze_self_structure_standard_v1',
                           'analyze_self_structure_deep_v1'})
MAP_MATERIAL_CHANGE_TRIGGERS = frozenset({"emlis_answer", "emotion_history_delete", "emotion_submit"})
MAP_MODEL_RATE_LIMITED = "analysis_model_rate_limited"
MAP_MODEL_PROVIDER_BUSY = "analysis_model_provider_busy"
_MAP_PROVIDER_WAIT_ERRORS = frozenset({MAP_MODEL_RATE_LIMITED, MAP_MODEL_PROVIDER_BUSY})
_MAP_SHORTFALL = 'analysis_shortfall_v1'


def valid_map_shortfall_guard(value):
    return type(value) is str and re.fullmatch(r'analysis-db-cumulative-v1:[0-9a-f]{64}', value) is not None


def _clear_map_shortfall(job, patch):
    # Only for writes conditional on this exact revision. A dirty job already
    # carries the replacement payload, which the old claim must never rewrite.
    if job.job_type == 'myprofile_latest_refresh_v1' and _MAP_SHORTFALL in job.payload:
        patch['payload'] = {k: v for k, v in job.payload.items() if k != _MAP_SHORTFALL}


class AstorQueueTemporarilyUnavailable(RuntimeError):
    """PostgREST could not load its schema cache or acquire a pooled connection."""


def _raise_on_postgrest_unavailable(response: httpx.Response) -> None:
    if response.status_code not in (503, 504):
        return
    try:
        error = response.json()
    except ValueError:
        return
    if isinstance(error, dict) and error.get('code') in ('PGRST002', 'PGRST003'):
        raise AstorQueueTemporarilyUnavailable(error['code'])


def _now_iso_z() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def _parse_iso_z(value: Any) -> Optional[datetime]:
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


def _age_seconds(value: Any, *, now_dt: Optional[datetime] = None) -> Optional[float]:
    dt = _parse_iso_z(value)
    if dt is None:
        return None
    now = now_dt or datetime.now(timezone.utc)
    try:
        return max(0.0, (now - dt).total_seconds())
    except Exception:
        return None


def _in_list(values: List[str]) -> str:
    """PostgREST in.(...) filter with quotes."""
    xs: List[str] = []
    for v in values:
        s = str(v or "").replace('"', '\\"')
        xs.append(f'"{s}"')
    return f"in.({','.join(xs)})"


@dataclass
class AstorJob:
    job_key: str
    job_type: str
    user_id: str
    payload: Dict[str, Any]
    status: str
    priority: int
    run_after: Optional[str]
    attempts: int
    max_attempts: int
    worker_id: Optional[str]
    updated_at: Optional[str]
    started_at: Optional[str]
    last_error: Optional[str] = None
    health_consent_version: Optional[str] = None
    health_consent_revision: Optional[int] = None


def _row_to_job(row: Dict[str, Any]) -> AstorJob:
    return AstorJob(
        job_key=str(row.get("job_key") or ""),
        job_type=str(row.get("job_type") or ""),
        user_id=str(row.get("user_id") or ""),
        payload=row.get("payload") if isinstance(row.get("payload"), dict) else {},
        status=str(row.get("status") or ""),
        priority=int(row.get("priority") or 0),
        run_after=row.get("run_after"),
        attempts=int(row.get("attempts") or 0),
        max_attempts=int(row.get("max_attempts") or 0),
        worker_id=row.get("worker_id"),
        updated_at=row.get("updated_at"),
        started_at=row.get("started_at"),
        last_error=row.get("last_error"),
        health_consent_version=row.get("health_consent_version"),
        health_consent_revision=row.get("health_consent_revision"),
    )


def _run_after_from_debounce(
    *,
    run_after_iso: Optional[str],
    debounce_seconds: Optional[int],
    now_dt: Optional[datetime] = None,
) -> str:
    if run_after_iso:
        return str(run_after_iso)
    if debounce_seconds is None:
        return _now_iso_z()
    try:
        delay = max(0, int(debounce_seconds or 0))
    except Exception:
        delay = 0
    base = now_dt or datetime.now(timezone.utc)
    return (base + timedelta(seconds=delay)).isoformat().replace("+00:00", "Z")


def _map_material_queue_rows(response):
    if response.status_code not in (200, 201):
        raise RuntimeError("map_material_queue_unavailable")
    try:
        rows = response.json()
    except (TypeError, ValueError):
        raise RuntimeError("map_material_queue_invalid") from None
    if type(rows) is not list or len(rows) > 1 or (rows and type(rows[0]) is not dict):
        raise RuntimeError("map_material_queue_invalid")
    return rows


async def _enqueue_map_refresh(row, now_dt):
    """Update the owner's refresh reservation without overrunning a provider wait."""
    path = f"/rest/v1/{JOBS_TABLE}"
    key = {field: f"eq.{row[field]}" for field in ("job_key", "user_id", "job_type")}
    receipt_key = {field: f"eq.{row[field]}" for field in ("health_consent_version", "health_consent_revision") if field in row}
    manual = row["payload"].get("force") is True
    for _ in range(3):
        found = _map_material_queue_rows(await sb_get(
            path, params={**key, "select": "status,updated_at,payload,last_error,health_consent_version,health_consent_revision", "limit": "1"}, timeout=6.0))
        if not found:
            written = await sb_post(path, json=row, params={"on_conflict": "job_key"},
                prefer="resolution=ignore-duplicates,return=representation", timeout=6.0)
        else:
            pending = found[0]
            status = pending.get("status")
            if (receipt_key and status in ("queued", "running")
                    and (pending.get("health_consent_version"), pending.get("health_consent_revision"))
                    != (row["health_consent_version"], row["health_consent_revision"])):
                raise RuntimeError("consent_generation_conflict")
            # Another view or a real input may have reserved the job since
            # the status read. A view adds no material and must never reset
            # a pending deadline or invalidate a generation already running.
            if row["payload"]["trigger"] == "map_view" and status in ("queued", "running"):
                return
            if status == "queued":
                if pending.get("last_error") in _MAP_PROVIDER_WAIT_ERRORS:
                    return  # Keep the existing deadline and same-source checkpoints.
                payload = pending.get("payload")
                forced = isinstance(payload, dict) and payload.get("force") is True
                if not manual and (row["payload"]["trigger"] != "emotion_submit" or forced):
                    # The worker will load the new material at the reserved time.
                    return
            previous_updated_at = pending.get("updated_at")
            previous = _parse_iso_z(previous_updated_at)
            if status not in {"queued", "running", "done", "failed"} or previous is None:
                raise RuntimeError("map_material_queue_invalid")
            updated_at = max(now_dt, previous + timedelta(microseconds=1)).isoformat().replace("+00:00", "Z")
            if status == "running":
                values = {"updated_at": updated_at, "last_error": "map_updated_while_running"}
                if manual:
                    values.update({field: row[field] for field in ("payload", "priority", "max_attempts")})
            elif status == "queued":
                # Ordinary input keeps the trailing debounce and current retry budget.
                values = {**row, "updated_at": updated_at, "last_error": None}
            else:
                values = {**row, "updated_at": updated_at, "status": "queued", "attempts": 0,
                    "last_error": None, "worker_id": None, "started_at": None, "finished_at": None}
            written = await sb_patch(path, json=values,
                params={**key, **(receipt_key if status in ("queued", "running") else {}), "status": f"eq.{status}", "updated_at": f"eq.{previous_updated_at}"},
                prefer="return=representation", timeout=6.0)
        if _map_material_queue_rows(written):
            return
    raise RuntimeError("map_material_queue_unavailable")


async def enqueue_job(
    *,
    job_key: str,
    job_type: str,
    user_id: str,
    payload: Dict[str, Any],
    priority: int = 0,
    run_after_iso: Optional[str] = None,
    debounce_seconds: Optional[int] = None,
    max_attempts: int = 8,
) -> None:
    """Enqueue a job (coalescing by job_key).

    Behavior:
    - If job exists and status == running:
        - update payload / meta (updated_at) only (do NOT flip to queued)
    - Else if job exists and status == queued:
        - set status=queued and run_after=(explicit run_after or debounce delay or now)
        - retain the current generation's retry budget
    - Else if job exists and status == done/failed:
        - start a queued generation with attempts=0
    - Else:
        - insert new row (defaults to queued)
    """
    ensure_supabase_config()

    jk = str(job_key or "").strip()
    jt = str(job_type or "").strip()
    uid = str(user_id or "").strip()
    if not jk or not jt or not uid:
        raise ValueError("job_key/job_type/user_id are required")
    if jt in RETIRED_BACKGROUND_JOBS:
        return
    if jt in {"refresh_ranking_board_v1", "inspect_ranking_board_v1"}:
        return  # Retired: never create or reactivate ranking work.

    personal_types = MAP_JOB_TYPES | {
        "deep_insight_records_assessment_v1",
        "refresh_account_status_v1", "inspect_account_status_v1",
        "refresh_friend_feed_v1", "inspect_friend_feed_v1",
    }
    receipt = None
    if jt in personal_types:
        from health_consent_guard import require_bound_consent
        receipt = await require_bound_consent(uid)
    receipt_key = ({"health_consent_version": f"eq.{receipt['version']}",
                    "health_consent_revision": f"eq.{receipt['revision']}"} if receipt else {})
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat(timespec="microseconds").replace("+00:00", "Z")
    run_after = _run_after_from_debounce(
        run_after_iso=run_after_iso,
        debounce_seconds=debounce_seconds,
        now_dt=now_dt,
    )
    row = {
        "job_key": jk,
        "job_type": jt,
        "user_id": uid,
        "payload": payload or {},
        "priority": int(priority or 0),
        "run_after": run_after,
        "max_attempts": int(max_attempts or 8),
        "updated_at": now_iso,
    }
    if receipt:
        row.update(health_consent_version=receipt['version'], health_consent_revision=receipt['revision'])
    if jt == "myprofile_latest_refresh_v1":
        trigger = row["payload"].get("trigger")
        force = row["payload"].get("force")
        if (trigger == "manual" and force is True) or ((trigger == "map_view" or trigger in MAP_MATERIAL_CHANGE_TRIGGERS) and not force):
            await _enqueue_map_refresh(row, now_dt)
            return

    # 1) If running: update payload only
    patch_running = {
        "job_type": jt,
        "user_id": uid,
        "payload": payload or {},
        "priority": int(priority or 0),
        "max_attempts": int(max_attempts or 8),
        "updated_at": now_iso,
        # keep status=running, keep run_after as-is
    }
    if jt in MAP_JOB_TYPES:
        patch_running["last_error"] = "map_updated_while_running"
    resp = await sb_patch(
        f"/rest/v1/{JOBS_TABLE}",
        json=patch_running,
        params={"job_key": f"eq.{jk}", "job_type": f"eq.{jt}", "user_id": f"eq.{uid}", "status": "eq.running", **receipt_key},
        prefer="return=representation",
        timeout=6.0,
    )
    if resp.status_code not in (200, 204):
        raise RuntimeError(f"enqueue_job(patch running) failed: {resp.status_code} {(resp.text or '')[:800]}")
    try:
        data = resp.json() if resp.status_code == 200 else []
    except Exception:
        data = []
    if isinstance(data, list) and len(data) > 0:
        return

    # 2) Coalesce a queued generation without replenishing its retry budget.
    patch_queue = {
        "job_type": jt,
        "user_id": uid,
        "payload": payload or {},
        "status": "queued",
        "priority": int(priority or 0),
        "run_after": run_after,
        "max_attempts": int(max_attempts or 8),
        "last_error": None,
        "updated_at": now_iso,
    }
    if receipt:
        patch_queue.update(health_consent_version=receipt['version'], health_consent_revision=receipt['revision'])
    resp2 = await sb_patch(
        f"/rest/v1/{JOBS_TABLE}",
        json=patch_queue,
        params={"job_key": f"eq.{jk}", "job_type": f"eq.{jt}", "user_id": f"eq.{uid}", "status": "eq.queued", **receipt_key},
        prefer="return=representation",
        timeout=6.0,
    )
    if resp2.status_code not in (200, 204):
        raise RuntimeError(f"enqueue_job(patch queued) failed: {resp2.status_code} {(resp2.text or '')[:800]}")
    try:
        data2 = resp2.json() if resp2.status_code == 200 else []
    except Exception:
        data2 = []
    if isinstance(data2, list) and len(data2) > 0:
        return

    # 3) A terminal generation gets a fresh budget. The status predicate keeps
    # a concurrent claim or retry from being reset by this enqueue.
    resp_terminal = await sb_patch(
        f"/rest/v1/{JOBS_TABLE}",
        json={**patch_queue, "attempts": 0, **({"health_consent_version": receipt['version'], "health_consent_revision": receipt['revision']} if receipt else {})},
        params={"job_key": f"eq.{jk}", "job_type": f"eq.{jt}", "user_id": f"eq.{uid}", "status": _in_list(["done", "failed"])},
        prefer="return=representation",
        timeout=6.0,
    )
    if resp_terminal.status_code not in (200, 204):
        raise RuntimeError(f"enqueue_job(patch terminal) failed: {resp_terminal.status_code} {(resp_terminal.text or '')[:800]}")
    try:
        terminal_data = resp_terminal.json() if resp_terminal.status_code == 200 else []
    except Exception:
        terminal_data = []
    if isinstance(terminal_data, list) and len(terminal_data) > 0:
        return

    # 4) Insert (upsert-safe). Do NOT include status/attempts to avoid resetting
    # a running or queued generation when another enqueue wins the race.
    resp3 = await sb_post(
        f"/rest/v1/{JOBS_TABLE}",
        json=row,
        params={"on_conflict": "job_key"},
        prefer="resolution=ignore-duplicates,return=representation" if receipt else "resolution=merge-duplicates,return=minimal",
        timeout=6.0,
    )
    if resp3.status_code not in (200, 201, 204):
        raise RuntimeError(f"enqueue_job(insert) failed: {resp3.status_code} {(resp3.text or '')[:800]}")
    if receipt and not _map_material_queue_rows(resp3):
        raise RuntimeError("consent_generation_conflict")


async def fetch_next_queued_job(
    *,
    job_types: Optional[List[str]] = None,
) -> Optional[AstorJob]:
    """Fetch one queued job (does NOT claim)."""
    ensure_supabase_config()
    now_iso = _now_iso_z()

    params: Dict[str, str] = {
        "select": "job_key,job_type,user_id,payload,status,priority,run_after,attempts,max_attempts,worker_id,updated_at,started_at,last_error,health_consent_version,health_consent_revision",
        "status": "eq.queued",
        "run_after": f"lte.{now_iso}",
        "order": "priority.desc,updated_at.asc",
        "limit": "1",
    }
    if job_types:
        params["job_type"] = _in_list(job_types)

    resp = await sb_get(f"/rest/v1/{JOBS_TABLE}", params=params, timeout=6.0)
    if resp.status_code not in (200, 206):
        _raise_on_postgrest_unavailable(resp)
        logger.error("fetch_next_queued_job failed: %s %s", resp.status_code, (resp.text or "")[:500])
        return None
    try:
        data = resp.json()
    except Exception:
        return None
    if not (isinstance(data, list) and data and isinstance(data[0], dict)):
        return None
    return _row_to_job(data[0])


async def claim_job(
    *,
    job_key: str,
    worker_id: str,
    attempts: int,
    candidate: Optional[AstorJob] = None,
) -> Optional[AstorJob]:
    """Try to claim the job by patching status queued -> running.

    Returns the claimed job row if succeeded, else None.
    """
    ensure_supabase_config()
    jk = str(job_key or "").strip()
    if not jk:
        return None

    now_iso = _now_iso_z()
    patch = {
        "status": "running",
        "worker_id": str(worker_id or "").strip() or None,
        "started_at": now_iso,
        "updated_at": now_iso,
        "attempts": int(attempts or 0) + 1,
    }

    params = {"job_key": f"eq.{jk}", "status": "eq.queued"}
    if candidate is not None and candidate.health_consent_version is not None:
        params.update(user_id=f'eq.{candidate.user_id}', job_type=f'eq.{candidate.job_type}',
            health_consent_version=f'eq.{candidate.health_consent_version}',
            health_consent_revision=f'eq.{candidate.health_consent_revision}',
            updated_at='eq.' + candidate.updated_at if candidate.updated_at else 'is.null')
    if jk.startswith("fcm_push:emotion_log_once:"):
        # An earlier poll may predate a claim and a subsequent stale requeue.
        # Only the original queued revision is allowed to enter delivery.
        if (candidate is None or candidate.job_key != jk or candidate.job_type != "send_fcm_push_v1"
                or candidate.attempts != attempts or not candidate.updated_at):
            return None
        params.update(job_type="eq.send_fcm_push_v1", attempts=f"eq.{attempts}",
                      max_attempts=f"eq.{candidate.max_attempts}", updated_at="eq." + candidate.updated_at)
        if attempts != 0 or candidate.max_attempts != 1:
            patch = dict(status="failed", last_error="emotion_delivery_unconfirmed",
                         finished_at=now_iso, updated_at=now_iso)
    if candidate is not None and candidate.job_type in MAP_JOB_TYPES:
        if candidate.job_key != jk or candidate.attempts != attempts:
            return None
        params.update(attempts=f'eq.{candidate.attempts}', max_attempts=f'eq.{candidate.max_attempts}',
                      updated_at='eq.' + candidate.updated_at if candidate.updated_at else 'is.null')
        if (candidate.last_error == MAP_MODEL_PROVIDER_BUSY
                and 0 < candidate.attempts <= candidate.max_attempts):
            # Capacity deferral is the same attempt, with a new lease. Keep
            # its number so storage retains previously admitted checkpoints.
            params['last_error'] = 'eq.' + MAP_MODEL_PROVIDER_BUSY
            patch.update(run_after=now_iso, last_error=MAP_MODEL_PROVIDER_BUSY, attempts=candidate.attempts)
        elif candidate.attempts >= candidate.max_attempts:
            # An exhausted legacy queued row terminates without acquiring a model.
            patch = dict(status='failed', last_error='map_attempts_exhausted',
                         finished_at=now_iso, updated_at=now_iso)
        else:
            patch.update(run_after=now_iso, last_error=None, attempts=candidate.attempts + 1)
        _clear_map_shortfall(candidate, patch)
    resp = await sb_patch(
        f"/rest/v1/{JOBS_TABLE}", json=patch, params=params,
        prefer="return=representation", timeout=8.0)
    if resp.status_code not in (200, 204):
        _raise_on_postgrest_unavailable(resp)
        logger.error("claim_job failed: %s %s", resp.status_code, (resp.text or "")[:500])
        return None
    if resp.status_code == 204:
        return None
    try:
        data = resp.json()
    except Exception:
        return None
    if not (isinstance(data, list) and data and isinstance(data[0], dict)):
        return None
    return _row_to_job(data[0]) if data[0].get("status") == "running" else None


def _map_claim_params(job: AstorJob) -> Dict[str, str]:
    if (job.job_type not in MAP_JOB_TYPES or not job.worker_id or job.attempts < 1
            or not job.started_at or not job.updated_at):
        raise MapJobClaimUnavailable('map_claim_incomplete')
    return {'job_key': 'eq.' + job.job_key, 'status': 'eq.running',
            'worker_id': 'eq.' + job.worker_id, 'attempts': f'eq.{job.attempts}',
            'started_at': 'eq.' + job.started_at,
            'run_after': 'eq.' + job.run_after if job.run_after else 'is.null'}


def _settlement_claim_params(job: AstorJob) -> Dict[str, str]:
    if job.job_type not in PUSH_JOB_TYPES:
        return _map_claim_params(job)
    if not job.worker_id or job.attempts < 1 or not job.started_at or not job.updated_at:
        raise MapJobClaimUnavailable("push_claim_incomplete")
    return {
        "job_key": "eq." + job.job_key, "job_type": "eq." + job.job_type, "status": "eq.running",
        "user_id": "eq." + job.user_id, "worker_id": "eq." + job.worker_id,
        "attempts": f"eq.{job.attempts}", "started_at": "eq." + job.started_at,
    }


# Only the two single-recipient notifications whose enqueue is insert-only.
# No body, token, endpoint or provider response is written to this marker.
NATIVE_UNCONFIRMED = "native_dispatch_unconfirmed"
WEB_UNCONFIRMED = "web_push_finish_unconfirmed"
_NATIVE_KEYS = ("fcm_push:follow_request:", "fcm_push:watashi_map_updated:")
_NATIVE_NOT_STARTED = f"(last_error.is.null,last_error.neq.{NATIVE_UNCONFIRMED})"
_native_scope = ContextVar("native_dispatch", default=None)


def native_dispatch_for(job: AstorJob):
    if job.job_type == "send_fcm_push_v1" and job.job_key.startswith(_NATIVE_KEYS):
        return NativeDispatch(job)
    return None


class NativeDispatch:
    def __init__(self, job: AstorJob):
        self.job = job
        self.reserving = False
        self.reserved = False
        self.may_have_sent = False

    async def deliver(self, handler):
        scope = _native_scope.set(self)
        try:
            return await handler(user_id=self.job.user_id, payload=self.job.payload)
        finally:
            _native_scope.reset(scope)

    async def reserve(self):
        # A lost acknowledgement is not a permit. Do not clear a marker that
        # could belong to another invocation of the same running claim.
        self.reserving = True
        job = self.job
        if (self.may_have_sent or job.job_type != "send_fcm_push_v1"
                or not job.job_key.startswith(_NATIVE_KEYS)
                or job.payload.get("event_type") != job.job_key.split(":")[1]
                or type(job.payload.get("recipient_user_ids")) is not list
                or len(job.payload["recipient_user_ids"]) != 1):
            raise RuntimeError("Invalid single-recipient dispatch")
        params = {**_settlement_claim_params(job), "updated_at": "eq." + job.updated_at,
                  "select": "job_key,updated_at,last_error"}
        if self.reserved:  # credential refresh after a confirmed 401
            params["last_error"] = "eq." + NATIVE_UNCONFIRMED
        else:
            params["or"] = _NATIVE_NOT_STARTED
        result = await sb_patch(f"/rest/v1/{JOBS_TABLE}", params=params,
            json={"last_error": NATIVE_UNCONFIRMED}, prefer="return=representation", timeout=5.0)
        rows = result.json() if result.status_code == 200 else None
        if (type(rows) is not list or len(rows) != 1 or type(rows[0]) is not dict
                or rows[0].get("job_key") != job.job_key or rows[0].get("last_error") != NATIVE_UNCONFIRMED
                or _parse_iso_z(rows[0].get("updated_at")) is None):
            raise RuntimeError("Dispatch permit unavailable")
        job.updated_at = rows[0]["updated_at"]
        self.reserved = True
        self.reserving = False


async def post_native(client, url, **kwargs):
    dispatch = _native_scope.get()
    if dispatch is None:
        return await client.post(url, **kwargs)
    await dispatch.reserve()
    dispatch.may_have_sent = True
    try:
        response = await client.post(url, **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        dispatch.may_have_sent = False
        raise
    if response.status_code in (400, 401, 403, 404, 413, 429):
        dispatch.may_have_sent = False
    return response


async def renew_map_job_progress(job: AstorJob) -> None:
    # run_after schedules queued rows only. While running it holds the last
    # accepted phase; started_at continues to report the original claim time.
    # CAS the enqueue revision before accepting the database's returned revision.
    params = {**_map_claim_params(job), 'updated_at': 'eq.' + job.updated_at,
              'select': 'run_after,updated_at'}
    try:
        stamp = _now_iso_z()
        response = await sb_patch(f'/rest/v1/{JOBS_TABLE}', params=params,
            json={'run_after': stamp}, prefer='return=representation', timeout=8.0)
        if response.status_code != 200:
            raise MapJobClaimUnavailable('map_progress_unavailable')
        rows = response.json()
        if rows == []:
            raise MapJobClaimChanged('map_claim_changed')
        if (not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict)
                or _parse_iso_z(rows[0].get('run_after')) != _parse_iso_z(stamp)
                or _parse_iso_z(rows[0].get('updated_at')) is None):
            raise MapJobClaimUnavailable('map_progress_unavailable')
        job.run_after, job.updated_at = rows[0]['run_after'], rows[0]['updated_at']
    except (MapJobClaimChanged, MapJobClaimUnavailable):
        raise
    except Exception:
        raise MapJobClaimUnavailable('map_progress_unavailable') from None


async def check_map_job_owner(job: AstorJob) -> None:
    # Final artifact assembly is verified progress. Renew and confirm ownership
    # immediately before persistence, so a stale scan cannot reclaim this commit.
    await renew_map_job_progress(job)


async def map_history_checkpoint(job: AstorJob, scope, model_binding, **write):
    # Optional storage failure leaves the existing in-process retry intact.
    if JOBS_TABLE != 'astor_jobs' or not (job.started_at and job.updated_at and job.worker_id):
        return None
    guard, tier, period_start = scope
    rpc = 'analysis_map_merge_phase_resume_v1' if 'p_merge_ref' in write else 'analysis_map_stage_resume_v1'
    try:
        response = await sb_post_rpc(rpc,
            dict(p_job_key=job.job_key, p_job_type=job.job_type, p_user_id=job.user_id,
                p_worker_id=job.worker_id, p_attempt=job.attempts, p_started_at=job.started_at,
                p_updated_at=job.updated_at, p_run_after=job.run_after,
                p_source_guard=guard, p_tier=tier, p_period_start=period_start,
                p_model_binding=model_binding, **write), timeout=3.0)
        return response.json() if response.status_code == 200 else None
    except (httpx.TransportError, OSError, ValueError, RuntimeError):
        return None


async def prune_map_history_checkpoints():
    if JOBS_TABLE == 'astor_jobs':
        try:
            await sb_post_rpc('purge_analysis_map_stage_resume_v1', {}, timeout=3.0)
        except (httpx.TransportError, OSError, RuntimeError):
            pass


async def _patch_claim_settlement(*, params, patch, prefer):
    # A retry carries the original claim/revision fence. A lost response after
    # a successful transition cannot match that claim again.
    for attempt in range(3):
        try:
            response = await sb_patch(f'/rest/v1/{JOBS_TABLE}', params=params,
                json=patch, prefer=prefer, timeout=8.0)
            if response.status_code not in (429, 500, 502, 503, 504):
                return response
        except (httpx.TransportError, OSError):
            pass
        if attempt < 2:
            await asyncio.sleep(2 ** attempt)
    raise MapJobClaimUnavailable('map_settlement_unavailable')


async def mark_done_if_unchanged(
    *,
    job_key: str,
    worker_id: Optional[str] = None,
    expected_updated_at: Optional[str] = None,
    claim: Optional[AstorJob] = None,
    map_shortfall_guard: Optional[str] = None,
) -> bool:
    """Mark done only if updated_at matches the expected value.

    This prevents clobbering an enqueue that happened while the job was running.
    Returns True if updated (done), False if no row matched the condition.
    """
    ensure_supabase_config()
    jk = str(job_key or "").strip()
    if not jk:
        return False
    now_iso = _now_iso_z()

    params: Dict[str, str] = {"job_key": f"eq.{jk}", "status": "eq.running"}
    if claim is not None:
        params.update(_settlement_claim_params(claim))
    if expected_updated_at:
        params["updated_at"] = f"eq.{expected_updated_at}"

    patch = {
        "status": "done",
        "worker_id": str(worker_id or "").strip() or None,
        "finished_at": now_iso,
        "last_error": None,
        "updated_at": now_iso,
        "run_after": now_iso,
    }

    if map_shortfall_guard is not None:
        if (not valid_map_shortfall_guard(map_shortfall_guard) or claim is None
                or claim.job_type != 'myprofile_latest_refresh_v1'
                or jk != claim.job_key or jk != 'myprofile_latest_refresh:' + claim.user_id
                or worker_id != claim.worker_id or expected_updated_at != claim.updated_at
                or not claim.health_consent_version or type(claim.health_consent_revision) is not int
                or claim.health_consent_revision < 1):
            raise MapJobClaimUnavailable('map_shortfall_claim_invalid')
        params.update(user_id='eq.' + claim.user_id, job_type='eq.' + claim.job_type,
                      health_consent_version='eq.' + claim.health_consent_version,
                      health_consent_revision=f'eq.{claim.health_consent_revision}', select='job_key')
        patch['payload'] = {**claim.payload, _MAP_SHORTFALL: map_shortfall_guard}
    elif claim is not None and expected_updated_at and expected_updated_at == claim.updated_at:
        _clear_map_shortfall(claim, patch)

    if claim is not None:
        resp = await _patch_claim_settlement(params=params, patch=patch, prefer='return=representation')
    else:
        resp = await sb_patch(f'/rest/v1/{JOBS_TABLE}', json=patch, params=params,
            prefer='return=representation', timeout=8.0)
    if resp.status_code not in (200, 204):
        logger.error("mark_done_if_unchanged failed: %s", resp.status_code)
        return False
    if resp.status_code == 204:
        return False
    try:
        data = resp.json()
    except Exception:
        return False
    return bool(isinstance(data, list) and len(data) > 0)


async def _settle_claim_retry(job: AstorJob, patch: Dict[str, Any], *, now: str) -> None:
    # Settle only the revision which ran. A new input (same still-owned claim,
    # different revision) gets its own budget without undoing a replacement claim.
    owner = _settlement_claim_params(job)
    _clear_map_shortfall(job, patch)
    provider_wait = (job.job_type in MAP_JOB_TYPES and patch.get('status') == 'queued'
                     and patch.get('last_error') == MAP_MODEL_PROVIDER_BUSY)
    if job.attempts >= job.max_attempts and not provider_wait:
        patch.update(status='failed', finished_at=now)
    response = await _patch_claim_settlement(patch=patch,
        params={**owner, 'updated_at': 'eq.' + job.updated_at, 'select': 'job_key'},
        prefer='return=representation')
    if response.status_code != 200:
        raise MapJobClaimUnavailable('map_retry_unavailable')
    rows = response.json()
    if not isinstance(rows, list) or len(rows) > 1:
        raise MapJobClaimUnavailable('map_retry_unavailable')
    if not rows and job.job_type == WEB_PUSH_JOB_TYPE and patch["last_error"] == WEB_UNCONFIRMED:
        # A revision change must not clear an unresolved device result.
        raise MapJobClaimUnavailable(WEB_UNCONFIRMED)
    if not rows and job.job_key.startswith(_NATIVE_KEYS):
        raise MapJobClaimUnavailable("native_notification_settlement_unconfirmed")
    if not rows and job.job_key.startswith("fcm_push:emotion_log_once:"):
        raise MapJobClaimUnavailable("emotion_notification_settlement_unconfirmed")
    if not rows:
        run_after = now
        retry_error = None
        if job.job_type in MAP_JOB_TYPES and patch.get('last_error') in _MAP_PROVIDER_WAIT_ERRORS:
            # A new source starts a fresh generation within the provider's existing wait.
            run_after = patch.get('run_after', now)
            retry_error = patch['last_error']
        response = await _patch_claim_settlement(
            patch=dict(status='queued', attempts=0, run_after=run_after, updated_at=now, last_error=retry_error),
            params={**owner, 'updated_at': 'neq.' + job.updated_at}, prefer='return=minimal')
        if response.status_code not in (200, 204):
            raise MapJobClaimUnavailable('map_retry_unavailable')


async def requeue(
    *,
    job_key: str,
    worker_id: Optional[str] = None,
    error: Optional[str] = None,
    delay_seconds: int = 15,
    claim: Optional[AstorJob] = None,
) -> None:
    ensure_supabase_config()
    jk = str(job_key or "").strip()
    if not jk:
        return
    now_dt = datetime.now(timezone.utc)
    run_after_dt = now_dt + timedelta(seconds=max(1, int(delay_seconds or 15)))
    now_iso = now_dt.isoformat(timespec="microseconds").replace("+00:00", "Z")
    run_after_iso = run_after_dt.isoformat().replace("+00:00", "Z")

    patch = {
        "status": "queued",
        "worker_id": str(worker_id or "").strip() or None,
        "run_after": run_after_iso,
        "last_error": (str(error)[:1500] if error else None),
        "updated_at": now_iso,
    }
    if claim is not None:
        return await _settle_claim_retry(claim, patch, now=now_iso)
    resp = await sb_patch(
        f"/rest/v1/{JOBS_TABLE}",
        json=patch,
        params={"job_key": f"eq.{jk}"},
        prefer="return=minimal",
        timeout=8.0,
    )
    if resp.status_code not in (200, 204):
        logger.error("requeue failed: %s %s", resp.status_code, (resp.text or "")[:500])


async def mark_consent_denied(job: AstorJob, *, worker_id: str) -> None:
    """Fail only this exact claim. Never settle a replaced generation."""
    if (not job.job_key or not job.user_id or not job.job_type or job.worker_id != worker_id
            or not job.updated_at or not job.started_at or job.attempts < 1):
        raise MapJobClaimUnavailable('consent_claim_incomplete')
    now_iso = _now_iso_z()
    params = {'job_key': 'eq.' + job.job_key, 'job_type': 'eq.' + job.job_type,
        'user_id': 'eq.' + job.user_id, 'status': 'eq.running', 'worker_id': 'eq.' + worker_id,
        'attempts': f'eq.{job.attempts}', 'updated_at': 'eq.' + job.updated_at,
        'started_at': 'eq.' + job.started_at, 'select': 'job_key'}
    resp = await sb_patch(f"/rest/v1/{JOBS_TABLE}",
        json={'status':'failed','finished_at':now_iso,'last_error':'health_consent_required','updated_at':now_iso},
        params=params, prefer='return=representation', timeout=8.0)
    if resp.status_code != 200:
        raise MapJobClaimUnavailable('consent_settlement_unavailable')
    rows = resp.json()
    if not isinstance(rows, list) or len(rows) != 1:
        raise MapJobClaimUnavailable('consent_claim_changed')


async def mark_failed(
    *,
    job_key: str,
    worker_id: Optional[str] = None,
    error: Optional[str] = None,
    claim: Optional[AstorJob] = None,
) -> None:
    ensure_supabase_config()
    jk = str(job_key or "").strip()
    if not jk:
        return
    now_iso = _now_iso_z()
    patch = {
        "status": "failed",
        "worker_id": str(worker_id or "").strip() or None,
        "finished_at": now_iso,
        "last_error": (str(error)[:1500] if error else None),
        "updated_at": now_iso,
    }
    if claim is not None:
        return await _settle_claim_retry(claim, patch, now=now_iso)
    resp = await sb_patch(
        f"/rest/v1/{JOBS_TABLE}",
        json=patch,
        params={"job_key": f"eq.{jk}"},
        prefer="return=minimal",
        timeout=8.0,
    )
    if resp.status_code not in (200, 204):
        logger.error("mark_failed failed: %s %s", resp.status_code, (resp.text or "")[:500])


def _running_idle_seconds(row, now):
    start = row.get('started_at') or row.get('updated_at')
    age = _age_seconds(start, now_dt=now)
    if row.get('job_type') in MAP_JOB_TYPES:
        last_progress = _age_seconds(row.get('run_after'), now_dt=now)
        if age is not None and last_progress is not None:
            return min(age, last_progress)
    return age


async def fetch_queue_stats(
    *,
    job_types: Optional[List[str]] = None,
    stale_running_seconds: int = 900,
    limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Return lightweight queue stats for worker operation and scaling decisions.

    This intentionally reads only queued/running/failed rows. ``done`` jobs are not
    counted because they can accumulate historically and do not represent current pressure.
    """
    ensure_supabase_config()
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat().replace("+00:00", "Z")
    max_rows = max(1, int(limit or QUEUE_STATS_LIMIT or 5000))
    params: Dict[str, str] = {
        "select": "job_key,job_type,status,priority,run_after,attempts,max_attempts,worker_id,updated_at,started_at,last_error",
        "status": _in_list(["queued", "running", "failed"]),
        "order": "priority.desc,updated_at.asc",
        "limit": str(max_rows),
    }
    if job_types:
        params["job_type"] = _in_list(job_types)

    resp = await sb_get(f"/rest/v1/{JOBS_TABLE}", params=params, timeout=8.0)
    if resp.status_code not in (200, 206):
        raise RuntimeError(f"fetch_queue_stats failed: {resp.status_code} {(resp.text or '')[:800]}")
    rows = resp.json()
    if not isinstance(rows, list):
        rows = []

    by_status: Dict[str, int] = {}
    by_type: Dict[str, Dict[str, int]] = {}
    oldest_ready_age: Optional[float] = None
    oldest_running_age: Optional[float] = None
    stale_running: List[Dict[str, Any]] = []
    delayed_count = 0
    ready_count = 0

    for row in rows:
        if not isinstance(row, dict):
            continue
        status = str(row.get("status") or "unknown")
        job_type = str(row.get("job_type") or "unknown")
        by_status[status] = by_status.get(status, 0) + 1
        bucket = by_type.setdefault(job_type, {})
        bucket[status] = bucket.get(status, 0) + 1

        if status == "queued":
            run_after = _parse_iso_z(row.get("run_after"))
            if run_after and run_after > now_dt:
                delayed_count += 1
            else:
                ready_count += 1
                age = _age_seconds(row.get("updated_at") or row.get("run_after"), now_dt=now_dt)
                if age is not None:
                    oldest_ready_age = age if oldest_ready_age is None else max(oldest_ready_age, age)
        elif status == "running":
            age = _age_seconds(row.get("started_at") or row.get("updated_at"), now_dt=now_dt)
            if age is not None:
                oldest_running_age = age if oldest_running_age is None else max(oldest_running_age, age)
                idle = _running_idle_seconds(row, now_dt)
                if stale_running_seconds > 0 and idle is not None and idle >= stale_running_seconds:
                    stale_running.append(
                        {
                            "job_key": str(row.get("job_key") or ""),
                            "job_type": job_type,
                            "worker_id": row.get("worker_id"),
                            "age_seconds": int(age),
                            **({"idle_seconds": int(idle)} if job_type in MAP_JOB_TYPES else {}),
                            "started_at": row.get("started_at"),
                            "updated_at": row.get("updated_at"),
                        }
                    )

    return {
        "table": JOBS_TABLE,
        "checked_at": now_iso,
        "row_sample_limit": max_rows,
        "sampled_rows": len(rows),
        "by_status": by_status,
        "by_type": by_type,
        "ready_queued": ready_count,
        "delayed_queued": delayed_count,
        "oldest_ready_age_seconds": int(oldest_ready_age) if oldest_ready_age is not None else 0,
        "oldest_running_age_seconds": int(oldest_running_age) if oldest_running_age is not None else 0,
        "stale_running_seconds": int(stale_running_seconds or 0),
        "stale_running_count": len(stale_running),
        "stale_running_jobs": stale_running[:50],
    }


async def requeue_stale_running_jobs(
    *,
    job_types: Optional[List[str]] = None,
    stale_running_seconds: int = 900,
    limit: int = 25,
    worker_id: Optional[str] = None,
) -> int:
    """Requeue running jobs that look abandoned by a dead worker process.

    MAP jobs retain their claim time and renew run_after on accepted work. Other
    jobs use the original claim age and configured stale-running threshold.
    """
    ensure_supabase_config()
    threshold = max(60, int(stale_running_seconds or 900))
    max_rows = max(1, int(limit or 25))
    now_dt = datetime.now(timezone.utc)

    params: Dict[str, str] = {
        "select": "job_key,job_type,status,worker_id,started_at,updated_at,run_after,attempts,max_attempts,last_error",
        "status": "eq.running",
        "order": "started_at.asc,updated_at.asc",
        "limit": str(max_rows * 4),
    }
    # Prevent very old but actively progressing MAPs from occupying the entire
    # limited scan ahead of genuinely abandoned jobs.
    cutoff = (now_dt - timedelta(seconds=threshold)).isoformat()
    params['or'] = f'(job_type.not.{_in_list(sorted(MAP_JOB_TYPES))},run_after.is.null,run_after.lte.{cutoff})'
    if job_types:
        params["job_type"] = _in_list(job_types)

    resp = await sb_get(f"/rest/v1/{JOBS_TABLE}", params=params, timeout=8.0)
    if resp.status_code not in (200, 206):
        logger.error("requeue_stale_running_jobs scan failed: %s %s", resp.status_code, (resp.text or "")[:500])
        return 0
    try:
        rows = resp.json()
    except Exception:
        rows = []
    if not isinstance(rows, list):
        rows = []

    candidates: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        age = _running_idle_seconds(row, now_dt)
        if age is None or age < threshold:
            continue
        jk = str(row.get("job_key") or "").strip()
        if not jk:
            continue
        candidates.append(row)
        if len(candidates) >= max_rows:
            break

    requeued = 0
    now_iso = now_dt.isoformat().replace("+00:00", "Z")
    for row in candidates:
        jk = str(row.get("job_key") or "").strip()
        if not jk:
            continue
        patch = {
            "status": "queued",
            "worker_id": str(worker_id or "").strip() or None,
            "run_after": now_iso,
            "last_error": "stale_running_requeued",
            "updated_at": now_iso,
        }
        filters = {"job_key": f"eq.{jk}", "status": "eq.running"}
        if row.get("job_type") == WEB_PUSH_JOB_TYPE:
            # Stale scans cannot erase a later failed receipt, or allow a
            # completed sibling to clear it on the next worker pass.
            for field in ("job_type", "worker_id", "started_at", "updated_at", "attempts", "max_attempts"):
                value = row.get(field)
                filters[field] = "is.null" if value is None else f"eq.{value}"
            if row.get("last_error") == WEB_UNCONFIRMED:
                filters["last_error"] = "eq." + WEB_UNCONFIRMED
                patch["last_error"] = WEB_UNCONFIRMED
                if int(row.get("attempts") or 0) >= int(row.get("max_attempts") or 5):
                    patch.update(status="failed", finished_at=now_iso)
            else:
                filters["or"] = f"(last_error.is.null,last_error.neq.{WEB_UNCONFIRMED})"
        if row.get("job_type") == "send_fcm_push_v1" and jk.startswith(_NATIVE_KEYS):
            # A pre-dispatch scan must not requeue a later dispatch, even
            # when the marker write did not change updated_at.
            for field in ("job_type", "worker_id", "started_at", "updated_at", "attempts", "max_attempts"):
                value = row.get(field)
                filters[field] = "is.null" if value is None else f"eq.{value}"
            if row.get("last_error") == NATIVE_UNCONFIRMED:
                filters["last_error"] = "eq." + NATIVE_UNCONFIRMED
                patch.update(status="failed", finished_at=now_iso, last_error=NATIVE_UNCONFIRMED)
            else:
                filters["or"] = _NATIVE_NOT_STARTED
        if row.get('job_type') in MAP_JOB_TYPES:
            # A phase heartbeat, a new enqueue, or another claim after this
            # scan must win. A dead final attempt must not be launched again.
            for field in ('worker_id', 'started_at', 'run_after', 'updated_at', 'attempts', 'max_attempts'):
                value = row.get(field)
                filters[field] = 'is.null' if value is None else f'eq.{value}'
            started, revised, progress = (_parse_iso_z(row.get(key)) for key in ('started_at', 'updated_at', 'run_after'))
            # New MAP claims mark run_after == started_at. A database-updated
            # revision on claim alone is not evidence of another input.
            legacy_dirty = started and revised and revised > started and (progress is None or progress < started)
            if row.get('last_error') == 'map_updated_while_running' or legacy_dirty:
                patch.update(attempts=0, last_error=None)
            elif int(row.get('attempts') or 0) >= int(row.get('max_attempts') or 8):
                patch.update(status='failed', finished_at=now_iso, last_error='map_progress_stalled')
        try:
            r = await sb_patch(
                f"/rest/v1/{JOBS_TABLE}",
                json=patch,
                params=filters,
                prefer="return=representation",
                timeout=8.0,
            )
            if r.status_code == 200:
                changed = r.json()
                if isinstance(changed, list) and changed:
                    if patch["last_error"] == NATIVE_UNCONFIRMED:
                        logger.warning("Native notification requires reconciliation")
                    elif patch["status"] == "failed" and patch["last_error"] == WEB_UNCONFIRMED:
                        logger.warning("Web notification requires reconciliation")
                    elif patch['status'] == 'failed':
                        logger.warning('Stalled MAP generation exhausted its attempts')
                    else:
                        requeued += 1
            elif r.status_code == 204 and patch['status'] == 'queued' and row.get('job_type') not in MAP_JOB_TYPES:
                requeued += 1
        except Exception as exc:
            logger.error("requeue stale running job failed. key=%s err=%s", jk, exc)
    return requeued
