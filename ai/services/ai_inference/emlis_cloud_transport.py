"""PostgREST adapters for the Cloud Run initial-reply candidate."""
from functools import lru_cache
import os
from uuid import uuid4

import httpx


async def save_with_initial(payload, receipt):
    from fastapi import HTTPException
    from initial_submission import make_proof
    from supabase_client import sb_post_rpc

    record = dict(payload)
    identity = {"p_user_id": record.pop("user_id"), "p_input_id": str(uuid4()),
                "p_submission_id": None, "p_fingerprint": None}
    if "key" in receipt:
        identity.update(make_proof(payload, receipt))
    record["notify_followers"] = receipt["notify"]
    for read in (False, True):
        try:
            response = await sb_post_rpc("emlis_cloud_save", {
                **identity, "p_record": None if read else record, "p_read_only": read,
            }, timeout=5.0)
            if response.status_code != 200:
                continue
            result = response.json()
        except (httpx.HTTPError, ValueError, TimeoutError, OSError):
            continue
        if type(result) is not dict:
            continue
        if result.get("conflict") is True:
            raise HTTPException(409, "Submission unavailable")
        row = result.get("inserted")
        if (type(row) is dict and row.get("user_id") == identity["p_user_id"]
                and row.get("id") and row.get("created_at")
                and type(result.get("queued")) is bool and type(result.get("first_request")) is bool
                and result["first_request"] == (row["id"] == identity["p_input_id"])
                and (result["first_request"] or identity["p_submission_id"])):
            receipt["first_request"] = result["first_request"]
            return row, result["queued"]
    # The write may have completed. This code never issues a second INSERT.
    raise HTTPException(502, "Input save could not be confirmed")


@lru_cache(maxsize=1)
def _worker_id(pid):
    # The PID is only a process-local cache key. Forks need fresh identities.
    return str(uuid4())


async def take(store, *, effect=False):
    from emlis_thread_store import ThreadStoreError

    identity = {"p_worker_id": _worker_id(os.getpid()), "p_request_id": str(uuid4())}
    for recover in (False, True, True):
        try:
            name = "emlis_cloud_take_effect" if effect else "emlis_cloud_take"
            return await store._rpc(name, {**identity, "p_recover": recover})
        except ThreadStoreError as exc:
            if exc.code != "save_result_unknown":
                raise
    raise ThreadStoreError("assignment_unknown")


def start_worker(run):
    import asyncio
    from emlis_thread_config import application_mode
    from emlis_thread_factory import application_thread_service
    from cocolon_meaning_experience_engine.natural_reply import PROFILE

    owner = application_thread_service()
    if (application_mode() != "active" or not callable(owner.natural_reply_source)
            or owner.response_profile != PROFILE or not owner.enforce_application_policy
            or not owner.paid_question_policy):
        raise RuntimeError("Cloud worker missing active reply configuration")
    async def followups(stop_event):
        await poll_effects(owner.store, stop_event)
    from emlis_cloud_events import metric
    metric("ready")
    try:
        asyncio.run(run(initial_owner=owner, post_save_loop=followups))
    finally:
        metric("stopping")


async def process_effect(store, stop_event):
    if stop_event.is_set():
        return "stopping"
    task = await take(store, effect=True)
    if task is None:
        return "idle"
    if stop_event.is_set():
        return "stopping"
    from health_consent_guard import bind_owner, reset_owner, require_consent
    consent_token = bind_owner(task.get("owner_id"), version=task.get("consent_version"), revision=task.get("consent_revision"))
    try:
        if task.get("material", {}).get("user_id") != task.get("owner_id"):
            raise ValueError("effect owner mismatch")
        await require_consent()
        return await _process_effect_task(store, task)
    finally:
        reset_owner(consent_token)


async def _process_effect_task(store, task):
    material = task["material"]
    kind, uid, token = task["p_kind"], task["p_input_id"], task["p_token"]
    identity = {"p_input_id": uid, "p_token": token}
    if kind == "ingest":
        from pattern_effects import process_pattern

        async def bound(name, args):
            route = {"emlis_pattern_snapshot": "emlis_cloud_pattern_snapshot",
                     "emlis_pattern_commit": "emlis_cloud_pattern_commit"}
            return await store._rpc(route[name], args)

        return await process_pattern(bound, {**identity, "p_kind": kind}, material)
    if kind == "notify":
        import api_emotion_submit as api
        import astor_emotion_log_feed_enqueue as feed

        if (not feed.ASTOR_WORKER_QUEUE_ENABLED or not feed.ASTOR_EMOTION_LOG_FEED_ENQUEUE_ENABLED
                or api.FRIEND_EMOTION_FEED_TABLE != "friend_emotion_feed"
                or api.EMOTION_NOTIFICATION_SETTINGS_READ_TABLE != "emotion_notification_settings"
                or (api.FCM_PUSH_ENABLED and not api.FCM_PUSH_QUEUE_ENABLED)):
            return "uncertain"
        viewers = await store._rpc("emlis_cloud_notify", {**identity, "p_push": api.FCM_PUSH_ENABLED})
        if not isinstance(viewers, list):
            return "uncertain"
        if viewers:
            try:
                await api._invalidate_emotion_log_receiver_caches(viewers)
            except Exception:
                pass  # The notification transaction is complete.
        return "queued" if viewers else "skipped"
    if kind == "ranking":
        # Retired effects are settled without creating ranking work.
        confirmed = await store._rpc("emlis_cloud_skip_aggregate", {**identity, "p_kind": kind})
        return "skipped" if confirmed is True else "uncertain"
    if kind not in ("map", "snapshot", "account", "global"):
        return "uncertain"

    from aggregate_effects import queue_aggregate

    status = await queue_aggregate(uid, kind, token, material["user_id"])
    if status == "skipped":
        confirmed = await store._rpc("emlis_cloud_skip_aggregate", {**identity, "p_kind": kind})
        if confirmed is not True:
            return "uncertain"
    return status


async def poll_effects(store, stop_event):
    import logging
    from initial_worker import wait_or_stop

    delay = 1
    while not stop_event.is_set():
        try:
            status = await process_effect(store, stop_event)
            if status != "uncertain":
                from emlis_cloud_events import pulse
                pulse()
        except Exception:
            status = "uncertain"
        if status == "uncertain":
            logging.getLogger("emlis_delivery").warning("Follow-up operation unconfirmed")
            await wait_or_stop(stop_event, delay)
            delay = min(30, delay * 2)
        else:
            delay = 1
            await wait_or_stop(stop_event, 1 if status == "idle" else 0)
