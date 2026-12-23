"""One DB claim stream with a bounded number of outstanding initial replies."""
import os
import time
from emlis_cloud_events import metric
import asyncio
import logging
from uuid import UUID


async def _claim(owner, *, stop_event=None):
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
    fields = {"user_id", "input_id", "lease_token", "expected_attempt_id", "consent_version", "consent_revision"}
    if type(assignment) is not dict or set(assignment) != fields:
        return "invalid"
    version, revision = assignment['consent_version'], assignment['consent_revision']
    if type(version) is not str or not version or type(revision) is not int or revision < 1:
        return "invalid"
    for key, value in assignment.items():
        if key in ('consent_version', 'consent_revision'):
            continue
        if key == "expected_attempt_id" and value is None:
            continue
        try:
            if not isinstance(value, str) or not UUID(value).int:
                return "invalid"
        except ValueError:
            return "invalid"
    return assignment


async def process_one(owner, *, stop_event=None):
    assignment = await _claim(owner, stop_event=stop_event)
    return await _finish(owner, assignment) if isinstance(assignment, dict) else assignment


async def _finish(owner, assignment):
    started = time.perf_counter()
    event = "deferred"
    from health_consent_guard import bind_owner, reset_owner, require_consent
    token = bind_owner(assignment['user_id'], version=assignment['consent_version'], revision=assignment['consent_revision'])
    try:
        # A source call checks again immediately before every transmission.
        await require_consent()
        outcome = await _run(owner, assignment)
        if outcome in ("question", "complete", "no_call"):
            event = outcome
        return outcome
    finally:
        reset_owner(token)
        metric(event, elapsed_ms=(time.perf_counter() - started) * 1000)


async def _run(owner, assignment):
    args = {k: v for k, v in assignment.items() if k not in ('consent_version', 'consent_revision')}
    result = await owner.run_initial_job(**args)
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


class _InitialLoad:
    """Only one integer, local to a single poller and its event loop."""
    __slots__ = ("running",)

    def __init__(self):
        self.running = 0


async def _counted_finish(owner, assignment, load):
    from cocolon_meaning_experience_engine.natural_reply import _initial_load

    token = _initial_load.set(load)
    load.running += 1
    try:
        return await _finish(owner, assignment)
    finally:
        load.running -= 1
        _initial_load.reset(token)


async def poll_initial(owner, stop_event, *, limit=1):
    """One claim stream, no prefetch. Test the opt-in cap before enabling."""
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("invalid initial concurrency")
    active = set()
    load = (_InitialLoad() if limit > 1 and os.getenv("EMLIS_FREE_INITIAL_PAIR_OPT_IN") == "true" else None)
    backoff = 1
    try:
        while not stop_event.is_set():
            if len(active) == limit:
                await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
            failed = False
            for task in tuple(active):
                if task.done():
                    active.remove(task)
                    try:
                        outcome = task.result()
                    except Exception:
                        outcome = "unknown"
                    failed |= outcome not in ("complete", "question", "no_call")
            if stop_event.is_set():
                break
            assignment = "unknown"
            if not failed:
                try:
                    assignment = await _claim(owner, stop_event=stop_event)
                except Exception:
                    pass
            if stop_event.is_set():
                break
            if isinstance(assignment, dict):
                job = (_counted_finish(owner, assignment, load) if load is not None
                       else _finish(owner, assignment))
                active.add(asyncio.create_task(job))
                await asyncio.sleep(0)
            elif assignment in ("idle", "paused"):
                backoff = 1
                await wait_or_stop(stop_event, 1 if assignment == "idle" else 10)
            else:
                logging.getLogger("initial_worker").warning(
                    "Initial processing deferred. Next poll in %ds", backoff)
                await wait_or_stop(stop_event, backoff)
                backoff = min(30, backoff * 2)
        if active:
            await asyncio.gather(*active, return_exceptions=True)
    finally:
        for task in active:
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)


async def supervise(owner, stop_event, aggregate_loop, *, post_save_loop=None, grace_seconds=7, limit=None):
    """Share SIGTERM across independent async loops and allow cooperative drain."""
    if limit is None:
        value = os.environ.get("EMLIS_INITIAL_CONCURRENCY", "1")
        if value not in {str(i) for i in range(1, 21)}:
            raise ValueError("Invalid concurrency setting")
        limit = int(value)
    if owner is None:
        raise ValueError("Missing initial worker dependency")
    if stop_event.is_set():
        return
    workers = (asyncio.create_task(poll_initial(owner, stop_event, limit=limit)),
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
