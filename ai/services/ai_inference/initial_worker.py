"""Isolated worker candidate. Both services must be supplied by the test harness."""
import asyncio
import logging
from uuid import UUID


async def process_one(owner, *, stop_event=None):
    """Run one claimed job. Never fall back to an unscoped write or blind retry."""
    from emlis_thread_config import application_mode
    from cocolon_meaning_experience_engine.natural_reply import PROFILE

    if (application_mode() != "active" or not owner.enforce_application_policy
            or not owner.paid_question_policy or owner.response_profile != PROFILE
            or not callable(owner.natural_reply_source)):
        return "paused"
    if stop_event is not None and stop_event.is_set():
        return "stopping"
    from emlis_cloud_transport import take
    assignment = await take(owner.store)
    # A claim may have committed while the signal was in flight. Leave its
    # lease intact for DB recovery. Never release or replay a guessed result.
    if stop_event is not None and stop_event.is_set():
        return "stopping"
    if assignment is None:
        return "idle"
    fields = {"user_id", "input_id", "lease_token", "expected_attempt_id"}
    if type(assignment) is not dict or set(assignment) != fields:
        return "invalid"
    for key, value in assignment.items():
        if key == "expected_attempt_id" and value is None:
            continue
        try:
            if not isinstance(value, str) or not UUID(value).int:
                return "invalid"
        except ValueError:
            return "invalid"
    result = await owner.run_initial_job(**assignment)
    # No IDs, text, tokens or provider errors in worker output.
    if result.get("state") == "AWAITING_ANSWER":
        return "question"
    if result.get("state") == "COMPLETED" and result.get("current_observation"):
        return "complete"
    if (result.get("state") == "COMPLETED" and result.get("body_state") == "UNAVAILABLE"
            and result.get("failure_code") in {"safe_state_answer_owner_required",
                                                "separate_safety_owner_required"}
            and result.get("can_retry") is False):
        return "no_call"
    return "inspect"


async def wait_or_stop(stop_event, delay):
    if delay == 0:
        # Yield even if both the claim and the service returned immediately.
        await asyncio.sleep(0)
        return
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=delay)
    except asyncio.TimeoutError:
        pass


async def poll_initial(owner, stop_event):
    """One claim at a time. Recovery decisions always belong to the next DB take."""
    backoff = 1
    while not stop_event.is_set():
        try:
            outcome = await process_one(owner, stop_event=stop_event)
        except Exception:
            outcome = "unknown"
        if stop_event.is_set():
            return
        if outcome in ("idle", "paused", "complete", "question", "no_call"):
            backoff = 1
            delay = {"idle": 1, "paused": 10}.get(outcome, 0)
        else:
            delay = backoff
            backoff = min(30, 2 * backoff)
            logging.getLogger("initial_worker").warning(
                "Initial processing deferred. Next poll in %ds", delay)
        await wait_or_stop(stop_event, delay)


async def supervise(owner, stop_event, aggregate_loop, *, post_save_loop=None, grace_seconds=7):
    """Share SIGTERM across independent async loops and allow cooperative drain."""
    if owner is None:
        raise ValueError("Missing initial worker dependency")
    if stop_event.is_set():
        return
    workers = (asyncio.create_task(poll_initial(owner, stop_event)),
               asyncio.create_task(aggregate_loop(stop_event)))
    if post_save_loop is not None:
        workers += (asyncio.create_task(post_save_loop(stop_event)),)
    stop = asyncio.create_task(stop_event.wait())
    tasks = (*workers, stop)
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        unexpected = not stop_event.is_set()
        stop_event.set()
        _, pending = await asyncio.wait(workers, timeout=grace_seconds)
    finally:
        stop_event.set()
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    # Never forward a raw task exception or label a forced cancellation clean.
    if unexpected or pending or any(t.cancelled() or t.exception() is not None for t in workers):
        raise RuntimeError("Worker stopped with unfinished or uncertain work")
