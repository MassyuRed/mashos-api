"""Rehearse the isolated adapter using synthetic transports and real SQL.

PGlite serializes queries even when two candidate readers overlap. That models
the interleaving, not simultaneous PostgreSQL connections or provider delivery.
"""
import asyncio
import json
import multiprocessing
import os
from pathlib import Path
import runpy
import sys
from uuid import uuid4

import pytest

from test_recovery_model import model, rows
from test_tokyo_schedule_flow import DAY, SCOPES, reply

ROOT = Path(__file__).resolve().parents[1]
CRON = os.getenv("EMLIS_CRON_CONTEXTS")
ADAPTER = runpy.run_path(str(ROOT / "schedule_once.py"))
Schedule = ADAPTER["Schedule"]
Review = ADAPTER["ReviewRequired"]
QUERY = "select recovery_model.schedule_step($1,$2,$3,$4,$5) as state"


@pytest.fixture(scope="module")
def db(model):
    sql = Path(__file__).with_name("schedule_once.sql").read_text()
    model.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
    model.proc.stdin.flush()
    assert "code" not in json.loads(model.proc.stdout.readline())
    return model


def step(db, *args):
    return db.query(QUERY, args, "service_role", error_message=True)["rows"][0]["state"]


def test_recover_before_start_but_fence_old_attempt(db):
    unit = (str(uuid4()), "bundle", DAY)
    old, new = str(uuid4()), str(uuid4())
    assert step(db, *unit, old, "prepare") == "prepared"
    assert step(db, *unit, new, "prepare") == "prepared"
    assert step(db, *unit, old, "start") == "review"
    assert step(db, *unit, new, "start") == "started"
    assert step(db, *unit, new, "start") == "review"
    assert step(db, *unit, old, "finish") == "review"
    assert step(db, *unit, old, "prepare") == "review"
    assert step(db, *unit, new, "finish") == "done"
    assert step(db, *unit, old, "prepare") == "duplicate"


def test_only_service_can_claim(db):
    for role in ("anon", "authenticated"):
        args = (str(uuid4()), "bundle", DAY, str(uuid4()), "prepare")
        assert db.query(QUERY, args, role)["code"] == "42501"
    assert db.query("delete from recovery_model.schedule_receipts", [], "service_role")["code"] == "42501"


def test_uncertain_send_is_held_across_adapter_restart(db):
    calls = []

    async def rpc(*args):
        return step(db, *args)

    async def lost(**kw):
        calls.append(True)
        raise TimeoutError

    async def run():
        who = str(uuid4())
        bundle = dict(user_id=who, distribution_key=DAY)
        args = dict(**bundle, dry_run=False, bundle_rows=[bundle])
        with pytest.raises(TimeoutError):
            await Schedule(rpc).bundle(lost, **args)
        with pytest.raises(Review):
            await Schedule(rpc).bundle(lost, **args)
        assert len(calls) == 1
        assert rows(db, "select state from recovery_model.schedule_receipts where owner_id=$1",
                    who) == [{"state": "started"}]

    asyncio.run(run())


async def _daily(app, schedule, uid):
    import astor_job_queue as queue
    inserts, previous = [], {}

    async def active(*args, **kwargs):
        return reply([{"user_id": uid}])

    async def patch(path, *, params, **kwargs):
        key = params["job_key"].removeprefix("eq.")
        assert key not in previous, "reopening a prior reservation"
        return reply([])

    async def insert(path, *, params, json, **kwargs):
        scope = json["payload"]["scope"]
        inserts.append(scope)
        previous[json["job_key"]] = "queued"
        return reply([])

    def install(adapter, initial):
        async def enqueue(**job):
            if initial and job["payload"]["scope"] == SCOPES[1]:
                raise RuntimeError("stopped before queue invocation")
            return await adapter.snapshot(queue.enqueue_job, **job)
        app.enqueue_job = enqueue

    queue.ensure_supabase_config = lambda: None
    queue.sb_patch, queue.sb_post = patch, insert
    app._sb_get = active
    install(schedule, True)
    before = await app._run_rollover_once()
    assert [e["scope"] for e in before["errors"]] == [SCOPES[1]]
    assert inserts == [SCOPES[0], SCOPES[2]]
    done = "snapshot_generate_v1:" + uid + ":" + SCOPES[0]
    previous[done] = "done"
    install(Schedule(schedule.step), False)
    assert not (await app._run_rollover_once())["errors"]
    assert inserts == [SCOPES[0], SCOPES[2], SCOPES[1]] and previous[done] == "done"
    return False, {"new_reservations": len(inserts)}


