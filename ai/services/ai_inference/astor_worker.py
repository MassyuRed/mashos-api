# -*- coding: utf-8 -*-
"""astor_worker.py

Cloud Run worker for interactive replies and background jobs
----------------------------------------------------------------

Run:
  python astor_worker.py

Env:
  - SUPABASE_URL
  - SUPABASE_SERVICE_ROLE_KEY
  - ASTOR_JOBS_TABLE=astor_jobs
  - ASTOR_WORKER_ID (optional)
  - ASTOR_WORKER_PROFILE=all|core|analysis|inspect|summary|notification
  - ASTOR_WORKER_JOB_TYPES=... (optional comma separated override)
  - ASTOR_WORKER_INCLUDE_REQUIRED_JOB_TYPES=true
  - ASTOR_WORKER_POLL_INTERVAL_SECONDS=1.0
  - ASTOR_WORKER_MAINTENANCE_INTERVAL_SECONDS=60
  - ASTOR_WORKER_STALE_RUNNING_SECONDS=900
  - ASTOR_WORKER_STALE_REQUEUE_LIMIT=25
  - ASTOR_WORKER_QUEUE_STATS_LOG_ENABLED=true
  - ASTOR_WORKER_LOG_LEVEL=INFO

This worker consumes jobs enqueued by API (e.g., emotion/submit) and executes
heavy tasks out-of-process, improving API stability.
"""

from __future__ import annotations

import asyncio
from functools import partial
import json
import logging
import os
import re
import signal
import socket
import sys
import time
import types
from pathlib import Path
from datetime import datetime, timezone
from random import randrange
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

_CURRENT_DIR = Path(__file__).resolve().parent
if str(_CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(_CURRENT_DIR))

if __name__ == "__main__":
    import emlis_cloud_events
    emlis_cloud_events.install("worker")
    # Cloud Run saves and reserves emotion notifications in SQL. Keep the
    # transport queued before importing the module that snapshots these flags.
    # This never turns on FCM itself or changes anyone's notification settings.
    os.environ.setdefault("FCM_PUSH_QUEUE_ENABLED", "true")
    if os.getenv("EMLIS_INITIAL_CONCURRENCY") in {str(n) for n in range(2, 9)}:
        os.environ.setdefault("EMLIS_FREE_INITIAL_PAIR_OPT_IN", "true")


def _install_optional_perf_runtime_stubs() -> None:
    """Keep worker startup alive if additive perf helper modules are absent.

    Some deployments may momentarily run the worker on a revision where helper
    files (response_microcache / request_metrics) are missing or not yet synced.
    In that case we degrade to no-op behavior instead of crash-looping at import
    time before the worker can even start polling jobs.
    """

    if "request_metrics" not in sys.modules:
        try:
            import request_metrics  # type: ignore  # noqa: F401
        except Exception:
            stub = types.ModuleType("request_metrics")

            def _noop(*args, **kwargs):
                return None

            stub.begin_request_metrics = lambda *args, **kwargs: None  # type: ignore[attr-defined]
            stub.finish_request_metrics = _noop  # type: ignore[attr-defined]
            stub.snapshot_request_metrics = lambda: {}  # type: ignore[attr-defined]
            stub.record_cache_coalesced = _noop  # type: ignore[attr-defined]
            stub.record_cache_hit = _noop  # type: ignore[attr-defined]
            stub.record_cache_miss = _noop  # type: ignore[attr-defined]
            stub.record_supabase_call = _noop  # type: ignore[attr-defined]
            sys.modules["request_metrics"] = stub

    if "response_microcache" not in sys.modules:
        try:
            import response_microcache  # type: ignore  # noqa: F401
        except Exception:
            stub = types.ModuleType("response_microcache")

            async def _get_or_compute(key, ttl_seconds, producer, *, ttl_resolver=None):
                return await producer()

            def _build_cache_key(prefix, payload=None):
                base = str(prefix or "").strip().rstrip(":")
                if not payload:
                    return base
                try:
                    encoded = json.dumps(
                        payload,
                        sort_keys=True,
                        separators=(",", ":"),
                        ensure_ascii=False,
                        default=str,
                    )
                except Exception:
                    encoded = str(payload)
                return f"{base}:{encoded}"

            async def _invalidate_prefix(prefix):
                return 0

            async def _invalidate_exact(key):
                return 0

            stub.get_or_compute = _get_or_compute  # type: ignore[attr-defined]
            stub.build_cache_key = _build_cache_key  # type: ignore[attr-defined]
            stub.invalidate_prefix = _invalidate_prefix  # type: ignore[attr-defined]
            stub.invalidate_exact = _invalidate_exact  # type: ignore[attr-defined]
            sys.modules["response_microcache"] = stub


_install_optional_perf_runtime_stubs()

from analysis_job_progress import MapHistoryProgress, MapJobClaimChanged, MapJobClaimUnavailable, map_job_progress
from analysis_cumulative_service import AnalysisMapProviderBusy
from astor_job_types import (
    DEEP_INSIGHT_RECORD_ASSESSMENT_JOB, JOB_TYPE_PROFILES, PUSH_JOB_TYPES,
    REQUIRED_JOB_TYPES, RETIRED_BACKGROUND_JOBS, WEB_PUSH_JOB_TYPE,
)
from astor_job_queue import (
    JOBS_TABLE, MAP_JOB_TYPES, check_map_job_owner, renew_map_job_progress,
    MAP_MODEL_PROVIDER_BUSY, NATIVE_UNCONFIRMED, WEB_UNCONFIRMED, native_dispatch_for,
    map_history_checkpoint, prune_map_history_checkpoints,
    fetch_next_queued_job,
    claim_job,
    enqueue_job,
    mark_done_if_unchanged,
    requeue,
    mark_failed,
    mark_consent_denied,
    fetch_queue_stats,
    requeue_stale_running_jobs,
)
import native_fcm
from supabase_client import sb_get, sb_patch, sb_post, sb_post_rpc  # type: ignore


from astor_self_structure_report import AnalysisMapContentUnavailable, refresh_myprofile_latest_report  # type: ignore

from api_emotion_submit import (  # type: ignore
    _fetch_push_tokens_for_users,
    _filter_current_emotion_recipients,
    _resolve_emotion_log_push_targets,
    _send_emotion_log_push,
    _send_fcm_push,
)
from follow_content_visibility import canonical_user_id
from follow_request_notifications import (
    FOLLOW_REQUEST_NOTIFICATION,
    FOLLOW_REQUEST_NOTIFICATION_BODY,
    follow_request_notification_data,
)
from web_push import deliver_web_push_job, enqueue_due_web_push

_services_root = Path(__file__).resolve().parent.parent
if str(_services_root) not in sys.path:
    sys.path.insert(0, str(_services_root))

# Self structure engine
from analysis_engine.self_structure_engine.signal_extraction import extract_signal_results  # type: ignore
from analysis_engine.self_structure_engine.fusion import fuse_signal_results  # type: ignore
from analysis_engine.self_structure_engine.builders import (  # type: ignore
    build_self_structure_standard_row,
    build_self_structure_deep_row,
)
from analysis_engine.models import BuildContext, SelfStructureInput  # type: ignore

try:
    from analysis_engine_adapter import build_self_structure_inputs_from_snapshot_payload  # type: ignore
except Exception:  # pragma: no cover - backward compatibility while adapter lands
    build_self_structure_inputs_from_snapshot_payload = None  # type: ignore

from astor_account_status_store import (  # type: ignore
    ACCOUNT_STATUS_SUMMARIES_TABLE,
    ACCOUNT_STATUS_VERSION,
    STATUS_READY as ACCOUNT_STATUS_STATUS_READY,
    fail_account_status_summary,
    build_account_status_source_hash,
    promote_account_status_summary,
    upsert_account_status_draft,
)
from astor_account_status_kernel import (  # type: ignore
    SUPPORTED_ACCOUNT_STATUS_TOTAL_KEYS,
    generate_account_status_summary,
)

from astor_emotion_log_feed_store import (  # type: ignore
    EMOTION_LOG_FEED_SUMMARIES_READ_TABLE as FRIEND_FEED_SUMMARIES_READ_TABLE,
    EMOTION_LOG_FEED_VERSION as FRIEND_FEED_VERSION,
    EMOTION_LOG_FEED_MAX_ITEMS as FRIEND_FEED_MAX_ITEMS,
    ALLOWED_STRENGTHS as FRIEND_FEED_ALLOWED_STRENGTHS,
    STATUS_READY as FRIEND_FEED_STATUS_READY,
    fail_emotion_log_feed_summary as fail_friend_feed_summary,
    build_friend_feed_source_hash,
    promote_emotion_log_feed_summary as promote_friend_feed_summary,
    select_emotion_log_feed_items as select_friend_feed_items,
    upsert_emotion_log_feed_draft as upsert_friend_feed_draft,
)
from astor_emotion_log_feed_kernel import (  # type: ignore
    generate_emotion_log_feed as generate_friend_feed,
)

MATERIAL_SNAPSHOTS_TABLE = (os.getenv("MATERIAL_SNAPSHOTS_TABLE") or "material_snapshots").strip() or "material_snapshots"
SNAPSHOT_SCOPE_DEFAULT = (os.getenv("SNAPSHOT_SCOPE_DEFAULT") or "global").strip() or "global"
ANALYSIS_RESULTS_TABLE = (os.getenv("ANALYSIS_RESULTS_TABLE") or "analysis_results").strip() or "analysis_results"
WORKER_LOGGER = logging.getLogger("astor_worker")


def _parse_job_types(raw: str) -> List[str]:
    xs: List[str] = []
    for p in (raw or "").split(","):
        s = p.strip()
        if s and s not in {"refresh_ranking_board_v1", "inspect_ranking_board_v1"}:
            xs.append(s)
    return xs


def _merge_required_job_types(job_types: List[str]) -> List[str]:
    merged: List[str] = []
    seen = set()
    for jt in list(job_types or []) + list(REQUIRED_JOB_TYPES):
        s = str(jt or "").strip()
        if not s or s in seen:
            continue
        seen.add(s)
        merged.append(s)
    return merged


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return bool(default)
    return str(raw).strip().lower() in ("1", "true", "yes", "on", "y")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)) or default)
    except Exception:
        return int(default)


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)) or default)
    except Exception:
        return float(default)


