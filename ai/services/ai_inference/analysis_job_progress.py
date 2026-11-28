"""Bind verified MAP progress to the claiming worker's task, if there is one."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field


class MapJobClaimChanged(Exception):
    """The claim or the queued input revision no longer matches."""


class MapJobClaimUnavailable(Exception):
    """The storage acknowledgement is missing or cannot be verified."""


_callbacks = ContextVar('analysis_map_job_callbacks', default=None)


@dataclass(eq=False)
class MapHistoryProgress:
    """Completed leaves from one job, held in the worker until a retry."""

    source: object = field(default=None, repr=False)
    source_identity: tuple[str, str] | None = None
    snapshot_scope: tuple[str, str, str] | None = None
    period_end: str | None = None
    responses: dict = field(default_factory=dict, repr=False)


@contextmanager
def map_job_progress(progress, check, *, history=None):
    token = _callbacks.set((progress, check, history))
    try:
        yield
    finally:
        _callbacks.reset(token)


def resume_map_history_snapshot(source, snapshot):
    """Reuse the admitted history's original upper bound on a valid retry."""
    callbacks = _callbacks.get()
    if callbacks is None or callbacks[2] is None:
        return snapshot
    history = callbacks[2]
    scope = snapshot['guard'], snapshot['tier'], snapshot['period_start']
    if history.responses and history.source is source and history.snapshot_scope == scope:
        # The source snapshot is fresh. Its moving analysis period, unlike the
        # read time used for source validation, forms part of the receipt identity.
        return dict(snapshot, period_end=history.period_end)
    history.responses.clear()
    history.snapshot_scope, history.period_end = scope, snapshot['period_end']
    return snapshot


def map_history_responses(source, parent):
    callbacks = _callbacks.get()
    if callbacks is None or callbacks[2] is None:
        return None
    history = callbacks[2]
    identity = parent.source_guard, parent.request_ref
    if history.source is not source or history.source_identity != identity:
        history.responses.clear()
        history.source, history.source_identity = source, identity
    return history.responses


async def checkpoint_v24_phase():
    callbacks = _callbacks.get()
    if callbacks is not None:
        await callbacks[0]()


async def check_map_job_owner():
    callbacks = _callbacks.get()
    if callbacks is not None:
        await callbacks[1]()