async def _push(app, schedule, uid, parallel):
    import api_cron_distribution as push
    import report_distribution_push_store as store
    import report_distribution_settings_store as settings
    sends, receipts = [], []
    gate = asyncio.Event()
    readers = 0

    async def read(*args, **kwargs):
        nonlocal readers
        readers += 1
        if parallel:
            if readers == 2:
                gate.set()
            await asyncio.wait_for(gate.wait(), 5)
        return reply([dict(user_id=uid, distribution_key=DAY, report_family="fixture_eligible",
                           created_at="2026-10-31T15:01:00Z")])

    async def preferences(*args, **kwargs):
        return reply([dict(user_id=uid, notification_enabled=True,
                           timezone_name="Asia/Tokyo", delivery_time_local="08:00")])

    async def tokens(users):
        assert users == [uid]
        return {uid: "test-device"}

    async def send(**kwargs):
        sends.append(True)
        return {"status": "sent"}

    async def receipt(path, *, json, **kw):
        receipts.append(json["payload_json"]["send_status"])
        return reply([json])

    async def mark(*args, **kw):
        if not parallel:
            raise TimeoutError("receipt committed but pending rows not closed")
        return reply([])

    settings.ensure_supabase_config = store.ensure_supabase_config = lambda: None
    settings.sb_get, store.sb_get = preferences, read
    store.sb_post, store.sb_patch = receipt, mark
    push._fetch_push_tokens_for_users, push._send_fcm_push = tokens, send
    original = push._send_report_distribution_bundle_push

    async def guarded(**request):
        return await Schedule(schedule.step).bundle(original, **request)

    push._send_report_distribution_bundle_push = guarded
    body = app.ReportDistributionPushBatchRequest(limit=300, now_iso=DAY+"T08:00:00+09:00", dry_run=False)

    async def tick():
        return await app.run_report_distribution_push_once(body=body)

    results = await asyncio.gather(tick(), tick()) if parallel else [await tick(), await tick()]
    assert readers == 2 and receipts == ["sent"] and len(sends) == 1
    assert sum(r.sent for r in results) == int(parallel)
    assert sum(r.errors for r in results) == 2 - int(parallel)
    return False, {"mock_sends": len(sends)}


def _child(pipe, root, mode, uid):
    sys.path.insert(0, str(ROOT))
    import cron_candidate as candidate
    import cron_entry as runner
    role = "daily" if mode == "daily" else "push"

    async def rpc(*args):
        pipe.send(args)
        return pipe.recv()

    def load():
        candidate._push = lambda _: None
        return candidate._isolated(role, Path(root) / role, "ok")

    async def check(app):
        if role == "daily":
            return await _daily(app, Schedule(rpc), uid)
        return await _push(app, Schedule(rpc), uid, mode == "parallel")

    runner._daily = runner._push = check
    raise SystemExit(runner.entry([role], load_fixture=load))


@pytest.mark.parametrize("mode", ["daily", "receipt_gap", "parallel"])
def test_staged_schedule(db, mode):
    if not CRON:
        pytest.skip("EMLIS_CRON_CONTEXTS required")
    uid = str(uuid4())
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    proc = ctx.Process(target=_child, args=(child, CRON, mode, uid))
    proc.start()
    child.close()
    try:
        with parent:
            while parent.poll(45):
                try:
                    args = parent.recv()
                except EOFError:
                    break
                assert len(args) == 5 and args[0] == uid
                parent.send(step(db, *args))
            else:
                pytest.fail("schedule child stalled")
        proc.join(10)
        assert proc.exitcode == 0
    finally:
        if proc.is_alive():
            proc.kill()
            proc.join()
    actual = rows(db, "select unit,state from recovery_model.schedule_receipts where owner_id=$1", uid)
    expected = {s.split(":")[0] for s in SCOPES} if mode == "daily" else {"bundle"}
    assert {r["unit"] for r in actual} == expected and all(r["state"] == "done" for r in actual)
