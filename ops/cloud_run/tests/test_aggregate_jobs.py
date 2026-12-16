"""Atomic per-input aggregation against a disposable, serial PostgreSQL fixture."""
import asyncio
import json
from pathlib import Path
import runpy
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from test_dispatch import seed
from test_recovery_model import model, rows

queue_aggregate = runpy.run_path(str(Path(__file__).resolve().parents[1] / "aggregate_effects.py"))["queue_aggregate"]
KINDS = ("map", "snapshot", "ranking", "account", "global")


@pytest.fixture(scope="module")
def queue(model):
    files = ("atomic_save.sql", "submission_key.sql", "effects.sql", "aggregate_fixture.sql", "aggregate_jobs.sql")
    sql = "\n".join(Path(__file__).with_name(f).read_text() for f in files)
    model.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
    model.proc.stdin.flush()
    result = json.loads(model.proc.stdout.readline())
    assert "code" not in result, result
    return model


def offer(db, job, user, role="service_role", **options):
    opts = {"owner": user, "delay": 20, "observed": True, **options}
    return db.query("select public.emlis_queue_aggregate($1,$2,$3,$4) as ok",
                    [job["p_input_id"], job["p_kind"], job["p_token"], json.dumps(opts)],
                    role, error_message=True)


def begin(db, key, kind):
    job = rows(db, "select public.emlis_effect_take() as job")[0]["job"]
    assert job and job["p_input_id"] == key and job["p_kind"] == kind
    assert rows(db, "select public.emlis_effect_begin($1,$2,$3) as data", key, kind, job["p_token"])[0]["data"]
    return job


def plan(db, user, key, kinds):
    rows(db, "update public.emotions set created_at='2026-12-15 15:00:00' where id=$1", key)
    rows(db, "select recovery_model.plan_effects(e,false) from public.emotions e where id=$1 and user_id=$2",
         key, user)
    # Keep ingest and unrelated steps pending, outside the local clock.
    rows(db, """update recovery_model.effects set available_at=now()+interval '1 day'
        where input_id=$1 and kind<>all($2::text[])""", key, list(kinds))


@pytest.fixture
def case(queue, monkeypatch):
    import analysis_cumulative_service as maps
    import supabase_client

    rows(queue, "truncate public.astor_jobs, recovery_model.effects")
    user, key = seed(queue, "plus")
    monkeypatch.setenv("COCOLON_ANALYSIS_OBSERVED_MODE", "development")
    monkeypatch.setenv("ASTOR_WORKER_QUEUE_ENABLED", "true")
    monkeypatch.setattr(maps, "read_maps", AsyncMock(return_value={"subscription_tier": "plus", "items": []}))

    async def rpc(name, payload, *, timeout):
        assert name == "emlis_queue_aggregate"
        result = offer(queue, payload, user, **payload["p_options"])
        assert "code" not in result, result
        return httpx.Response(200, json=result["rows"][0]["ok"])

    monkeypatch.setattr(supabase_client, "sb_post_rpc", rpc)
    return queue, user, key


def test_only_unfinished_reservations_and_no_replay(case):
    db, user, key = case
    plan(db, user, key, KINDS)
    for kind in KINDS:
        job = begin(db, key, kind)
        if kind == "ranking":
            # Worker stopped before the atomic reservation. Resume this step alone.
            rows(db, "update recovery_model.effects set expires_at=now()-interval '1 minute' "
                     "where input_id=$1 and kind='ranking'", key)
            stale, job = job, begin(db, key, kind)
            assert job["p_token"] != stale["p_token"]
            assert offer(db, stale, user)["rows"] == [{"ok": False}]
        assert asyncio.run(queue_aggregate(key, kind, job["p_token"], user)) == "queued"
        baseline = rows(db, "select * from public.astor_jobs order by job_key")
        # Simulate a lost acknowledgment. No touched timestamps, budget, or new generation.
        assert offer(db, job, user)["rows"] == [{"ok": False}]
        assert rows(db, "select * from public.astor_jobs order by job_key") == baseline
    assert rows(db, "select public.emlis_effect_take() as job") == [{"job": None}]
    keys = {row["job_key"]: row for row in baseline}
    assert set(keys) == {f"myprofile_latest_refresh:{user}", f"snapshot:{user}:global:internal",
                         "ranking_board_refresh_v1:emotions", f"account_status_refresh_v1:{user}",
                         "global_summary_refresh_v1:2026-12-16:Asia_Tokyo"}
    assert keys[f"snapshot:{user}:global:internal"]["payload"]["cumulative_refresh_checked"] is True
    assert all(not ({"memo", "token", "emotion_details", "input_id"} & row["payload"].keys()) for row in baseline)
    assert rows(db, "select kind from recovery_model.effects where state='pending'") == [{"kind": "ingest"}]


@pytest.mark.parametrize("state,error,forced", [
    ("queued","analysis_model_provider_busy",False), ("queued","analysis_model_rate_limited",False),
    ("queued",None,True), ("queued",None,False), ("running",None,False), ("done",None,False)])
