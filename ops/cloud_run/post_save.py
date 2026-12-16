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


async def process_effect(rpc, stop_event, *, notify=None, aggregate=None, ingest=None):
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
    kind = task["p_kind"]
    # Explicit callbacks model the earlier non-transactional implementation
    # in comparison tests. They may not opt a claim into automatic recovery.
    transactional = (kind == "notify" and notify is None) or (kind == "ingest" and ingest is None)
    payload = await rpc("emlis_effect_begin_atomic" if transactional else "emlis_effect_begin", task)
    if (type(payload) is not dict or not _id(payload.get("user_id"))
            or not payload.get("created_at")):
        return "inspect"
    # No lease was released on lost acknowledgement. DB rules own recovery.
    if stop_event.is_set():
        return "stopping"
    try:
        if transactional and kind == "ingest":
            from pattern_effects import process_pattern
            return await process_pattern(rpc, task, payload)
        if transactional and kind == "notify":
            from emotion_notification import queue_notification
            outcome = await queue_notification(rpc, task, payload)
            if outcome in ("queued", "skipped"):
                return outcome  # The DB already closed the lease in the same transaction.
            if outcome != "retry":
                return "uncertain"
        elif kind in AGGREGATES:
            if aggregate is None:
                from aggregate_effects import queue_aggregate as aggregate
            outcome = await aggregate(task["p_input_id"], kind, task["p_token"], payload["user_id"])
            if outcome == "queued":
                return outcome  # This RPC atomically closes the work with the queue insert.
            if outcome != "skipped":
                return "uncertain"  # The DB, never the client, determines if a retry is safe.
        elif kind == "notify":
            outcome = await notify(owner_user_id=payload["user_id"], input_id=task["p_input_id"],
                                   emotion_details=payload["emotion_details"], created_at=payload["created_at"])
            if outcome not in ("queued", "skipped", "inspect", "retry"):
                outcome = "inspect"
        else:
            outcome = await ingest(**payload)
            if outcome != "processed":
                outcome = "inspect"
    except Exception:
        if transactional or kind in AGGREGATES:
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
