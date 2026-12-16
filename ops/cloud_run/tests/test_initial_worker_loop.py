"""Offline exercise of the candidate, including the pinned ASTOR poll and signal code."""
import __future__
import ast
import asyncio
import logging
from pathlib import Path
import runpy
import signal
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

OPS = Path(__file__).resolve().parents[1]
PRIVATE = "synthetic_private_timeout_73973"


def lease():
    return dict(user_id=str(uuid4()), input_id=str(uuid4()), lease_token=str(uuid4()),
                expected_attempt_id=None)


@pytest.fixture
def runtime(monkeypatch):
    module = SimpleNamespace(**runpy.run_path(str(OPS / "initial_worker.py")))
    monkeypatch.setitem(sys.modules, "initial_worker", module)
    monkeypatch.setitem(sys.modules, "emlis_thread_config", SimpleNamespace(application_mode=lambda: "active"))
    monkeypatch.setitem(sys.modules, "cocolon_meaning_experience_engine.natural_reply",
                        SimpleNamespace(PROFILE="test"))
    owner = SimpleNamespace(store=SimpleNamespace(_rpc=AsyncMock(return_value=None)),
                            enforce_application_policy=True, paid_question_policy=True,
                            response_profile="test", natural_reply_source=AsyncMock(),
                            run_initial_job=AsyncMock())
    return module, owner


@pytest.fixture
def worker(runtime, tmp_path):
    stage = runpy.run_path(str(OPS / "stage.py"))
    path = f'{stage["INFERENCE"]}/astor_worker.py'
    source = tmp_path / path
    source.parent.mkdir(parents=True)
    source.write_bytes(stage["git"](OPS.parents[1], "show", f'{stage["SHARED"]}:{path}'))
    stage["apply_candidate"](tmp_path, ["astor_worker.py"], "initial_worker_loop.patch")
    # Only the real control flow is loaded. No queue, cloud or model imports.
    tree = ast.parse(source.read_bytes())
    tree.body = [fn for fn in tree.body if isinstance(fn, (ast.AsyncFunctionDef, ast.FunctionDef))
                 and fn.name in {"main", "_worker_loop", "_aggregate_loop", "_sleep_after_worker_poll_error",
                                 "_worker_poll_backoff_seconds"}]
    ns = dict(asyncio=asyncio, signal=signal, logging=logging,
              socket=SimpleNamespace(gethostname=lambda: "offline"),
              os=SimpleNamespace(getenv=lambda key: None, getpid=lambda: 1),
              time=SimpleNamespace(monotonic=lambda: 100),
              _env_bool=lambda name, default: default, _env_int=lambda name, default: default,
              _env_float=lambda name, default: default, _resolve_worker_job_types=lambda: [],
              _run_worker_maintenance=AsyncMock(), fetch_next_queued_job=AsyncMock(),
              claim_job=AsyncMock())
    exec(compile(tree, str(source), "exec", flags=__future__.annotations.compiler_flag), ns)
    return ns


def test_default_start_is_disabled(worker):
    with pytest.raises(SystemExit) as exc:
        worker["main"]()
    assert exc.value.code == 64
    worker["_run_worker_maintenance"].assert_not_called()


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_both_progress_and_stop_before_next_claim(runtime, worker, sig, monkeypatch):
    _, owner = runtime
    initial_started, aggregate_started, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()
    handlers = {}

    async def initial(**kwargs):
        initial_started.set()
        await aggregate_started.wait()
        finished.set()
        return {"state": "AWAITING_ANSWER"}

    async def fetch(**kwargs):
        await initial_started.wait()
        aggregate_started.set()
        await finished.wait()
        handlers[sig]()
        return SimpleNamespace(job_key=PRIVATE, attempts=1)

    async def exercise():
        monkeypatch.setattr(asyncio.get_running_loop(), "add_signal_handler", handlers.__setitem__)
        await asyncio.wait_for(worker["_worker_loop"](initial_owner=owner), 1)

    owner.store._rpc.side_effect = [lease(), None]
    owner.run_initial_job.side_effect = initial
    worker["fetch_next_queued_job"].side_effect = fetch
    asyncio.run(exercise())
    assert finished.is_set()
    owner.run_initial_job.assert_awaited_once()
    worker["claim_job"].assert_not_called()
    worker["fetch_next_queued_job"].assert_awaited_once()