def test_map_refresh_keeps_active_worker_and_provider_backoff(case, state, error, forced):
    db, user, key = case
    plan(db, user, key, ["map"])
    job = begin(db, key, "map")
    rows(db, """insert into public.astor_jobs(job_key,job_type,user_id,payload,priority,status,
        last_error,worker_id,attempts,run_after) values ($1,'myprofile_latest_refresh_v1',$2,$3,99,$4,
        $5,'worker',4,now()+interval '1 hour')""", f"myprofile_latest_refresh:{user}", user,
         json.dumps({"force": forced}), state, error)
    old = rows(db, "select * from public.astor_jobs")[0]
    assert offer(db, job, user)["rows"] == [{"ok": True}]
    saved = rows(db, "select * from public.astor_jobs")[0]
    if error or forced:
        assert saved == old
    elif state == "running":
        assert saved["last_error"] == "map_updated_while_running"
        assert all(saved[k] == old[k] for k in ("status", "worker_id", "attempts", "run_after", "payload"))
    else:
        assert saved["status"] == "queued" and saved["attempts"] == (4 if state == "queued" else 0)


def test_wrong_role_changed_source_and_expiry_rollback(case):
    db, user, key = case
    plan(db, user, key, ["account"])
    job = begin(db, key, "account")
    for role in ("anon", "authenticated"):
        assert offer(db, job, user, role)["code"] == "42501"
    assert offer(db, job, str(uuid4()))["rows"] == [{"ok": False}]
    rows(db, "begin")
    try:
        rows(db, "update public.emotions set memo='訂正済み' where id=$1", key)
        assert offer(db, job, user)["rows"] == [{"ok": False}]
    finally:
        rows(db, "rollback")
    # Inject lease expiration exactly between the queue write and its receipt.
    rows(db, """create function recovery_model.expire_for_test() returns trigger language plpgsql as $$
        begin update recovery_model.effects set expires_at=now()-interval '1 second' where kind='account';
        return new; end $$""")
    rows(db, "create trigger expire_for_test after insert on public.astor_jobs "
             "for each row execute function recovery_model.expire_for_test()")
    try:
        assert offer(db, job, user)["message"] == "Aggregate claim expired"
        assert not rows(db, "select * from public.astor_jobs")
    finally:
        rows(db, "drop trigger expire_for_test on public.astor_jobs")
    assert offer(db, job, user)["rows"] == [{"ok": True}]


@pytest.mark.parametrize("reason", ["free", "current", "read_only"])
def test_map_ineligible_or_already_current_does_not_generate(case, monkeypatch, reason):
    import analysis_cumulative_service as maps
    import supabase_client

    db, user, key = case
    plan(db, user, key, ["map"])
    job = begin(db, key, "map")
    if reason == "read_only":
        monkeypatch.setenv("COCOLON_ANALYSIS_OBSERVED_MODE", "read_only")
    else:
        maps.read_maps.return_value = {"subscription_tier": "free" if reason == "free" else "plus",
                                       "items": [{}] if reason == "current" else []}
    post = AsyncMock()
    monkeypatch.setattr(supabase_client, "sb_post_rpc", post)
    assert asyncio.run(queue_aggregate(key, "map", job["p_token"], user)) == "skipped"
    post.assert_not_awaited()
    assert not rows(db, "select job_key from public.astor_jobs")


def test_distinct_inputs_share_ranking_but_old_ack_cannot_requeue_it(case):
    db, first_user, first = case
    plan(db, first_user, first, ["ranking"])
    original = begin(db, first, "ranking")
    assert offer(db, original, first_user)["rows"] == [{"ok": True}]
    rows(db, "update public.astor_jobs set status='running',worker_id='consumer',attempts=3")
    second_user, second = seed(db, "free")
    plan(db, second_user, second, ["ranking"])
    next_job = begin(db, second, "ranking")
    assert offer(db, next_job, second_user)["rows"] == [{"ok": True}]
    assert rows(db, "select status,worker_id,attempts from public.astor_jobs") == [
        {"status": "running", "worker_id": "consumer", "attempts": 3}]
    rows(db, "update public.astor_jobs set status='done'")
    assert offer(db, original, first_user)["rows"] == [{"ok": False}]
    assert rows(db, "select status from public.astor_jobs") == [{"status": "done"}]
    assert len(rows(db, "select * from recovery_model.effects where state='queued'")) == 2


def test_response_lost_after_commit_is_not_replayed(case, monkeypatch):
    import supabase_client

    db, user, key = case
    plan(db, user, key, ["global"])
    job = begin(db, key, "global")
    submit = supabase_client.sb_post_rpc

    async def dropped(*args, **kwargs):
        await submit(*args, **kwargs)
        raise httpx.ReadTimeout("lost acknowledgment")

    call = AsyncMock(side_effect=dropped)
    monkeypatch.setattr(supabase_client, "sb_post_rpc", call)
    with pytest.raises(RuntimeError, match="aggregate_reservation_unconfirmed"):
        asyncio.run(queue_aggregate(key, "global", job["p_token"], user))
    call.assert_awaited_once()
    assert rows(db, "select state from recovery_model.effects where kind='global'") == [{"state": "queued"}]
    assert rows(db, "select public.emlis_effect_take() as job") == [{"job": None}]
