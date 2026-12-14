# -*- coding: utf-8 -*-
"""Coalesce global emotion refreshes without blocking the originating API on failures."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger("astor_ranking_enqueue")


def _env_truthy(name: str, default: str = "true") -> bool:
    value = os.getenv(name, default)
    return str(value).strip().lower() in ("1", "true", "yes", "y", "on")


RANKING_BOARD_REFRESH_JOB_TYPE = "refresh_ranking_board_v1"
RANKING_BOARD_REFRESH_JOB_KEY_PREFIX = "ranking_board_refresh_v1"

ASTOR_WORKER_QUEUE_ENABLED = _env_truthy("ASTOR_WORKER_QUEUE_ENABLED", "false")
ASTOR_RANKING_ENQUEUE_ENABLED = _env_truthy("ASTOR_RANKING_ENQUEUE_ENABLED", "true")

try:
    ASTOR_RANKING_DEBOUNCE_SECONDS = int(
        os.getenv("ASTOR_RANKING_DEBOUNCE_SECONDS", "300") or "300"
    )
except Exception:
    ASTOR_RANKING_DEBOUNCE_SECONDS = 300


async def enqueue_ranking_board_refresh(
    *,
    metric_key: str,
    user_id: str,
    trigger: str,
    requested_at: Optional[str] = None,
    debounce: bool = True,
    debounce_seconds: Optional[int] = None,
    priority: int = 18,
    extra_payload: Optional[Dict[str, Any]] = None,
) -> bool:
    """Enqueue a global emotion aggregate refresh.

    Parameters
    ----------
    metric_key:
        Only ``emotions`` is active. Ignore requests from older producers.
    user_id:
        User who triggered the refresh. This is used for auditability only;
        coalescing is done by metric-specific job_key.
    trigger:
        Source event name, e.g. ``emotion_submit``.
    requested_at:
        ISO timestamp of the originating event.
    debounce:
        Whether to delay the job slightly to absorb bursts.
    debounce_seconds:
        Override debounce duration in seconds.
    priority:
        Job queue priority. Higher runs sooner.
    extra_payload:
        Optional extra payload merged into the job payload.

    Returns
    -------
    bool
        True when enqueue was attempted successfully, False when skipped or failed.
    """
    mk = str(metric_key or "").strip()
    uid = str(user_id or "").strip()
    trig = str(trigger or "").strip()

    if mk != "emotions":
        return False
    if not uid:
        logger.warning("ranking enqueue skipped: empty user_id (metric_key=%s)", mk)
        return False
    if not trig:
        logger.warning(
            "ranking enqueue skipped: empty trigger (metric_key=%s user_id=%s)",
            mk,
            uid,
        )
        return False

    if not ASTOR_WORKER_QUEUE_ENABLED:
        logger.debug(
            "ranking enqueue skipped: ASTOR_WORKER_QUEUE_ENABLED=false (metric_key=%s user_id=%s trigger=%s)",
            mk,
            uid,
            trig,
        )
        return False

    if not ASTOR_RANKING_ENQUEUE_ENABLED:
        logger.debug(
            "ranking enqueue skipped: ASTOR_RANKING_ENQUEUE_ENABLED=false (metric_key=%s user_id=%s trigger=%s)",
            mk,
            uid,
            trig,
        )
        return False

    now_dt = datetime.now(timezone.utc).replace(microsecond=0)
    now_iso = now_dt.isoformat().replace("+00:00", "Z")
    req_at = str(requested_at or now_iso).strip() or now_iso

    payload: Dict[str, Any] = {}
    if isinstance(extra_payload, dict) and extra_payload:
        payload.update(extra_payload)
    payload.update(
        {
            "metric_key": mk,
            "trigger": trig,
            "requested_at": req_at,
            "phase": "rpc_kernel_v1",
        }
    )

    run_after_iso: Optional[str] = None
    if debounce:
        try:
            delay = int(
                debounce_seconds
                if debounce_seconds is not None
                else ASTOR_RANKING_DEBOUNCE_SECONDS
            )
        except Exception:
            delay = ASTOR_RANKING_DEBOUNCE_SECONDS
        delay = max(1, int(delay or ASTOR_RANKING_DEBOUNCE_SECONDS))
        payload["debounce_seconds"] = delay
        run_after_iso = (now_dt + timedelta(seconds=delay)).isoformat().replace(
            "+00:00", "Z"
        )

    try:
        # Local import: keep module light and avoid importing Supabase config on startup.
        from astor_job_queue import enqueue_job

        await enqueue_job(
            job_key=f"{RANKING_BOARD_REFRESH_JOB_KEY_PREFIX}:{mk}",
            job_type=RANKING_BOARD_REFRESH_JOB_TYPE,
            user_id=uid,
            payload=payload,
            priority=int(priority or 18),
            run_after_iso=run_after_iso,
        )
        return True
    except Exception as exc:
        logger.error(
            "ranking enqueue failed (metric_key=%s user_id=%s trigger=%s): %s",
            mk,
            uid,
            trig,
            exc,
        )
        return False


__all__ = [
    "RANKING_BOARD_REFRESH_JOB_TYPE",
    "RANKING_BOARD_REFRESH_JOB_KEY_PREFIX",
    "ASTOR_WORKER_QUEUE_ENABLED",
    "ASTOR_RANKING_ENQUEUE_ENABLED",
    "ASTOR_RANKING_DEBOUNCE_SECONDS",
    "enqueue_ranking_board_refresh",
]