def _resolve_worker_job_types() -> List[str]:
    """Resolve worker scope for horizontal scaling.

    Default remains backward compatible: if ASTOR_WORKER_JOB_TYPES is set, older
    deployments still get required job types added unless explicitly disabled.
    For specialized workers, set ASTOR_WORKER_PROFILE=analysis/core/inspect or
    set ASTOR_WORKER_INCLUDE_REQUIRED_JOB_TYPES=false with ASTOR_WORKER_JOB_TYPES.
    """
    raw = os.getenv("ASTOR_WORKER_JOB_TYPES")
    if raw is not None and str(raw).strip():
        job_types = _parse_job_types(str(raw))
        include_required = _env_bool("ASTOR_WORKER_INCLUDE_REQUIRED_JOB_TYPES", True)
        return _merge_required_job_types(job_types) if include_required else (job_types or ["retired_ranking_disabled"])

    profile = (os.getenv("ASTOR_WORKER_PROFILE") or "all").strip().lower() or "all"
    if profile == "ranking":
        return ["retired_ranking_disabled"]
    return list(JOB_TYPE_PROFILES.get(profile) or JOB_TYPE_PROFILES["all"])


def _format_queue_stats_for_log(stats: Dict[str, Any]) -> str:
    by_status = stats.get("by_status") if isinstance(stats.get("by_status"), dict) else {}
    return (
        f"ready={int(stats.get('ready_queued') or 0)} "
        f"delayed={int(stats.get('delayed_queued') or 0)} "
        f"running={int(by_status.get('running') or 0)} "
        f"failed={int(by_status.get('failed') or 0)} "
        f"oldest_ready_s={int(stats.get('oldest_ready_age_seconds') or 0)} "
        f"stale_running={int(stats.get('stale_running_count') or 0)}"
    )


async def _deep_insight_worker_rpc(name, parameters, result_key, result_type):
    response = await sb_post_rpc(name, parameters, timeout=5.0)
    if response.status_code != 200:
        raise RuntimeError("deep_insight_worker_storage_unavailable")
    result = response.json()
    if type(result) is not dict or type(result.get(result_key)) is not result_type:
        raise RuntimeError("deep_insight_worker_storage_response_invalid")
    return result


async def _run_worker_maintenance(
    *,
    logger: logging.Logger,
    worker_id: str,
    job_types: List[str],
    stale_running_seconds: int,
    stale_requeue_limit: int,
    stats_enabled: bool,
) -> None:
    requeued = 0
    if stale_running_seconds > 0:
        try:
            requeued = await requeue_stale_running_jobs(
                job_types=job_types,
                stale_running_seconds=stale_running_seconds,
                limit=stale_requeue_limit,
                worker_id=worker_id,
            )
            if requeued:
                logger.warning(
                    "stale running jobs requeued. worker_id=%s count=%s stale_after_s=%s",
                    worker_id,
                    requeued,
                    stale_running_seconds,
                )
        except Exception as exc:
            logger.warning("stale running maintenance failed. worker_id=%s err=%s", worker_id, exc)

    if MAP_JOB_TYPES.intersection(job_types):
        await prune_map_history_checkpoints()

    if "send_fcm_push_v1" in job_types:
        try:
            result = await _deep_insight_worker_rpc(
                "deep_insight_theme_notification_enqueue_due", {"p_limit": 50}, "queued", int)
            if result["queued"]:
                logger.info("DeepInsight theme reminders queued. count=%s", result["queued"])
        except Exception:
            logger.warning("DeepInsight theme reminder scheduling unavailable")

    if WEB_PUSH_JOB_TYPE in job_types:
        try:
            queued = await enqueue_due_web_push()
            if queued:
                logger.info("Web Push theme notices queued. count=%s", queued)
        except Exception:
            logger.warning("Web Push theme notice scheduling unavailable")

    if stats_enabled:
        try:
            stats = await fetch_queue_stats(
                job_types=job_types,
                stale_running_seconds=stale_running_seconds,
            )
            logger.info("queue stats. worker_id=%s %s", worker_id, _format_queue_stats_for_log(stats))
        except Exception as exc:
            logger.warning("queue stats fetch failed. worker_id=%s err=%s", worker_id, exc)


def _consent_job_scope(job):
    personal = MAP_JOB_TYPES | {
        DEEP_INSIGHT_RECORD_ASSESSMENT_JOB,
        "refresh_account_status_v1", "inspect_account_status_v1",
        "refresh_friend_feed_v1", "inspect_friend_feed_v1",
    }
    if job.job_type in personal:
        payload = job.payload or {}
        target = payload.get("target_user_id") or payload.get("viewer_user_id")
        return "multi" if target and str(target) != str(job.user_id) else "personal"
    return "other"


def _now_iso_z() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


async def _fetch_latest_snapshot_row(*, user_id: str, scope: str, snapshot_type: str) -> Optional[Dict[str, Any]]:
    uid = str(user_id or "").strip()
    sc = str(scope or "").strip()
    st = str(snapshot_type or "").strip()
    if not uid or not sc or not st:
        return None
    try:
        resp = await sb_get(
            f"/rest/v1/{MATERIAL_SNAPSHOTS_TABLE}",
            params={
                "select": "id,user_id,scope,snapshot_type,source_hash,payload,created_at",
                "user_id": f"eq.{uid}",
                "scope": f"eq.{sc}",
                "snapshot_type": f"eq.{st}",
                "order": "created_at.desc",
                "limit": "1",
            },
            timeout=10.0,
        )
        if resp.status_code not in (200, 206):
            return None
        rows = resp.json()
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            return rows[0]
    except Exception:
        return None
    return None


async def _fetch_latest_internal_snapshot_row(*, user_id: str, scope: str) -> Optional[Dict[str, Any]]:
    return await _fetch_latest_snapshot_row(user_id=user_id, scope=scope, snapshot_type="internal")



async def _upsert_analysis_result(*, row: Dict[str, Any]) -> bool:
    resp = await sb_post(
        f"/rest/v1/{ANALYSIS_RESULTS_TABLE}",
        json=row,
        params={"on_conflict": "target_user_id,snapshot_id,analysis_type,analysis_stage"},
        prefer="resolution=merge-duplicates,return=minimal",
        timeout=10.0,
    )
    return resp.status_code in (200, 201, 204)


def _coerce_summary_int(value: Any) -> Optional[int]:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return int(value)
    except Exception:
        try:
            return int(float(str(value)))
        except Exception:
            return None


async def _fetch_account_status_summary_row_by_id(summary_id: str) -> Optional[Dict[str, Any]]:
    sid = str(summary_id or "").strip()
    if not sid:
        return None
    resp = await sb_get(
        f"/rest/v1/{ACCOUNT_STATUS_SUMMARIES_TABLE}",
        params={
            "select": "id,target_user_id,status,payload,source_hash,version,meta,created_at,updated_at,published_at",
            "id": f"eq.{sid}",
            "limit": "1",
        },
        timeout=8.0,
    )
    if resp.status_code not in (200, 206):
        raise RuntimeError(
            f"fetch account_status_summary by id failed: {resp.status_code} {(resp.text or '')[:800]}"
        )
    rows = resp.json()
    if isinstance(rows, list) and rows and isinstance(rows[0], dict):
        return rows[0]
    return None


def _validate_account_status_payload(payload: Any) -> List[str]:
    flags: List[str] = []
    if not isinstance(payload, dict):
        flags.append("payload_missing")
        return flags

    version = str(payload.get("version") or "").strip()
    if version != ACCOUNT_STATUS_VERSION:
        flags.append(f"version_mismatch:{version or 'missing'}")

    target_user_id = str(payload.get("target_user_id") or "").strip()
    if not target_user_id:
        flags.append("target_user_id_missing")

    totals = payload.get("totals")
    if not isinstance(totals, dict):
        flags.append("totals_missing")
        return flags

    for key in list(SUPPORTED_ACCOUNT_STATUS_TOTAL_KEYS or []):
        if key not in totals:
            flags.append(f"total_missing:{key}")
            continue
        coerced = _coerce_summary_int(totals.get(key))
        if coerced is None:
            flags.append(f"total_invalid:{key}")
        elif coerced < 0:
            flags.append(f"total_negative:{key}")

    return flags