def test_stop_during_take_leaves_lease_for_db(runtime):
    module, owner = runtime
    stop = asyncio.Event()

    async def take(*args):
        stop.set()
        return lease()

    owner.store._rpc.side_effect = take
    asyncio.run(module.poll_initial(owner, stop))
    owner.store._rpc.assert_awaited_once_with("emlis_initial_take", {})
    owner.run_initial_job.assert_not_called()


def test_backoff_reacquires_without_replaying_or_logging_details(runtime, caplog):
    module, owner = runtime
    stop = asyncio.Event()
    delays = []
    first = lease()

    async def wait(event, delay):
        delays.append(delay)
        if len(delays) == 10:
            event.set()

    module.poll_initial.__globals__["wait_or_stop"] = wait
    owner.store._rpc.side_effect = [first, {"wrong": PRIVATE}, *[TimeoutError(PRIVATE) for _ in range(6)],
                                    None, TimeoutError(PRIVATE)]
    owner.run_initial_job.side_effect = TimeoutError(PRIVATE)
    asyncio.run(module.poll_initial(owner, stop))
    assert delays == [1, 2, 4, 8, 16, 30, 30, 30, 1, 1]
    owner.run_initial_job.assert_awaited_once_with(**first)
    assert owner.store._rpc.await_count == 10
    assert "deferred" in caplog.text and PRIVATE not in caplog.text
    assert all(not v or v not in caplog.text for v in first.values())


def test_aggregate_poll_error_redacted_and_interruptible(worker, caplog):
    stop = asyncio.Event()
    stop.set()
    asyncio.run(asyncio.wait_for(worker["_sleep_after_worker_poll_error"](
        logger=logging.getLogger("astor_worker"), stage=PRIVATE, worker_id=PRIVATE,
        poll_interval=1, consecutive_errors=9, exc=TimeoutError(PRIVATE), stop_event=stop), 1))
    assert "retry_in=30.00s" in caplog.text and PRIVATE not in caplog.text


@pytest.mark.parametrize("case", ["drain", "timeout", "cancel", "aggregate_error"])
def test_shutdown_never_reissues_or_loses_task_errors(runtime, case):
    module, owner = runtime
    stop, started, done = asyncio.Event(), asyncio.Event(), asyncio.Event()
    owner.store._rpc.return_value = lease()

    async def job(**kwargs):
        started.set()
        try:
            await stop.wait()
            if case in ("timeout", "cancel"):
                await asyncio.Event().wait()
            return {"state": "COMPLETED", "current_observation": PRIVATE}
        finally:
            done.set()

    async def aggregate(event):
        await started.wait()
        if case == "aggregate_error":
            raise TimeoutError(PRIVATE)
        if case != "cancel":
            event.set()
        await event.wait()

    async def exercise():
        task = asyncio.create_task(module.supervise(owner, stop, aggregate,
                                                    grace_seconds=0.01 if case == "timeout" else 1))
        await started.wait()
        if case == "cancel":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        elif case == "drain":
            await task
        else:
            with pytest.raises(RuntimeError) as exc:
                await task
            assert PRIVATE not in str(exc.value) and exc.value.__context__ is None
        assert done.is_set() and stop.is_set()

    owner.run_initial_job.side_effect = job
    asyncio.run(asyncio.wait_for(exercise(), 2))
    owner.store._rpc.assert_awaited_once_with("emlis_initial_take", {})
    owner.run_initial_job.assert_awaited_once()
