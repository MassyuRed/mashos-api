"""Post-save dispatcher for the offline worker. No automatic direct dispatch on startup."""
import asyncio
import logging
from uuid import UUID

AGGREGATES = frozenset({"map", "snapshot", "ranking", "account", "global"})


def _id(value):
    try:
        return str(UUID(str(value))) == value and UUID(value).int != 0
    except (ValueError, TypeError, AttributeError):
        return False


async def _ingest(*, user_id, created_at, emotion_details, avg_strength, memo, is_secret):
    from api_emotion_submit import astor_engine, AstorEmotionPayload, AstorRequest, AstorMode
    request = AstorRequest(mode=AstorMode.EMOTION_INGEST, emotion=AstorEmotionPayload(
        user_id=user_id, created_at=created_at, emotions=emotion_details,
        emotion_strength_avg=avg_strength if avg_strength is not None else 0.0,
        memo=memo, is_secret=is_secret))
    result = await asyncio.to_thread(astor_engine.handle, request)
    return "processed" if result.meta.get("status") == "processed" else "inspect"


async def process_effect(rpc, stop_event, *, notify=None, aggregate=None, ingest=_ingest):
    """Acknowledge once. Never send again from a Python exception handler."""
    if stop_event.is_set():
        return "stopping"
    task = await rpc("emlis_effect_take", {})
    if task is None:
        return "idle"
    if (type(task) is not dict or set(task) != {"p_input_id", "p_kind", "p_token"}
            or not _id(task["p_input_id"]) or not _id(task["p_token"])
            or task["p_kind"] not in AGGREGATES | {"notify", "ingest"}):
        return "inspect"
    if stop_event.is_set():
        return "stopping"
    payload = await rpc("emlis_effect_begin", task)
    if (type(payload) is not dict or not _id(payload.get("user_id"))
            or not payload.get("created_at")):
        return "inspect"
    kind = task["p_kind"]
    # No lease was released on lost acknowledgement. DB rules own recovery.
    if stop_event.is_set():
        return "stopping"
    try:
        if kind in AGGREGATES:
            if aggregate is None:
                from aggregate_effects import queue_aggregate as aggregate
            outcome = await aggregate(task["p_input_id"], kind, task["p_token"], payload["user_id"])
            if outcome == "queued":
                return outcome  # This RPC atomically closes the work with the queue insert.
            if outcome != "skipped":
                return "uncertain"  # The DB, never the client, determines if a retry is safe.
        elif kind == "notify":
            if notify is None:
                from emotion_notification import notify
            outcome = await notify(owner_user_id=payload["user_id"], input_id=task["p_input_id"],
                                   emotion_details=payload["emotion_details"], created_at=payload["created_at"])
            if outcome not in ("queued", "skipped", "inspect", "retry"):
                outcome = "inspect"
        else:
            outcome = await ingest(**payload)
            if outcome != "processed":
                outcome = "inspect"
    except Exception:
        if kind in AGGREGATES:
            return "uncertain"
        outcome = "inspect"
    saved = await rpc("emlis_effect_finish", {**task, "p_outcome": outcome})
    return outcome if saved is True else "uncertain"


async def poll(rpc, stop_event):
    from initial_worker import wait_or_stop
    delay = 1
    while not stop_event.is_set():
        try:
            result = await process_effect(rpc, stop_event)
        except Exception:
            result = "uncertain"
        if stop_event.is_set():
            break
        if result in ("inspect", "uncertain"):
            logging.getLogger("post_save").warning("Post-save outcome requires reconciliation")
            await wait_or_stop(stop_event, delay)
            delay = min(30, delay * 2)
        else:
            delay = 1
            await wait_or_stop(stop_event, 1 if result == "idle" else 0)