async def _handle_refresh_account_status_v1(*, user_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    uid = str(user_id or "").strip()
    if not uid:
        raise ValueError("user_id is required")

    target_user_id = str((payload or {}).get("target_user_id") or uid).strip()
    if not target_user_id:
        raise ValueError("payload.target_user_id is required")

    trigger = str((payload or {}).get("trigger") or "worker").strip() or "worker"
    requested_at = str((payload or {}).get("requested_at") or _now_iso_z()).strip() or _now_iso_z()
    actor_user_id = str((payload or {}).get("actor_user_id") or uid).strip() or uid

    from health_consent_guard import require_bound_consent
    if target_user_id != uid:
        raise ValueError("account owner mismatch")
    receipt = await require_bound_consent(uid)
    summary_payload = await generate_account_status_summary(target_user_id)
    await require_bound_consent(uid)
    meta: Dict[str, Any] = {"consent_source": "emlis_consent_account_summary", "consent_version": receipt["version"], "consent_revision": receipt["revision"],
        "trigger": trigger,
        "requested_at": requested_at,
        "job_type": "refresh_account_status_v1",
        "kernel": "rpc_kernel_v1",
    }
    if actor_user_id:
        meta["actor_user_id"] = actor_user_id

    summary_row = await upsert_account_status_draft(
        target_user_id,
        summary_payload,
        meta=meta,
        version=1,
    )

    return {
        "status": "ok",
        "user_id": uid,
        "target_user_id": target_user_id,
        "summary_id": str((summary_row or {}).get("id") or ""),
        "summary_status": str((summary_row or {}).get("status") or ""),
        "source_hash": str((summary_row or {}).get("source_hash") or ""),
    }


async def _handle_inspect_account_status_v1(*, user_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    uid = str(user_id or "").strip()
    if not uid:
        raise ValueError("user_id is required")

    summary_id = str((payload or {}).get("summary_id") or "").strip()
    if not summary_id:
        raise ValueError("payload.summary_id is required")

    summary_row = await _fetch_account_status_summary_row_by_id(summary_id)
    if not summary_row:
        return {"status": "missing", "user_id": uid, "summary_id": summary_id}

    target_user_id = str(summary_row.get("target_user_id") or (payload or {}).get("target_user_id") or "").strip()
    summary_payload = summary_row.get("payload") if isinstance(summary_row.get("payload"), dict) else {}
    flags = _validate_account_status_payload(summary_payload)
    from health_consent_guard import require_bound_consent
    receipt = await require_bound_consent(uid)
    meta = summary_row.get("meta") if isinstance(summary_row.get("meta"), dict) else {}
    if (target_user_id != uid or meta.get("consent_source") != "emlis_consent_account_summary"
            or meta.get("consent_version") != receipt["version"] or meta.get("consent_revision") != receipt["revision"]):
        return {"status": "withheld", "user_id": uid, "summary_id": summary_id}
    current = await generate_account_status_summary(uid)
    if build_account_status_source_hash(uid, current) != build_account_status_source_hash(uid, summary_payload):
        return {"status": "withheld", "user_id": uid, "summary_id": summary_id}
    await require_bound_consent(uid)

    if target_user_id and isinstance(summary_payload, dict):
        payload_target = str(summary_payload.get("target_user_id") or "").strip()
        if payload_target and payload_target != target_user_id:
            flags.append("target_user_id_mismatch")

    if flags:
        failed = await fail_account_status_summary(
            summary_id,
            "account status summary inspection failed",
            flags={
                "issues": flags,
                "target_user_id": target_user_id,
                "inspector": "inspect_account_status_v1",
            },
        )
        return {
            "status": "failed",
            "user_id": uid,
            "target_user_id": target_user_id,
            "summary_id": summary_id,
            "source_hash": str(summary_row.get("source_hash") or ""),
            "flags": flags,
            "summary_status": str((failed or {}).get("status") or ""),
        }

    promoted = await promote_account_status_summary(
        summary_id,
        extra_meta={
            "inspection": {
                "checked_at": _now_iso_z(),
                "inspector": "inspect_account_status_v1",
                "target_user_id": target_user_id,
                "flags": [],
            }
        },
    )
    return {
        "status": "ready",
        "user_id": uid,
        "target_user_id": target_user_id,
        "summary_id": summary_id,
        "source_hash": str(summary_row.get("source_hash") or ""),
        "summary_status": str((promoted or {}).get("status") or ""),
        "flags": [],
    }


async def _fetch_friend_feed_summary_row_by_id(summary_id: str) -> Optional[Dict[str, Any]]:
    sid = str(summary_id or "").strip()
    if not sid:
        return None
    resp = await sb_get(
        f"/rest/v1/{FRIEND_FEED_SUMMARIES_READ_TABLE}",
        params={
            "select": "id,viewer_user_id,status,payload,source_hash,version,meta,created_at,updated_at,published_at",
            "id": f"eq.{sid}",
            "limit": "1",
        },
        timeout=8.0,
    )
    if resp.status_code not in (200, 206):
        raise RuntimeError(
            f"fetch friend_feed_summary by id failed: {resp.status_code} {(resp.text or '')[:800]}"
        )
    rows = resp.json()
    if isinstance(rows, list) and rows and isinstance(rows[0], dict):
        return rows[0]
    return None


def _validate_friend_feed_payload(payload: Any) -> List[str]:
    flags: List[str] = []
    if not isinstance(payload, dict):
        flags.append("payload_missing")
        return flags

    version = str(payload.get("version") or "").strip()
    if version != FRIEND_FEED_VERSION:
        flags.append(f"version_mismatch:{version or 'missing'}")

    viewer_user_id = str(payload.get("viewer_user_id") or "").strip()
    if not viewer_user_id:
        flags.append("viewer_user_id_missing")

    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        flags.append("items_missing")
        return flags

    items = select_friend_feed_items(payload)
    if len(raw_items) > FRIEND_FEED_MAX_ITEMS or len(items) > FRIEND_FEED_MAX_ITEMS:
        flags.append(f"items_too_many:{max(len(raw_items), len(items))}")

    for idx, row in enumerate(items):
        if not isinstance(row, dict):
            flags.append(f"item_not_object:{idx}")
            continue

        item_id = str(row.get("id") or "").strip()
        if not item_id:
            flags.append(f"item_id_missing:{idx}")

        owner_name = str(row.get("owner_name") or "").strip()
        if not owner_name:
            flags.append(f"owner_name_missing:{idx}")

        created_at = str(row.get("created_at") or "").strip()
        if not created_at:
            flags.append(f"created_at_missing:{idx}")

        emotions = row.get("items")
        if not isinstance(emotions, list):
            flags.append(f"emotion_items_missing:{idx}")
            continue

        for jdx, emo in enumerate(emotions):
            if not isinstance(emo, dict):
                flags.append(f"emotion_item_not_object:{idx}:{jdx}")
                continue
            emotion_type = str(emo.get("type") or "").strip()
            if not emotion_type:
                flags.append(f"emotion_type_missing:{idx}:{jdx}")
            strength = str(emo.get("strength") or "").strip().lower()
            if strength and strength not in FRIEND_FEED_ALLOWED_STRENGTHS:
                flags.append(f"emotion_strength_invalid:{idx}:{jdx}:{strength}")

    return flags


async def _handle_refresh_friend_feed_v1(*, user_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    uid = str(user_id or "").strip()
    if not uid:
        raise ValueError("user_id is required")

    viewer_user_id = str((payload or {}).get("viewer_user_id") or uid).strip()
    if not viewer_user_id:
        raise ValueError("payload.viewer_user_id is required")

    trigger = str((payload or {}).get("trigger") or "worker").strip() or "worker"
    requested_at = str((payload or {}).get("requested_at") or _now_iso_z()).strip() or _now_iso_z()
    owner_user_id = str((payload or {}).get("owner_user_id") or "").strip()

    from health_consent_guard import require_bound_consent
    if viewer_user_id != uid:
        raise ValueError("feed owner mismatch")
    receipt = await require_bound_consent(uid)
    summary_payload = await generate_friend_feed(viewer_user_id)
    await require_bound_consent(uid)
    meta: Dict[str, Any] = {"consent_source": "emlis_consent_emotion_feed", "consent_version": receipt["version"], "consent_revision": receipt["revision"],
        "trigger": trigger,
        "requested_at": requested_at,
        "job_type": "refresh_friend_feed_v1",
        "kernel": "friend_feed_source_v1",
    }
    if owner_user_id:
        meta["owner_user_id"] = owner_user_id

    summary_row = await upsert_friend_feed_draft(
        viewer_user_id,
        summary_payload,
        meta=meta,
        version=1,
    )

    return {
        "status": "ok",
        "user_id": uid,
        "viewer_user_id": viewer_user_id,
        "summary_id": str((summary_row or {}).get("id") or ""),
        "summary_status": str((summary_row or {}).get("status") or ""),
        "source_hash": str((summary_row or {}).get("source_hash") or ""),
    }


async def _handle_inspect_friend_feed_v1(*, user_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    uid = str(user_id or "").strip()
    if not uid:
        raise ValueError("user_id is required")

    summary_id = str((payload or {}).get("summary_id") or "").strip()
    if not summary_id:
        raise ValueError("payload.summary_id is required")

    summary_row = await _fetch_friend_feed_summary_row_by_id(summary_id)
    if not summary_row:
        return {"status": "missing", "user_id": uid, "summary_id": summary_id}

    viewer_user_id = str(summary_row.get("viewer_user_id") or (payload or {}).get("viewer_user_id") or "").strip()
    summary_payload = summary_row.get("payload") if isinstance(summary_row.get("payload"), dict) else {}
    flags = _validate_friend_feed_payload(summary_payload)
    from health_consent_guard import require_bound_consent
    receipt = await require_bound_consent(uid)
    meta = summary_row.get("meta") if isinstance(summary_row.get("meta"), dict) else {}
    if (viewer_user_id != uid or meta.get("consent_source") != "emlis_consent_emotion_feed"
            or meta.get("consent_version") != receipt["version"] or meta.get("consent_revision") != receipt["revision"]):
        return {"status": "withheld", "user_id": uid, "summary_id": summary_id}
    current = await generate_friend_feed(uid)
    if build_friend_feed_source_hash(uid, current) != build_friend_feed_source_hash(uid, summary_payload):
        return {"status": "withheld", "user_id": uid, "summary_id": summary_id}
    await require_bound_consent(uid)

    if viewer_user_id and isinstance(summary_payload, dict):
        payload_viewer = str(summary_payload.get("viewer_user_id") or "").strip()
        if payload_viewer and payload_viewer != viewer_user_id:
            flags.append("viewer_user_id_mismatch")

    if flags:
        failed = await fail_friend_feed_summary(
            summary_id,
            "friend feed summary inspection failed",
            flags={
                "issues": flags,
                "viewer_user_id": viewer_user_id,
                "inspector": "inspect_friend_feed_v1",
            },
        )
        return {
            "status": "failed",
            "user_id": uid,
            "viewer_user_id": viewer_user_id,
            "summary_id": summary_id,
            "source_hash": str(summary_row.get("source_hash") or ""),
            "flags": flags,
            "summary_status": str((failed or {}).get("status") or ""),
        }

    promoted = await promote_friend_feed_summary(
        summary_id,
        extra_meta={
            "inspection": {
                "checked_at": _now_iso_z(),
                "inspector": "inspect_friend_feed_v1",
                "viewer_user_id": viewer_user_id,
                "flags": [],
            }
        },
    )
    return {
        "status": "ready",
        "user_id": uid,
        "viewer_user_id": viewer_user_id,
        "summary_id": summary_id,
        "source_hash": str(summary_row.get("source_hash") or ""),
        "summary_status": str((promoted or {}).get("status") or ""),
        "flags": [],
    }


def _coerce_str_list(value: Any) -> List[str]:
    if isinstance(value, list):
        out: List[str] = []
        for item in value:
            s = str(item or "").strip()
            if s:
                out.append(s)
        return out
    if isinstance(value, str):
        s = value.strip()
        return [s] if s else []
    return []


_SOURCE_TYPE_ALIASES: Dict[str, str] = {
    "emotion": "emotion_input",
    "emotion_input": "emotion_input",
    "echo": "echo",
    "echoes": "echo",
    "discovery": "discovery",
    "discoveries": "discovery",
}


def _normalize_self_structure_source_type(raw: Any, default: str = "emotion_input") -> str:
    s = str(raw or "").strip().lower()
    if not s:
        return default
    return _SOURCE_TYPE_ALIASES.get(s, s)


_SOURCE_VIEW_KEYS: List[tuple[str, str]] = [
    ("emotion_input", "emotion_inputs"),
    ("emotion_input", "emotion_input"),
    ("echo", "echoes"),
    ("echo", "echo"),
    ("discovery", "discoveries"),
    ("discovery", "discovery"),
]


def _extract_self_structure_view_from_snapshot(snapshot_row: Dict[str, Any]) -> Any:
    payload = snapshot_row.get("payload")
    if isinstance(payload, dict):
        if "self_structure_view" in payload:
            return payload.get("self_structure_view")
        if "items" in payload:
            return payload
        for _, key in _SOURCE_VIEW_KEYS:
            if key in payload:
                return payload
    if isinstance(payload, list):
        return payload
    raise RuntimeError("self_structure_view not found in snapshot payload")


def _default_snapshot_timestamp(snapshot_row: Dict[str, Any]) -> str:
    return str(snapshot_row.get("created_at") or _now_iso_z())


def _coerce_self_structure_item(raw: Dict[str, Any], *, default_source_type: str, default_ts: str, idx: int) -> SelfStructureInput:
    source_type = _normalize_self_structure_source_type(raw.get("source_type"), default=default_source_type)
    source_id = str(raw.get("source_id") or raw.get("id") or f"{source_type}:{idx}").strip()
    timestamp = str(raw.get("timestamp") or raw.get("created_at") or raw.get("updated_at") or default_ts).strip() or default_ts

    text_primary = str(
        raw.get("text_primary")
        or raw.get("text")
        or raw.get("memo")
        or raw.get("answer")
        or raw.get("content")
        or raw.get("body")
        or raw.get("message")
        or ""
    )
    text_secondary = str(
        raw.get("text_secondary")
        or raw.get("memo_action")
        or raw.get("action_text")
        or raw.get("notes")
        or raw.get("note")
        or ""
    )

    prompt_key = raw.get("prompt_key") or raw.get("question_key") or raw.get("q_key")
    question_text = raw.get("question_text") or raw.get("question") or raw.get("prompt") or raw.get("prompt_text")

    try:
        source_weight = float(raw.get("source_weight") or 1.0)
    except Exception:
        source_weight = 1.0

    return SelfStructureInput(
        source_type=source_type,
        source_id=source_id,
        timestamp=timestamp,
        text_primary=text_primary,
        text_secondary=text_secondary,
        prompt_key=(str(prompt_key).strip() if prompt_key is not None and str(prompt_key).strip() else None),
        question_text=(str(question_text).strip() if question_text is not None and str(question_text).strip() else None),
        emotion_signals=_coerce_str_list(raw.get("emotion_signals")),
        action_signals=_coerce_str_list(raw.get("action_signals")),
        social_signals=_coerce_str_list(raw.get("social_signals")),
        source_weight=source_weight,
    )


def _build_self_structure_inputs_from_snapshot_payload(snapshot_view: Any, *, snapshot_row: Optional[Dict[str, Any]] = None) -> List[SelfStructureInput]:
    if callable(build_self_structure_inputs_from_snapshot_payload):
        try:
            items = build_self_structure_inputs_from_snapshot_payload(snapshot_view)  # type: ignore[misc]
            if isinstance(items, list):
                return items
        except Exception:
            WORKER_LOGGER.exception("self_structure adapter failed; falling back to local coercion")

    default_ts = _default_snapshot_timestamp(snapshot_row or {})
    out: List[SelfStructureInput] = []

    if isinstance(snapshot_view, list):
        for idx, it in enumerate(snapshot_view):
            if isinstance(it, SelfStructureInput):
                out.append(it)
            elif isinstance(it, dict):
                out.append(_coerce_self_structure_item(it, default_source_type="emotion_input", default_ts=default_ts, idx=idx))
        return out

    if isinstance(snapshot_view, dict):
        if isinstance(snapshot_view.get("items"), list):
            for idx, it in enumerate(snapshot_view.get("items") or []):
                if isinstance(it, SelfStructureInput):
                    out.append(it)
                elif isinstance(it, dict):
                    out.append(_coerce_self_structure_item(
                        it,
                        default_source_type=_normalize_self_structure_source_type(it.get("source_type"), default="emotion_input"),
                        default_ts=default_ts,
                        idx=idx,
                    ))
            return out

        running_idx = 0
        for default_source_type, key in _SOURCE_VIEW_KEYS:
            items = snapshot_view.get(key)
            if not isinstance(items, list):
                continue
            for it in items:
                if isinstance(it, SelfStructureInput):
                    out.append(it)
                elif isinstance(it, dict):
                    out.append(_coerce_self_structure_item(it, default_source_type=default_source_type, default_ts=default_ts, idx=running_idx))
                running_idx += 1
        return out

    return out


def _build_self_structure_build_context(*, user_id: str, snapshot_row: Dict[str, Any], stage: str) -> BuildContext:
    stg = str(stage or "standard").strip().lower() or "standard"
    if stg not in ("standard", "deep"):
        raise ValueError(f"unsupported self structure stage: {stage}")
    return BuildContext(
        target_user_id=str(user_id or "").strip(),
        snapshot_id=str(snapshot_row.get("id") or "").strip(),
        scope=str(snapshot_row.get("scope") or SNAPSHOT_SCOPE_DEFAULT).strip() or SNAPSHOT_SCOPE_DEFAULT,
        source_hash=str(snapshot_row.get("source_hash") or "").strip(),
        analysis_type="self_structure",
        analysis_version=f"self_structure.{stg}.v1",
        generated_at=_now_iso_z(),
    )


async def _handle_analyze_self_structure_standard_v1(*, user_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    uid = str(user_id or "").strip()
    if not uid:
        raise ValueError("user_id is required")

    from analysis_observed_service import observed_enabled
    if observed_enabled():
        result = await refresh_myprofile_latest_report(user_id=uid, trigger='self_structure_standard')
        return dict(result, scope='cumulative')

    scope = str((payload or {}).get("scope") or SNAPSHOT_SCOPE_DEFAULT).strip() or SNAPSHOT_SCOPE_DEFAULT
    if scope != SNAPSHOT_SCOPE_DEFAULT:
        raise ValueError(f"unsupported scope for self structure standard analysis: {scope}")

    snap = await _fetch_latest_internal_snapshot_row(user_id=uid, scope=scope)
    if not snap:
        raise RuntimeError("internal global snapshot not found")

    view = _extract_self_structure_view_from_snapshot(snap)
    inputs = _build_self_structure_inputs_from_snapshot_payload(view, snapshot_row=snap)
    results = extract_signal_results(inputs, stage="standard")
    fusion = fuse_signal_results(results, stage="standard")
    ctx = _build_self_structure_build_context(user_id=uid, snapshot_row=snap, stage="standard")
    row = build_self_structure_standard_row(ctx=ctx, fusion=fusion, results=results)
    row["updated_at"] = _now_iso_z()
    ok = await _upsert_analysis_result(row=row)
    if not ok:
        raise RuntimeError("analysis_results upsert failed")

    return {
        "status": "ok",
        "user_id": uid,
        "scope": scope,
        "snapshot_id": str(snap.get("id") or ""),
        "source_hash": str(snap.get("source_hash") or ""),
        "analysis_stage": "standard",
        "analysis_version": ctx.analysis_version,
        "evidence_count": len(results),
        "top_role_count": len(list(getattr(fusion, "template_role_scores", []) or [])),
    }


async def _handle_analyze_self_structure_deep_v1(*, user_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    uid = str(user_id or "").strip()
    if not uid:
        raise ValueError("user_id is required")

    from analysis_observed_service import observed_enabled
    if observed_enabled():
        result = await refresh_myprofile_latest_report(user_id=uid, trigger='self_structure_deep')
        return dict(result, scope='cumulative')

    scope = str((payload or {}).get("scope") or SNAPSHOT_SCOPE_DEFAULT).strip() or SNAPSHOT_SCOPE_DEFAULT
    if scope != SNAPSHOT_SCOPE_DEFAULT:
        raise ValueError(f"unsupported scope for self structure deep analysis: {scope}")

    snap = await _fetch_latest_internal_snapshot_row(user_id=uid, scope=scope)
    if not snap:
        raise RuntimeError("internal global snapshot not found")

    view = _extract_self_structure_view_from_snapshot(snap)
    inputs = _build_self_structure_inputs_from_snapshot_payload(view, snapshot_row=snap)
    results = extract_signal_results(inputs, stage="deep")
    fusion = fuse_signal_results(results, stage="deep")
    ctx = _build_self_structure_build_context(user_id=uid, snapshot_row=snap, stage="deep")
    row = build_self_structure_deep_row(ctx=ctx, fusion=fusion, results=results)
    row["updated_at"] = _now_iso_z()
    ok = await _upsert_analysis_result(row=row)
    if not ok:
        raise RuntimeError("analysis_results upsert failed")

    return {
        "status": "ok",
        "user_id": uid,
        "scope": scope,
        "snapshot_id": str(snap.get("id") or ""),
        "source_hash": str(snap.get("source_hash") or ""),
        "analysis_stage": "deep",
        "analysis_version": ctx.analysis_version,
        "evidence_count": len(results),
        "gap_count": len(list(getattr(fusion, "role_gaps", []) or [])),
        "unknown_count": len(list(getattr(fusion, "unknowns", []) or [])),
    }


def _worker_poll_backoff_seconds(base_seconds: float, consecutive_errors: int) -> float:
    base = max(0.5, float(base_seconds or 1.0))
    steps = min(max(int(consecutive_errors) - 1, 0), 5)
    return min(30.0, base * (2 ** steps))


async def _sleep_after_worker_poll_error(
    *,
    logger: logging.Logger,
    stage: str,
    worker_id: str,
    poll_interval: float,
    consecutive_errors: int,
    exc: Exception,
    stop_event,
) -> None:
    from initial_worker import wait_or_stop

    delay = _worker_poll_backoff_seconds(poll_interval, consecutive_errors)
    # Never log exception strings, tracebacks or job identifiers on polling errors.
    logger.warning("Aggregate poll deferred. retry_in=%.2fs", delay)
    await wait_or_stop(stop_event, delay)


async def _notification_consent(*user_ids: str) -> bool:
    """A denial skips delivery; lookup failures defer rather than send."""
    from health_consent_guard import read_current_consent
    for uid in dict.fromkeys(user_ids):
        if not (await read_current_consent(uid))["granted"]:
            return False
    return True


async def _push_preference_allows(recipient: str, kind: str) -> bool:
    """A definite opt-out completes the job. Failed reads must retry without sending."""
    try:
        response = await sb_post_rpc(
            "emlis_push_allowed", {"p_owner": recipient, "p_kind": kind}, timeout=5.0,
        )
        enabled = response.json() if response.status_code == 200 else None
    except Exception:
        raise RuntimeError("push_preference_unavailable") from None
    if type(enabled) is not bool:
        raise RuntimeError("push_preference_unavailable")
    return enabled


async def _handle_send_fcm_push_v1(*, user_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Resolve recipients and send an FCM push job.

    Payload is normally created by fcm_push_queue.enqueue_user_push_notification_jobs.
    Device tokens are resolved at worker time to respect current push_token /
    push_enabled state and to avoid storing tokens in astor_jobs.
    """
    body = str((payload or {}).get("body") or "").strip()
    title = str((payload or {}).get("title") or "Emlis").strip() or "Emlis"
    if not body:
        return {"status": "skipped_empty_body", "user_id": str(user_id or "").strip()}

    mode = str((payload or {}).get("recipient_mode") or "user_ids").strip() or "user_ids"
    data_payload = (payload or {}).get("data") if isinstance((payload or {}).get("data"), dict) else {}

    if (payload or {}).get("event_type") == "myweb_report_ready" or data_payload.get("type") == "myweb_report":
        return {"status": "skipped_retired_emotion_report"}

    follow_request = FOLLOW_REQUEST_NOTIFICATION in (payload.get("event_type"), data_payload.get("type"))
    if follow_request:
        from api_self_structure import _get_follow_request_by_id, _is_already_registered

        try:
            requester = canonical_user_id(user_id)
            recipient = canonical_user_id(data_payload.get("user_id"))
            request_id = canonical_user_id(data_payload.get("request_id"))
        except ValueError:
            return {"status": "skipped_invalid_follow_request_notification"}
        if (requester == recipient or mode != "user_ids" or payload.get("recipient_user_ids") != [recipient]
                or payload.get("exclude_user_ids") or payload.get("actor_user_id") != requester
                or payload.get("event_type") != FOLLOW_REQUEST_NOTIFICATION or title != "Emlis"
                or body != FOLLOW_REQUEST_NOTIFICATION_BODY
                or data_payload != follow_request_notification_data(recipient, request_id)):
            return {"status": "skipped_invalid_follow_request_notification"}
        request = await _get_follow_request_by_id(request_id)
        if (not request or request.get("id") != request_id or request.get("requester_user_id") != requester
                or request.get("target_user_id") != recipient or await _is_already_registered(requester, recipient)):
            return {"status": "skipped_stale_follow_request_notification"}

    notices = {
        "theme": "「わたしを知る問い」で新しいテーマの問いを受け取れます",
        "record": "「わたしを知る問い」に新しいふりかえりの問いが届きました",
    }
    notice_lane = next((lane for lane in notices if f"deep_insight_{lane}_ready" in
                        (payload.get("event_type"), data_payload.get("type"))), None)
    if notice_lane:
        from uuid import UUID
        event = f"deep_insight_{notice_lane}_ready"
        owner = str(user_id or "").strip()
        question_id = str(data_payload.get("question_id") or "")
        try:
            valid = (str(UUID(owner)) == owner and str(UUID(question_id)) == question_id
                     and mode == "user_ids" and payload.get("recipient_user_ids") == [owner]
                     and not payload.get("exclude_user_ids") and payload.get("actor_user_id") == owner
                     and payload.get("event_type") == event
                     and title == "Emlis" and body == notices[notice_lane]
                     and data_payload == {"type": event, "target": "deep_insight",
                                          "user_id": owner, "question_id": question_id})
        except (ValueError, TypeError, AttributeError):
            valid = False
        if not valid:
            return {"status": f"skipped_invalid_deep_insight_{notice_lane}_notification"}
        if not await _notification_consent(owner):
            return {"status": "skipped_health_consent"}

    map_event = ((payload or {}).get('event_type') == 'watashi_map_updated'
            or data_payload.get('type') == 'watashi_map_updated')
    if map_event:
        from uuid import UUID
        uid = str(user_id or '').strip()
        rid = str(data_payload.get('report_id') or '')
        try:
            expected_version = 'artifact:' + UUID(rid).hex + '@1'
            valid = (str(UUID(uid)) == uid and str(UUID(rid)) == rid
                and mode == 'user_ids' and payload.get('recipient_user_ids') == [uid]
                and payload.get('actor_user_id') == uid
                and payload.get('event_type') == 'watashi_map_updated'
                and title == 'Emlis' and body == 'わたしマップが更新されました'
                and data_payload.get('user_id') == uid
                and data_payload.get('type') == 'watashi_map_updated'
                and data_payload.get('target') == 'watashi_map'
                and data_payload.get('version_key') == expected_version)
        except (ValueError, TypeError, AttributeError):
            valid = False
        if not valid:
            return {'status': 'skipped_invalid_map_notification'}
        if not await _notification_consent(uid):
            return {'status': 'skipped_health_consent'}
        from analysis_cumulative_service import read_maps, watashi_map_plan_allowed
        # The existing metadata RPC enforces the owner's current source guard
        # without returning the analysis body or any evidence. Read failures
        # propagate so the durable push job can retry instead of sending stale.
        current = await read_maps(uid, limit=1, metadata_only=True)
        if not watashi_map_plan_allowed(current['subscription_tier']):
            return {'status': 'skipped_map_notification_plan'}
        if not current['items'] or current['items'][0]['id'] != rid:
            return {'status': 'skipped_stale_map_notification'}

    managed_emotion = payload.get("event_type") == "emotion_log"
    actor_user_id = str(payload.get("actor_user_id") or "").strip() if managed_emotion else ""
    if managed_emotion and (mode != "user_ids" or not actor_user_id or actor_user_id != str(user_id).strip()):
        return {"status": "skipped_invalid_emotion_notification"}
    if managed_emotion and not await _notification_consent(actor_user_id):
        return {"status": "skipped_health_consent"}
    routed_emotion = data_payload == {"type": "emotion_log", "target": "emotion_log"}
    if (data_payload.get("type") == "emotion_log" and not managed_emotion) or (
            managed_emotion and data_payload and not routed_emotion
    ):
        return {"status": "skipped_invalid_emotion_notification"}

    tokens: List[str] = []
    emotion_targets: Dict[str, str] = {}
    recipient_count = 0
    if follow_request:
        # Read the current preference and token together. A failed preference
        # read must retry instead of falling back to a token-only read.
        profile = await sb_get("/rest/v1/profiles", params={
            "select": "id,push_token,push_enabled", "id": f"eq.{recipient}", "limit": "1",
        }, timeout=5.0)
        if profile.status_code != 200:
            raise RuntimeError(f"follow_request_push_profile_unavailable:{profile.status_code}")
        rows = profile.json()
        if type(rows) is not list or len(rows) > 1:
            raise RuntimeError("follow_request_push_profile_invalid")
        if rows:
            row = rows[0]
            if (type(row) is not dict or row.get("id") != recipient or "push_enabled" not in row
                    or (row["push_enabled"] is not None and type(row["push_enabled"]) is not bool)):
                raise RuntimeError("follow_request_push_profile_invalid")
            token = row.get("push_token")
            if row["push_enabled"] is not False and isinstance(token, str) and token.strip():
                tokens = [token.strip()]
        recipient_count = 1
    elif notice_lane:
        # Claim and read the exact compatible token together. The normal
        # profile token reader could see a different installation's token.
        readiness = await _deep_insight_worker_rpc(
            f"deep_insight_{notice_lane}_notification_can_send",
            {"p_user_id": owner, "p_question_id": question_id}, "eligible", bool)
        if not readiness["eligible"]:
            if notice_lane == "theme" and "defer_until" in readiness:
                next_due = datetime.fromisoformat(readiness["defer_until"].replace("Z", "+00:00"))
                if next_due.tzinfo is None:
                    raise RuntimeError("deep_insight_theme_notification_time_invalid")
                return {"status": "deferred_deep_insight_theme_notification", "run_after": next_due.isoformat()}
            return {"status": f"skipped_stale_deep_insight_{notice_lane}_notification"}
        token = readiness.get("token")
        if not isinstance(token, str) or not token.strip():
            raise RuntimeError("deep_insight_worker_storage_response_invalid")
        tokens = [token.strip()]
        recipient_count = 1
    elif mode == "tokens":
        raw_tokens = (payload or {}).get("tokens") or []
        token_values = raw_tokens if isinstance(raw_tokens, list) else []
        seen = set()
        for raw in token_values:
            tok = str(raw or "").strip()
            if tok and tok not in seen:
                seen.add(tok)
                tokens.append(tok)
        recipient_count = len(tokens)
    else:
        raw_recipient_ids = (payload or {}).get("recipient_user_ids") or []
        raw_exclude_ids = (payload or {}).get("exclude_user_ids") or []
        recipient_values = raw_recipient_ids if isinstance(raw_recipient_ids, list) else []
        exclude_values = raw_exclude_ids if isinstance(raw_exclude_ids, list) else []
        recipient_ids: List[str] = []
        seen_users = set()
        for raw in recipient_values:
            uid = str(raw or "").strip()
            if uid and uid not in seen_users:
                seen_users.add(uid)
                recipient_ids.append(uid)

        exclude_ids: List[str] = []
        seen_exclude = set()
        for raw in exclude_values:
            uid = str(raw or "").strip()
            if uid and uid not in seen_exclude:
                seen_exclude.add(uid)
                exclude_ids.append(uid)

        if exclude_ids:
            excluded_set = set(exclude_ids)
            recipient_ids = [uid for uid in recipient_ids if uid not in excluded_set]

        recipient_count = len(recipient_ids)
        if not recipient_ids:
            return {"status": "skipped_no_recipient", "user_id": str(user_id or "").strip()}

        if managed_emotion:
            recipient_ids = await _filter_current_emotion_recipients(
                viewer_user_ids=recipient_ids, owner_user_id=actor_user_id,
            )
            recipient_ids = [uid for uid in recipient_ids if await _notification_consent(uid)]
            recipient_count = len(recipient_ids)
            if not recipient_ids:
                return {"status": "skipped_no_recipient", "user_id": str(user_id or "").strip()}
            emotion_targets = await _resolve_emotion_log_push_targets(recipient_ids)
            tokens = list(emotion_targets)
        else:
            token_map = await _fetch_push_tokens_for_users(recipient_ids)
            exclude_token_map = await _fetch_push_tokens_for_users(exclude_ids) if exclude_ids else {}
            exclude_tokens = {str(t or "").strip() for t in exclude_token_map.values() if str(t or "").strip()}
            seen_tokens = set()
            for raw_token in (token_map or {}).values():
                tok = str(raw_token or "").strip()
                if not tok or tok in seen_tokens or tok in exclude_tokens:
                    continue
                seen_tokens.add(tok)
                tokens.append(tok)

    if not tokens:
        return {
            "status": "skipped_no_token",
            "user_id": str(user_id or "").strip(),
            "recipient_count": recipient_count,
            "event_type": str((payload or {}).get("event_type") or ""),
        }

    try:
        if managed_emotion:
            skipped = 0
            async def consented_send(*, tokens, title, body, data):
                nonlocal skipped
                if not await _notification_consent(actor_user_id, data.get("user_id")):
                    skipped += 1
                    return {"status": "skipped_health_consent"}
                return await _send_fcm_push(tokens=tokens, title=title, body=body, data=data)
            send_res = await _send_emotion_log_push(
                targets=emotion_targets, title=title, body=body, send=consented_send,
            )
            if skipped == len(emotion_targets):
                return {"status": "skipped_health_consent"}
        else:
            if (map_event or notice_lane) and not await _notification_consent(str(user_id)):
                return {"status": "skipped_health_consent"}
            if follow_request or map_event:
                # These two jobs have one validated recipient. For follow requests
                # the job owner is the sender, not the recipient.
                if not await _push_preference_allows(data_payload["user_id"], payload["event_type"]):
                    return {"status": "skipped_push_disabled"}
            send_res = await _send_fcm_push(tokens=tokens, title=title, body=body, data=data_payload)
    except Exception:
        if notice_lane:
            raise RuntimeError("deep_insight_notification_delivery_unavailable") from None
        raise
    send_status = str((send_res or {}).get("status") or "failed")
    if send_status != "sent":
        if notice_lane:
            raise RuntimeError("deep_insight_notification_delivery_unavailable")
        failure = native_fcm.FcmFailure((send_res or {}).get("reason") or send_status)
        if failure.reason == "unregistered" and len(tokens) == 1:
            token = tokens[0]
            # Only authenticated recipient routes bind a specific profile.
            recipient_id = emotion_targets.get(token) if managed_emotion else (
                data_payload["user_id"] if follow_request or map_event else None
            )
            if recipient_id:
                await native_fcm.retire(recipient_id, token)
        raise failure
    return {
        "status": "sent",
        "user_id": str(user_id or "").strip(),
        "recipient_count": recipient_count,
        "token_count": len(tokens),
        "event_type": str((payload or {}).get("event_type") or ""),
        "chunk_index": (payload or {}).get("chunk_index"),
        "chunk_count": (payload or {}).get("chunk_count"),
        "fcm_result": send_res,
    }


async def _run_deep_insight_record_assessment(claimed):
    from uuid import UUID

    from api_deep_insight import assess_deep_insight_records

    try:
        owner = str(UUID(claimed.user_id))
    except (ValueError, TypeError, AttributeError):
        owner = None
    payload = claimed.payload
    guard = payload.get("source_guard") if isinstance(payload, dict) else None
    valid = (owner is not None and owner == claimed.user_id
        and claimed.job_key == f"deep_insight_records_assessment:{owner}"
        and isinstance(guard, str) and re.fullmatch(r"analysis-db-cumulative-v1:[0-9a-f]{64}", guard)
        and set(payload) == {"source_guard"})
    status, retry = "skipped_invalid", False
    if valid:
        if claimed.attempts > claimed.max_attempts:
            status, retry = "retry_exhausted", True
        else:
            try:
                status = await assess_deep_insight_records(owner, guard)
            except Exception:
                status, retry = "unavailable", True
    try:
        result = await _deep_insight_worker_rpc("deep_insight_record_assessment_settle", {
            "p_job_key": claimed.job_key,
            "p_worker_id": claimed.worker_id,
            "p_started_at": claimed.started_at,
            "p_updated_at": claimed.updated_at,
            "p_retry": retry,
        }, "settled", bool)
    except Exception:
        # Stale-job recovery can reclaim this lease after an unknown write.
        return "settlement_unavailable"
    return status if result["settled"] else "claim_changed"


# Keep the completed planning step and accepted leaves between ordinary retries on this worker.
_map_history_retries = {}
_map_history_retry_limit = 4
_map_history_retry_ttl_seconds = 1200


def _map_failure_label(exc):
    """A queue-only marker. Never persist the cause, provider text or input."""
    from analysis_model_source import MapAcquisitionFailure
    if (isinstance(exc, HTTPException) and exc.status_code == 503
            and exc.detail == 'analysis_model_source_unavailable'
            and type(exc.__context__) is MapAcquisitionFailure):
        return f'503: analysis_model_source_unavailable {exc.__context__.diagnostic}'
    return str(exc)


async def _run_map_job(claimed, handler, **kwargs):
    key = claimed.job_type, claimed.job_key, claimed.user_id
    previous = _map_history_retries.pop(key, None)
    history = MapHistoryProgress()
    if previous is not None:
        next_attempt, payload, saved, expiry = previous
        expiry.cancel()
        if claimed.attempts == next_attempt and claimed.payload == payload:
            history = saved
    try:
        store = partial(map_history_checkpoint, claimed)
        restore = claimed.attempts > 1 or claimed.last_error == MAP_MODEL_PROVIDER_BUSY
        with map_job_progress(partial(renew_map_job_progress, claimed),
                              partial(check_map_job_owner, claimed), history=history,
                              restore=store if restore else None, save=store):
            return await handler(user_id=claimed.user_id, **kwargs)
    except HTTPException as exc:
        next_attempt = claimed.attempts if isinstance(exc, AnalysisMapProviderBusy) else claimed.attempts + 1
        if (history.can_resume and next_attempt <= claimed.max_attempts
                and (exc.status_code, exc.detail) in ((429, 'analysis_model_rate_limited'),
                    (503, 'analysis_model_source_unavailable'), (504, 'analysis_model_source_timeout'))):
            if len(_map_history_retries) == _map_history_retry_limit:
                _, _, _, expiry = _map_history_retries.pop(next(iter(_map_history_retries)))
                expiry.cancel()
            expiry = asyncio.get_running_loop().call_later(_map_history_retry_ttl_seconds,
                _map_history_retries.pop, key, None)
            _map_history_retries[key] = next_attempt, claimed.payload, history, expiry
        raise


async def _worker_loop(*, initial_owner, post_save_loop=None) -> None:
    from initial_worker import supervise

    stop_event = asyncio.Event()

    def _request_stop(*_args):  # type: ignore
        try:
            stop_event.set()
        except Exception:
            pass

    try:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, _request_stop)
            except NotImplementedError:
                # Some environments may not support add_signal_handler (e.g., Windows)
                signal.signal(sig, lambda *_: _request_stop())
    except Exception:
        pass

    await supervise(initial_owner, stop_event, _aggregate_loop, post_save_loop=post_save_loop)


async def _aggregate_loop(stop_event) -> None:
    from initial_worker import wait_or_stop

    hostname = ""
    try:
        hostname = socket.gethostname()
    except Exception:
        hostname = "host"
    worker_id = (os.getenv("ASTOR_WORKER_ID") or "").strip() or f"astor-worker-{hostname}-{os.getpid()}"
    poll_interval = max(0.1, _env_float("ASTOR_WORKER_POLL_INTERVAL_SECONDS", 1.0))
    job_types = _resolve_worker_job_types()

    maintenance_interval = max(5.0, _env_float("ASTOR_WORKER_MAINTENANCE_INTERVAL_SECONDS", 60.0))
    stale_running_seconds = max(0, _env_int("ASTOR_WORKER_STALE_RUNNING_SECONDS", 900))
    stale_requeue_limit = max(1, _env_int("ASTOR_WORKER_STALE_REQUEUE_LIMIT", 25))
    queue_stats_enabled = _env_bool("ASTOR_WORKER_QUEUE_STATS_LOG_ENABLED", True)

    logger = logging.getLogger("astor_worker")
    logger.info(
        "ASTOR worker started. worker_id=%s profile=%s job_types=%s poll=%.2fs maintenance=%.1fs stale_after=%ss",
        worker_id,
        (os.getenv("ASTOR_WORKER_PROFILE") or "all"),
        job_types,
        poll_interval,
        maintenance_interval,
        stale_running_seconds,
    )

    consecutive_poll_errors = 0
    last_maintenance_at = 0.0

    while not stop_event.is_set():
        now_mono = time.monotonic()
        if (now_mono - last_maintenance_at) >= maintenance_interval:
            last_maintenance_at = now_mono
            await _run_worker_maintenance(
                logger=logger,
                worker_id=worker_id,
                job_types=job_types,
                stale_running_seconds=stale_running_seconds,
                stale_requeue_limit=stale_requeue_limit,
                stats_enabled=queue_stats_enabled,
            )

        if stop_event.is_set():
            break
        try:
            job = await fetch_next_queued_job(job_types=job_types)
        except Exception as exc:
            consecutive_poll_errors += 1
            await _sleep_after_worker_poll_error(
                stop_event=stop_event,
                logger=logger,
                stage="fetch_next_queued_job",
                worker_id=worker_id,
                poll_interval=poll_interval,
                consecutive_errors=consecutive_poll_errors,
                exc=exc,
            )
            continue

        if not job:
            consecutive_poll_errors = 0
            await wait_or_stop(stop_event, max(0.1, poll_interval))
            continue

        if stop_event.is_set():
            break
        try:
            claimed = await claim_job(job_key=job.job_key, worker_id=worker_id, attempts=job.attempts, candidate=job)
            consecutive_poll_errors = 0
        except Exception as exc:
            consecutive_poll_errors += 1
            await _sleep_after_worker_poll_error(
                stop_event=stop_event,
                logger=logger,
                stage="claim_job",
                worker_id=worker_id,
                poll_interval=poll_interval,
                consecutive_errors=consecutive_poll_errors,
                exc=exc,
            )
            continue

        if not claimed:
            # someone else claimed; try again
            await asyncio.sleep(0)
            continue

        # Only a MAP claimant may settle its running generation.
        map_claim = claimed if claimed.job_type in MAP_JOB_TYPES else None
        settlement_claim = claimed if map_claim is not None or claimed.job_type in PUSH_JOB_TYPES else None
        dispatch = native_dispatch_for(claimed)
        # Multi-user jobs cannot use one person's grant as authority for others.
        from health_consent_guard import bind_owner, reset_owner, require_consent, ConsentRequired
        consent_scope = _consent_job_scope(claimed)
        consent_token = None
        # Process claimed job
        try:
            if consent_scope == "multi":
                raise ConsentRequired()
            if consent_scope == "personal":
                consent_token = bind_owner(claimed.user_id, version=claimed.health_consent_version,
                                           revision=claimed.health_consent_revision)
                await require_consent()
            if claimed.job_type == "myprofile_latest_refresh_v1":
                shortfall = []
                res = await _run_map_job(
                    claimed, refresh_myprofile_latest_report,
                    trigger=(claimed.payload or {}).get("trigger") or "worker",
                    force=bool((claimed.payload or {}).get("force", False)),
                    _on_shortfall=(shortfall.append if claimed.job_key == 'myprofile_latest_refresh:' + claimed.user_id
                                   else None),
                )

                status = str((res or {}).get("status") or "")
                if status == "skipped_locked":
                    # Another generator is running; retry shortly.
                    await requeue(job_key=claimed.job_key, worker_id=worker_id, claim=claimed, error="locked", delay_seconds=10)
                else:
                    done = await mark_done_if_unchanged(
                        job_key=claimed.job_key,
                        worker_id=worker_id,
                        expected_updated_at=claimed.updated_at, claim=claimed,
                        **({'map_shortfall_guard': shortfall[0]} if shortfall else {}),
                    )
                    if not done:
                        # The job was updated while running; queue it again for a fresh run.
                        await requeue(
                            job_key=claimed.job_key,
                            worker_id=worker_id,
                            error="updated_while_running", claim=claimed,
                            delay_seconds=1,
                        )
                logger.info("job done. key=%s type=%s user=%s res=%s", claimed.job_key, claimed.job_type, claimed.user_id, res)
            elif claimed.job_type == DEEP_INSIGHT_RECORD_ASSESSMENT_JOB:
                status = await _run_deep_insight_record_assessment(claimed)
                logger.info("DeepInsight record assessment %s", status)
            elif claimed.job_type == "analyze_self_structure_standard_v1":
                analysis_res = await _run_map_job(
                    claimed, _handle_analyze_self_structure_standard_v1,
                    payload=(claimed.payload or {}),
                )
                done = await mark_done_if_unchanged(
                    job_key=claimed.job_key,
                    worker_id=worker_id,
                    expected_updated_at=claimed.updated_at, claim=claimed,
                )
                if not done:
                    await requeue(
                        job_key=claimed.job_key,
                        worker_id=worker_id,
                        error="updated_while_running", claim=claimed,
                        delay_seconds=1,
                    )
                else:
                    try:
                        scope = str((analysis_res or {}).get("scope") or (claimed.payload or {}).get("scope") or SNAPSHOT_SCOPE_DEFAULT).strip() or SNAPSHOT_SCOPE_DEFAULT
                        src_hash = str((analysis_res or {}).get("source_hash") or (claimed.payload or {}).get("source_hash") or "").strip()
                        if scope == SNAPSHOT_SCOPE_DEFAULT and src_hash:
                            await enqueue_job(
                                job_key=f"analysis_self_structure_deep:{claimed.user_id}:{scope}:{src_hash}",
                                job_type="analyze_self_structure_deep_v1",
                                user_id=claimed.user_id,
                                payload={
                                    "trigger": "analyze_self_structure_standard_v1",
                                    "requested_at": (claimed.payload or {}).get("requested_at"),
                                    "scope": scope,
                                    "source_hash": src_hash,
                                },
                                priority=17,
                            )
                    except Exception as exc:
                        logger.error("Self structure deep enqueue after standard failed: %s", exc)
                logger.info(
                    "job done. key=%s type=%s user=%s res=%s",
                    claimed.job_key,
                    claimed.job_type,
                    claimed.user_id,
                    analysis_res,
                )
            elif claimed.job_type == "analyze_self_structure_deep_v1":
                analysis_res = await _run_map_job(
                    claimed, _handle_analyze_self_structure_deep_v1,
                    payload=(claimed.payload or {}),
                )
                done = await mark_done_if_unchanged(
                    job_key=claimed.job_key,
                    worker_id=worker_id,
                    expected_updated_at=claimed.updated_at, claim=claimed,
                )
                if not done:
                    await requeue(
                        job_key=claimed.job_key,
                        worker_id=worker_id,
                        error="updated_while_running", claim=claimed,
                        delay_seconds=1,
                    )
                else:
                    try:
                        scope = str((analysis_res or {}).get("scope") or (claimed.payload or {}).get("scope") or SNAPSHOT_SCOPE_DEFAULT).strip() or SNAPSHOT_SCOPE_DEFAULT
                        src_hash = str((analysis_res or {}).get("source_hash") or (claimed.payload or {}).get("source_hash") or "").strip()
                        if scope == SNAPSHOT_SCOPE_DEFAULT and src_hash:
                            await enqueue_job(
                                job_key=f"myprofile_latest_refresh:{claimed.user_id}:{scope}:{src_hash}",
                                job_type="myprofile_latest_refresh_v1",
                                user_id=claimed.user_id,
                                payload={
                                    "trigger": "analyze_self_structure_deep_v1",
                                    "requested_at": (claimed.payload or {}).get("requested_at"),
                                    "scope": scope,
                                    "source_hash": src_hash,
                                    "force": True,
                                },
                                priority=14,
                            )
                    except Exception as exc:
                        logger.error("MyProfile latest enqueue after deep self structure failed: %s", exc)
                logger.info(
                    "job done. key=%s type=%s user=%s res=%s",
                    claimed.job_key,
                    claimed.job_type,
                    claimed.user_id,
                    analysis_res,
                )
            elif claimed.job_type == "refresh_account_status_v1":
                account_status_res = await _handle_refresh_account_status_v1(
                    user_id=claimed.user_id,
                    payload=(claimed.payload or {}),
                )
                done = await mark_done_if_unchanged(
                    job_key=claimed.job_key,
                    worker_id=worker_id,
                    expected_updated_at=claimed.updated_at,
                )
                if not done:
                    await requeue(
                        job_key=claimed.job_key,
                        worker_id=worker_id,
                        error="updated_while_running",
                        delay_seconds=1,
                    )
                else:
                    try:
                        summary_id = str((account_status_res or {}).get("summary_id") or "").strip()
                        target_user_id = str((account_status_res or {}).get("target_user_id") or (claimed.payload or {}).get("target_user_id") or claimed.user_id or "").strip()
                        summary_status = str((account_status_res or {}).get("summary_status") or "").strip().lower()
                        if summary_id and target_user_id and summary_status != ACCOUNT_STATUS_STATUS_READY:
                            await enqueue_job(
                                job_key=f"inspect_account_status:{target_user_id}:{summary_id}",
                                job_type="inspect_account_status_v1",
                                user_id=target_user_id,
                                payload={
                                    "summary_id": summary_id,
                                    "target_user_id": target_user_id,
                                    "source_hash": (account_status_res or {}).get("source_hash"),
                                    "trigger": "refresh_account_status_v1",
                                    "requested_at": (claimed.payload or {}).get("requested_at"),
                                },
                                priority=24,
                            )
                    except Exception as exc:
                        logger.error("Account status inspect enqueue failed: %s", exc)
                logger.info(
                    "job done. key=%s type=%s user=%s res=%s",
                    claimed.job_key,
                    claimed.job_type,
                    claimed.user_id,
                    account_status_res,
                )
            elif claimed.job_type == "inspect_account_status_v1":
                insp_res = await _handle_inspect_account_status_v1(
                    user_id=claimed.user_id,
                    payload=(claimed.payload or {}),
                )
                done = await mark_done_if_unchanged(
                    job_key=claimed.job_key,
                    worker_id=worker_id,
                    expected_updated_at=claimed.updated_at,
                )
                if not done:
                    await requeue(
                        job_key=claimed.job_key,
                        worker_id=worker_id,
                        error="updated_while_running",
                        delay_seconds=1,
                    )
                logger.info(
                    "job done. key=%s type=%s user=%s res=%s",
                    claimed.job_key,
                    claimed.job_type,
                    claimed.user_id,
                    insp_res,
                )
            elif claimed.job_type == "refresh_friend_feed_v1":
                friend_feed_res = await _handle_refresh_friend_feed_v1(
                    user_id=claimed.user_id,
                    payload=(claimed.payload or {}),
                )
                done = await mark_done_if_unchanged(
                    job_key=claimed.job_key,
                    worker_id=worker_id,
                    expected_updated_at=claimed.updated_at,
                )
                if not done:
                    await requeue(
                        job_key=claimed.job_key,
                        worker_id=worker_id,
                        error="updated_while_running",
                        delay_seconds=1,
                    )
                else:
                    try:
                        summary_id = str((friend_feed_res or {}).get("summary_id") or "").strip()
                        viewer_user_id = str((friend_feed_res or {}).get("viewer_user_id") or (claimed.payload or {}).get("viewer_user_id") or claimed.user_id or "").strip()
                        summary_status = str((friend_feed_res or {}).get("summary_status") or "").strip().lower()
                        if summary_id and viewer_user_id and summary_status != FRIEND_FEED_STATUS_READY:
                            await enqueue_job(
                                job_key=f"inspect_friend_feed:{viewer_user_id}:{summary_id}",
                                job_type="inspect_friend_feed_v1",
                                user_id=viewer_user_id,
                                payload={
                                    "summary_id": summary_id,
                                    "viewer_user_id": viewer_user_id,
                                    "source_hash": (friend_feed_res or {}).get("source_hash"),
                                    "trigger": "refresh_friend_feed_v1",
                                    "requested_at": (claimed.payload or {}).get("requested_at"),
                                },
                                priority=24,
                            )
                    except Exception as exc:
                        logger.error("Friend feed inspect enqueue failed: %s", exc)
                logger.info(
                    "job done. key=%s type=%s user=%s res=%s",
                    claimed.job_key,
                    claimed.job_type,
                    claimed.user_id,
                    friend_feed_res,
                )
            elif claimed.job_type == "inspect_friend_feed_v1":
                insp_res = await _handle_inspect_friend_feed_v1(
                    user_id=claimed.user_id,
                    payload=(claimed.payload or {}),
                )
                done = await mark_done_if_unchanged(
                    job_key=claimed.job_key,
                    worker_id=worker_id,
                    expected_updated_at=claimed.updated_at,
                )
                if not done:
                    await requeue(
                        job_key=claimed.job_key,
                        worker_id=worker_id,
                        error="updated_while_running",
                        delay_seconds=1,
                    )
                logger.info(
                    "job done. key=%s type=%s user=%s res=%s",
                    claimed.job_key,
                    claimed.job_type,
                    claimed.user_id,
                    insp_res,
                )
            elif claimed.job_type in RETIRED_BACKGROUND_JOBS:
                done = await mark_done_if_unchanged(
                    job_key=claimed.job_key,
                    worker_id=worker_id,
                    expected_updated_at=claimed.updated_at,
                )
                if not done:
                    await requeue(
                        job_key=claimed.job_key,
                        worker_id=worker_id,
                        error="updated_while_running",
                        delay_seconds=1,
                    )
                else:
                    logger.info("Retired job settled. type=%s", claimed.job_type)

            elif claimed.job_type == WEB_PUSH_JOB_TYPE:
                result = await deliver_web_push_job(claimed.user_id, claimed.payload or {})
                if result.get("status") == "unconfirmed" or claimed.last_error == WEB_UNCONFIRMED:
                    # A retry for a different device must not turn the whole
                    # event into a success. Never replay an unconfirmed claim.
                    try:
                        if result.get("retry") and claimed.attempts < claimed.max_attempts:
                            delay = min(120, 5 * (2 ** max(0, claimed.attempts - 1)))
                            await requeue(job_key=claimed.job_key, worker_id=worker_id, claim=claimed,
                                          error=WEB_UNCONFIRMED, delay_seconds=delay)
                        else:
                            await mark_failed(job_key=claimed.job_key, worker_id=worker_id,
                                              error=WEB_UNCONFIRMED, claim=claimed)
                    except Exception:
                        logger.warning("Web notification settlement unconfirmed")
                    continue
                done = await mark_done_if_unchanged(
                    job_key=claimed.job_key,
                    worker_id=worker_id,
                    expected_updated_at=claimed.updated_at,
                    claim=claimed,
                )
                if not done:
                    await requeue(
                        job_key=claimed.job_key,
                        worker_id=worker_id,
                        error="updated_while_running",
                        delay_seconds=1,
                        claim=claimed,
                    )
                logger.info("Web Push job settled. result=%s", result)

            elif claimed.job_type == "send_fcm_push_v1":
                if claimed.job_key.startswith("fcm_push:emotion_log_once:"):
                    from emotion_notification import settle_once
                    await settle_once(claimed, worker_id, _handle_send_fcm_push_v1,
                                      mark_done_if_unchanged, mark_failed)
                    continue
                if dispatch is not None:
                    push_res = await dispatch.deliver(_handle_send_fcm_push_v1)
                else:
                    push_res = await _handle_send_fcm_push_v1(
                        user_id=claimed.user_id,
                        payload=(claimed.payload or {}),
                    )
                if push_res["status"] == "deferred_deep_insight_theme_notification":
                    # A plan downgrade delayed eligibility. Keep this same
                    # durable job and leave the send retry budget untouched.
                    response = await sb_patch(
                        f"/rest/v1/{JOBS_TABLE}",
                        params={"job_key": "eq." + claimed.job_key, "status": "eq.running",
                                "worker_id": "eq." + worker_id, "updated_at": "eq." + claimed.updated_at},
                        json={"status": "queued", "worker_id": None, "run_after": push_res["run_after"],
                              "attempts": max(0, claimed.attempts - 1),
                              "updated_at": datetime.now(timezone.utc).isoformat()},
                        timeout=5.0,
                    )
                    if response.status_code not in (200, 204):
                        raise RuntimeError("deep_insight_theme_notification_defer_failed")
                    continue
                done = await mark_done_if_unchanged(
                    job_key=claimed.job_key,
                    worker_id=worker_id,
                    expected_updated_at=claimed.updated_at,
                    claim=claimed,
                )
                if not done and dispatch is not None and dispatch.may_have_sent:
                    raise MapJobClaimUnavailable(NATIVE_UNCONFIRMED)
                if not done:
                    await requeue(
                        job_key=claimed.job_key,
                        worker_id=worker_id,
                        error="updated_while_running",
                        delay_seconds=1,
                        claim=claimed,
                    )
                logger.info(
                    "job done. key=%s type=%s user=%s res=%s",
                    claimed.job_key,
                    claimed.job_type,
                    claimed.user_id,
                    push_res,
                )

            else:
                await mark_failed(job_key=claimed.job_key, worker_id=worker_id, error=f"Unknown job_type: {claimed.job_type}")
                logger.warning("unknown job_type. key=%s type=%s", claimed.job_key, claimed.job_type)
        except ConsentRequired:
            # Definite denial settles this revision rather than retrying it.
            # A concurrent replacement still goes through its own fresh check.
            try:
                await mark_consent_denied(claimed, worker_id=worker_id)
            except Exception:
                logger.warning('Consent-denied job settlement unavailable; awaiting recovery')
        except MapJobClaimChanged:
            # An enqueue on this still-owned generation needs another pass. A
            # replacement worker has a different lease and must not be touched.
            try:
                await requeue(job_key=claimed.job_key, worker_id=worker_id, claim=map_claim,
                              error='map_claim_changed', delay_seconds=1)
            except Exception:
                logger.warning('MAP claimant could not confirm requeue; awaiting stale recovery')
        except MapJobClaimUnavailable:
            # An unconfirmed write must not reopen a delivery or generation that already settled.
            logger.warning('Job acknowledgement unavailable; awaiting stale recovery. type=%s', claimed.job_type)
        except AnalysisMapContentUnavailable as exc:
            try:
                await mark_failed(job_key=claimed.job_key, worker_id=worker_id, error=str(exc), claim=map_claim)
            except Exception:
                logger.warning('MAP claimant could not confirm content failure; awaiting stale recovery')
            else:
                logger.info('MAP analysis unavailable. key=%s type=%s', claimed.job_key, claimed.job_type)
        except Exception as exc:
            if dispatch is not None and dispatch.reserving:
                # The stale scanner can retry a claim without a marker. It
                # quarantines a marker whose acknowledgement was lost.
                logger.warning("Native dispatch reservation not confirmed")
                continue
            if dispatch is not None and dispatch.may_have_sent:
                try:
                    await mark_failed(job_key=claimed.job_key, worker_id=worker_id,
                                      error=NATIVE_UNCONFIRMED, claim=claimed)
                except Exception:
                    logger.warning("Native notification settlement unconfirmed")
                continue
            # Retry with backoff, then fail
            try:
                attempts = int(claimed.attempts or 0)
                max_attempts = int(claimed.max_attempts or 0) or 8
                model_limited = map_claim is not None and isinstance(exc, HTTPException) and (
                    exc.status_code == 429 and exc.detail == 'analysis_model_rate_limited')
                if model_limited and isinstance(exc, AnalysisMapProviderBusy):
                    provider_delay = int((exc.headers or {}).get('Retry-After') or 0)
                    await requeue(job_key=claimed.job_key, worker_id=worker_id, claim=map_claim,
                                  error=MAP_MODEL_PROVIDER_BUSY, delay_seconds=max(provider_delay, 5) + randrange(4))
                    logger.info('MAP waiting for provider capacity. type=%s', claimed.job_type)
                    continue
                last_error = exc.detail if model_limited else (
                    _map_failure_label(exc) if map_claim is not None else str(exc))
                fcm_failure = isinstance(exc, native_fcm.FcmFailure) and claimed.job_type == "send_fcm_push_v1"
                if dispatch is not None and not fcm_failure:
                    last_error = "native_notification_not_sent"
                elif claimed.job_type == WEB_PUSH_JOB_TYPE and claimed.last_error == WEB_UNCONFIRMED:
                    last_error = WEB_UNCONFIRMED
                if (attempts >= max_attempts and not model_limited) or (fcm_failure and exc.terminal):
                    try:
                        if claimed.job_type == "inspect_account_status_v1":
                            summary_id = str(((claimed.payload or {}).get("summary_id")) or "").strip()
                            if summary_id:
                                await fail_account_status_summary(
                                    summary_id,
                                    str(exc),
                                    flags={
                                        "job_type": "inspect_account_status_v1",
                                        "phase": "worker_exception",
                                    },
                                )
                        elif claimed.job_type == "inspect_friend_feed_v1":
                            summary_id = str(((claimed.payload or {}).get("summary_id")) or "").strip()
                            if summary_id:
                                await fail_friend_feed_summary(
                                    summary_id,
                                    str(exc),
                                    flags={
                                        "job_type": "inspect_friend_feed_v1",
                                        "phase": "worker_exception",
                                    },
                                )
                    except Exception:
                        pass
                    await mark_failed(job_key=claimed.job_key, worker_id=worker_id, error=last_error, claim=settlement_claim)
                else:
                    # simple backoff: 5s, 10s, 20s, 40s... capped
                    delay = min(120, max(5, 5 * (2 ** max(0, attempts - 1))))
                    if fcm_failure and exc.reason in {"quota", "rate_limited"}:
                        delay = max(delay, 60)
                    if model_limited:
                        provider_delay = int((exc.headers or {}).get('Retry-After') or 0)
                        delay = max(provider_delay, min(300, 30 * (2 ** max(0, attempts - 1))))
                    await requeue(job_key=claimed.job_key, worker_id=worker_id, error=last_error, delay_seconds=delay,
                                  claim=settlement_claim)
            except Exception:
                if settlement_claim is not None:
                    logger.warning('Claimant could not confirm settlement; awaiting stale recovery. type=%s', claimed.job_type)
            if claimed.job_type == "send_fcm_push_v1":
                logger.warning("Native notification attempt failed")
            else:
                logger.exception("job failed. key=%s type=%s err=%s", claimed.job_key, claimed.job_type, exc)
        finally:
            if consent_token is not None:
                reset_owner(consent_token)

    logger.info("ASTOR worker stopping.")


def main() -> None:
    from emlis_cloud_transport import start_worker
    start_worker(_worker_loop)


if __name__ == "__main__":
    main()
