"""Exercise the current queue writer against a disposable PostgreSQL 17 instance."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import runpy
import sys
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest

from ops.cloud_run.tests.test_claim_race import sessions  # noqa: F401

HERE = Path(__file__).resolve().parent
INFERENCE = HERE.parents[3] / 'ai/services/ai_inference'
START = datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)


def _setup(db):
    # Column types, defaults, nullability, status check and key match the
    # 2026-12-17 catalog. No application rows or external URLs are involved.
    db.execute("""
        create role anon;
        create role authenticated;
        create table public.astor_jobs(
            job_key text primary key, job_type text not null, user_id uuid not null,
            payload jsonb not null default '{}', status text not null default 'queued'
                check (status in ('queued', 'running', 'done', 'failed')),
            priority integer not null default 0, run_after timestamptz not null default now(),
            attempts integer not null default 0, max_attempts integer not null default 8,
            worker_id text, started_at timestamptz, finished_at timestamptz, last_error text,
            created_at timestamptz not null default now(), updated_at timestamptz not null default now()
        );
        alter table public.astor_jobs enable row level security;
        alter role service_role bypassrls;
        grant select, insert, update on public.astor_jobs to service_role;
    """)


def _queue(monkeypatch, conn):
    """Run the real Python enqueue_job. Replace only the PostgREST transport."""
    from psycopg import sql
    from psycopg.types.json import Jsonb

    async def patch(path, *, params, json, **kwargs):
        assert path == "/rest/v1/astor_jobs"
        assert params["job_key"].startswith("eq.")
        status = params["status"]
        assert status in ("eq.running", "eq.queued")
        fields = sql.SQL(", ").join(
            sql.SQL("{}=%s").format(sql.Identifier(k)) for k in json)
        values = [Jsonb(v) if k == "payload" else v for k, v in json.items()]
        rows = conn.execute(sql.SQL(
            "update public.astor_jobs set {} where job_key=%s and status=%s returning job_key"
        ).format(fields), [*values, params["job_key"][3:], status[3:]]).fetchall()
        return SimpleNamespace(status_code=200, json=lambda: [{"job_key": r[0]} for r in rows])

    def unexpected(*args, **kwargs):
        raise AssertionError("unexpected network operation")

    monkeypatch.syspath_prepend(str(INFERENCE))
    monkeypatch.setenv("ASTOR_JOBS_TABLE", "astor_jobs")
    monkeypatch.setitem(sys.modules, "supabase_client", SimpleNamespace(
        sb_patch=patch, sb_get=unexpected, sb_post=unexpected, sb_post_rpc=unexpected,
        ensure_supabase_config=lambda: None))
    return runpy.run_path(str(INFERENCE / "astor_job_queue.py"))["enqueue_job"]


def _row(db, key):
    return db.execute("""select run_after, payload, user_id, status, attempts, max_attempts
                       from public.astor_jobs where job_key=%s""", (key,)).fetchone()


def test_queue_merges_and_rollback(sessions, monkeypatch):
    db, (writer, _) = sessions
    _setup(db)
    writer.execute("set role service_role")
    enqueue = _queue(monkeypatch, writer)
    uid = uuid4()
    ranking = "ranking_board_refresh_v1:emotions"
    cases = (
        (f"snapshot:{uid}:global:internal", "snapshot_generate_v1", dict(scope="global")),
        (f"account_status_refresh_v1:{uid}", "refresh_account_status_v1", dict(target_user_id=str(uid))),
        (ranking, "refresh_ranking_board_v1", dict(metric_key="emotions")),
        ("global_summary_refresh_v1:2026-12-17:Asia_Tokyo", "refresh_global_summary_v1",
         dict(activity_date="2026-12-17", timezone="Asia/Tokyo")),
    )
    first = START + timedelta(minutes=5)

    async def sequence(fixed):
        from psycopg.types.json import Jsonb

        for key, name, payload in cases:
            body = dict(trigger="emotion_submit", debounce_seconds=300, **payload)
            writer.execute("""insert into public.astor_jobs(job_key,job_type,user_id,payload,run_after)
                              values (%s,%s,%s,%s,%s)""", (key, name, uid, Jsonb(body), first))
            for minute in range(2, 61, 2):
                now = START + timedelta(minutes=minute)
                actor = uuid4() if key == ranking else uid
                proposed = now + timedelta(minutes=5)
                latest = dict(body, requested_at=now.isoformat())
                await enqueue(job_key=key, job_type=name, user_id=str(actor), payload=latest,
                              run_after_iso=proposed.isoformat())
                assert _row(db, key) == (first if fixed else proposed, latest, actor, "queued", 0, 8)

    asyncio.run(sequence(False))
    db.execute("truncate public.astor_jobs")
    db.execute((HERE / "install.sql").read_text())
    for role in ("anon", "authenticated", "service_role"):
        assert not db.execute("""select has_function_privilege(
            %s,'public.emlis_keep_aggregate_deadline()', 'execute')""", (role,)).fetchone()[0]
    asyncio.run(sequence(True))
    saved = [_row(db, k) for k, _, _ in cases]
    db.execute((HERE / "rollback.sql").read_text())
    assert saved == [_row(db, k) for k, _, _ in cases]
    db.execute("truncate public.astor_jobs")
    asyncio.run(sequence(False))


def test_upsert_backoff_and_non_targets(sessions):
    from psycopg.types.json import Jsonb

    db, (writer, _) = sessions
    _setup(db)
    db.execute((HERE / "install.sql").read_text())
    writer.execute("set role service_role")
    uid = uuid4()
    due = START + timedelta(minutes=5)
    later = START + timedelta(minutes=7)
    pending = dict(trigger="emotion_submit", debounce_seconds=300)
    key = f"snapshot:{uid}:global:internal"
    name = "snapshot_generate_v1"
    for job, state, attempts, error, trigger, before, expected in [
        (name, "queued", 0, None, "emotion_submit", due, due),
        (name, "queued", 0, None, "emotion_submit", START, START),
        (name, "queued", 0, None, "emotion_submit", later + timedelta(minutes=2),
         later + timedelta(minutes=2)),
        (name, "queued", 0, None, "manual", due, later),
        (name, "queued", 1, None, "emotion_submit", due, later),
        (name, "queued", 2, "busy", "emotion_submit", later + timedelta(minutes=5),
         later + timedelta(minutes=5)),
        (name, "running", 1, None, "emotion_submit", due, later),
        (name, "done", 0, None, "emotion_submit", due, later),
        (name, "failed", 0, None, "emotion_submit", due, later),
        ("myprofile_latest_refresh_v1", "queued", 0, None, "emotion_submit", due, later),
    ]:
        db.execute("truncate public.astor_jobs")
        writer.execute("""insert into public.astor_jobs
            (job_key,job_type,user_id,payload,status,run_after,attempts,last_error)
            values(%s,%s,%s,%s,%s,%s,%s,%s)""",
            (key, job, uid, Jsonb(dict(pending, trigger=trigger)), state, before, attempts, error))
        latest = dict(pending, requested_at=later.isoformat())
        writer.execute("""insert into public.astor_jobs(job_key,job_type,user_id,payload,run_after)
            values(%s,%s,%s,%s,%s) on conflict(job_key) do update
            set run_after=excluded.run_after,payload=excluded.payload,last_error=null""",
            (key, job, uid, Jsonb(latest), later))
        assert _row(db, key) == (expected, latest, uid, state, attempts, 8)
    # Updating the schedule explicitly (without a payload merge) remains possible.
    db.execute("update public.astor_jobs set job_type=%s", (name,))
    db.execute("update public.astor_jobs set run_after=%s", (later + timedelta(hours=1),))
    assert _row(db, key)[0] == later + timedelta(hours=1)


def test_concurrent_insert_and_merge(sessions):
    """A second insert can lose the key race after seeing no queued row."""
    from psycopg.types.json import Jsonb

    db, (first, second) = sessions
    _setup(db)
    db.execute((HERE / "install.sql").read_text())
    for conn in (first, second):
        conn.execute("set role service_role")
    uid = uuid4()
    key = f"account_status_refresh_v1:{uid}"
    deadline = START + timedelta(minutes=5)

    def submit(conn, minute):
        payload = Jsonb(dict(trigger="emotion_submit", debounce_seconds=300,
                            requested_at=(START + timedelta(minutes=minute)).isoformat()))
        return conn.execute("""
            insert into public.astor_jobs(job_key, job_type, user_id, payload, run_after)
            values (%s, 'refresh_account_status_v1', %s, %s, %s)
            on conflict(job_key) do update
                set payload=excluded.payload, run_after=excluded.run_after
            returning run_after, payload->>'requested_at'
        """, (key, uid, payload, deadline + timedelta(minutes=minute))).fetchone()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with first.transaction():
            assert submit(first, 0)[0] == deadline
            pending = pool.submit(submit, second, 2)
            end = time.monotonic() + 5
            while not db.execute(
                "select exists (select 1 from pg_locks where pid=%s and not granted)",
                (second.info.backend_pid,)
            ).fetchone()[0]:
                assert time.monotonic() < end, "second insert did not wait on the first"
                time.sleep(0.01)
        assert pending.result(timeout=5) == (deadline, (START + timedelta(minutes=2)).isoformat())
    assert db.execute("select count(*) from public.astor_jobs").fetchone() == (1,)


def test_aggregate_rpc_for_leased_and_protected_work(sessions):
    """Check the queue RPC in isolation with a minimal contract for lock_effect."""
    import psycopg
    from psycopg.types.json import Jsonb

    db, (writer, _) = sessions
    _setup(db)
    db.execute("""
        alter table public.emotions add column user_id uuid;
        create schema emlis_delivery;
        create table emlis_delivery.effects(
            input_id uuid, kind text, token uuid, expires_at timestamptz,
            requested_at timestamptz, state text, primary key (input_id,kind));
        create function emlis_delivery.lock_effect(x uuid,k text,t uuid)
            returns public.emotions language plpgsql as $$
        declare source public.emotions;
        begin
            perform 1 from emlis_delivery.effects
                where input_id=x and kind=k and token=t and state='started' for update;
            if not found then raise exception 'Lost assignment'; end if;
            select * into strict source from public.emotions where id=x;
            return source;
        end $$;
        create function public.subscription_effective_tier(uuid) returns text language sql
            as $$ select current_setting('fixture.plan',true) $$;
        grant usage on schema emlis_delivery to service_role;
        grant select,update on emlis_delivery.effects to service_role;
        grant select on public.emotions to service_role;
    """)
    for file in ("install.sql", "queue.sql"):
        db.execute((HERE / file).read_text())
    writer.execute("set role service_role")
    owner, system = uuid4(), uuid4()
    zone = "Asia/Tokyo"

    def reserve(kind, entry=None, expired=False):
        token = uuid4()
        if entry is None:
            entry = uuid4()
            db.execute("insert into public.emotions(id,user_id) values (%s,%s)", (entry, owner))
        db.execute("""insert into emlis_delivery.effects values(
          %s,%s,%s,now()+make_interval(secs=>%s),'2026-12-17 16:00:00+00','started')""",
          (entry, kind, token, -30 if expired else 30))
        return entry, kind, token

    def submit(lease, **overrides):
        options = dict(owner=str(owner), delay=300, observed=True, system_user=str(system), timezone=zone)
        options.update(overrides)
        return writer.execute("select public.emlis_cloud_queue_aggregate(%s,%s,%s,%s)",
            (*lease, Jsonb(options))).fetchone()[0]

    for r in ("anon", "authenticated"):
        assert db.execute("""select has_function_privilege(%s,
            'public.emlis_cloud_queue_aggregate(uuid,text,uuid,jsonb)','execute')""",
            (r,)).fetchone() == (False,)
    lease = reserve("map")
    assert not submit(lease)
    writer.execute("set fixture.plan = 'plus'")
    assert not submit(lease, owner=str(uuid4()))
    assert submit(lease)
    with pytest.raises(psycopg.Error, match="Lost assignment"):
        submit(lease)
    for kind in ("snapshot", "account", "ranking", "global"):
        assert submit(reserve(kind, lease[0]))
    assert db.execute("""select count(*) from emlis_delivery.effects
        where state='done' and token is null and expires_at is null""").fetchone() == (5,)
    assert _row(db, "global_summary_refresh_v1:2026-12-18:Asia_Tokyo")[2] == system
    assert _row(db, f"snapshot:{owner}:global:internal")[1]["cumulative_refresh_checked"]
    account = f"account_status_refresh_v1:{owner}"
    before = _row(db, account)
    assert submit(reserve("account"))
    assert _row(db, account)[0] == before[0]
    db.execute("update public.astor_jobs set priority=99,attempts=2 where job_key=%s", (account,))
    prior = _row(db, account)
    with pytest.raises(psycopg.Error, match="Aggregate assignment expired"):
        submit(reserve("account", expired=True), delay=3600)
    assert _row(db, account) == prior
    map_key = f"myprofile_latest_refresh:{owner}"
    db.execute("""update public.astor_jobs set payload='{"force":true}', priority=92
                  where job_key=%s""", (map_key,))
    manual = _row(db, map_key)
    assert submit(reserve("map"))
    assert _row(db, map_key) == manual
    db.execute("""update public.astor_jobs set status='running',worker_id='active',attempts=2
                  where job_key=%s""", (map_key,))
    assert submit(reserve("map"))
    assert db.execute("""select status,worker_id,attempts,last_error,priority from public.astor_jobs
       where job_key=%s""", (map_key,)).fetchone() == ("running","active",2,"map_updated_while_running",92)
    db.execute("update public.astor_jobs set user_id=%s where job_key=%s", (uuid4(),account))
    with pytest.raises(psycopg.Error, match="Incompatible aggregate reservation"):
        submit(reserve("account"))
