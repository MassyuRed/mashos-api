"""Exercise the two real period-analysis producers and a staged queue on PG17.

Only the reservation is under test. A completed row stands in for an analysis
result. No model, distribution consumer, HTTP server or push provider is used.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from psycopg.types.json import Jsonb

import durable_daily as daily

DB = "emlis_disposable_snapshot"
LATER = "2026-11-02T00:00:00Z"


async def _producer(period, material):
    """Run one real aggregate-loop iteration against a committed public snapshot."""
    import astor_worker as worker

    snapshot = material["payload"]
    deep = {name: snapshot[name] for name in ("snapshot_id", "source_hash")}
    job = SimpleNamespace(**{**period, "payload": dict(period["payload"], recover_deep_alignment=deep)},
                          attempts=1, updated_at=daily.STAMP)
    stop = asyncio.Event()
    calls = []

    async def poll(**kw):
        return job

    async def claim(**kw):
        stop.set()
        return job

    async def result(**kw):
        return {"status": "ok", "public": {"source_hash": snapshot["source_hash"]}}

    async def done(**kw):
        return True

    async def capture(**task):
        calls.append(task)

    with patch.multiple(worker, fetch_next_queued_job=poll, claim_job=claim,
                        _run_worker_maintenance=done, _handle_snapshot_generate_v1=result,
                        mark_done_if_unchanged=done, enqueue_job=capture):
        await asyncio.wait_for(worker._aggregate_loop(stop), timeout=5)
    task, = calls
    assert task["job_key"] == material["job_key"]
    assert task["payload"]["recover_deep_alignment"] == deep
    assert task["payload"]["distribution_origin"] is True
    assert task["payload"]["distribution_key"] == "2026-11-01"
    return task


async def _forbid(*args, **kwargs):
    raise AssertionError("unexpected queue fallback")


def _submit(conn, queue, tasks, *, race=None, lost=False):
    # One RPC is one committed SQL statement, except inside rollback-only controls.
    observed = []

    async def rpc(name, args, *, timeout):
        assert name == "emlis_reserve_period_analysis" and set(args) == {"p_row"}
        db = conn
        if race:
            peer, barrier = race
            if args["p_row"]["payload"]["trigger"] == "snapshot_generate_v1":
                db = peer
            barrier.wait(timeout=10)
        state, = db.execute("select public.emlis_reserve_period_analysis(%s)",
                            (Jsonb(args["p_row"]),)).fetchone()
        observed.append(state)
        if lost:
            assert db.info.transaction_status.name == "IDLE"
            raise TimeoutError("lost reply")
        return httpx.Response(200, json=state)

    def submit(task):
        try:
            asyncio.run(queue.enqueue_job(**task))
        except RuntimeError as exc:
            assert str(exc) == "period_analysis_requires_review" and observed == ["review"]
        except TimeoutError as exc:
            assert lost and str(exc) == "lost reply"
        else:
            assert not lost and "review" not in observed

    with patch.multiple(queue, ensure_supabase_config=lambda: None, sb_post_rpc=rpc,
                        sb_post=_forbid, sb_patch=_forbid, sb_get=_forbid):
        if race:
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(submit, tasks))
        else:
            for task in tasks:
                submit(task)
    return observed


def _exercise(conn, queue, scope, pair, open_same):
    material, worker = pair
    key = material["job_key"]
    if scope == daily.MONTH:
        with open_same() as peer:
            assert peer.info.dbname == DB and peer.autocommit
            assert peer.info.backend_pid != conn.info.backend_pid
            assert sorted(_submit(conn, queue, pair, race=(peer, Barrier(2)))) == ["created", "merged"]
    else:
        ordered = pair if scope == daily.DAY else pair[::-1]
        # A lost acknowledgement after commit must never reset the job.
        assert _submit(conn, queue, ordered[:1], lost=True) == ["created"]
        assert _submit(conn, queue, ordered) == ["duplicate", "merged"]
    data, = conn.execute("""
        update public.astor_jobs set status='running',worker_id='fixture',attempts=1,
          started_at=clock_timestamp(),updated_at=clock_timestamp()
        where job_key=%s and status='queued' and attempts=0 returning payload""", (key,)).fetchone()
    assert data["snapshot_id"] == material["payload"]["snapshot_id"]
    for field in ("distribution_origin", "distribution_key", "recover_deep_alignment"):
        assert data[field] == worker["payload"][field]
    before = conn.execute("select xmin,* from public.astor_jobs where job_key=%s", (key,)).fetchone()
    assert _submit(conn, queue, pair) == ["duplicate", "duplicate"]
    assert before == conn.execute("select xmin,* from public.astor_jobs where job_key=%s", (key,)).fetchone()
    assert conn.execute("""
        update public.astor_jobs set status='done',finished_at=clock_timestamp(),updated_at=clock_timestamp()
        where job_key=%s and status='running' and worker_id='fixture'""", (key,)).rowcount == 1


def _finished(conn):
    daily._inspect(conn, set(daily.EXPECTED))
    assert conn.execute("select count(*) from public.astor_jobs").fetchone() == (3,)
    assert conn.execute("""select count(*) from public.astor_jobs j
        join completed c on c.job_key=j.job_key and c.version=j.xmin and c.record=to_jsonb(j)
        join successors s on s.task->>'job_key'=j.job_key
        where j.status='done' and j.attempts=1 and j.finished_at is not null
          and j.user_id=%s and j.payload->>'scope'=s.scope
          and j.payload->>'source_hash'=s.task#>>'{payload,source_hash}'
          and j.payload->>'snapshot_id'=s.task#>>'{payload,snapshot_id}'""", (daily.OWNER,)).fetchone() == (3,)
    assert not conn.execute("select 1 from analysis_review").fetchall()


def _controls(conn, queue, pair):
    # These probes deliberately introduce conflicting and late data. Roll back
    # the probes so the crash/replay comparison contains only the real fixture.
    material, worker = pair
    with conn.transaction(force_rollback=True):
        digest = sha256(b"another synthetic input").hexdigest()
        key = material["job_key"].rsplit(":", 1)[0] + ":" + digest
        fresh = dict(material, job_key=key, payload=dict(material["payload"], source_hash=digest))
        recovery = dict(worker["payload"]["recover_deep_alignment"], source_hash=digest)
        late = dict(worker, job_key=key, payload=dict(worker["payload"], source_hash=digest,
                                                    recover_deep_alignment=recovery))
        assert _submit(conn, queue, [fresh]) == ["created"]
        assert conn.execute("""update public.astor_jobs set status='running',attempts=2,
            worker_id='probe' where job_key=%s""", (key,)).rowcount == 1
        prior = conn.execute("select * from public.astor_jobs where job_key=%s", (key,)).fetchone()
        for stamp in (daily.STAMP, LATER):
            late["payload"]["requested_at"] = stamp
            assert _submit(conn, queue, [late]) == ["review"]
        assert prior == conn.execute("select * from public.astor_jobs where job_key=%s", (key,)).fetchone()
        assert conn.execute("select seen_status,intent from analysis_review").fetchall() == [
            ("running", {k: v for k, v in late["payload"].items() if k != "requested_at"})]
        conflict = dict(worker, payload=dict(worker["payload"], distribution_key="2026-11-02"))
        assert _submit(conn, queue, [conflict]) == ["review"]
        assert conn.execute("select count(*) from analysis_review where seen_status='done'").fetchone() == (1,)
        assert conn.execute("update public.astor_jobs set status='failed' where job_key=%s", (key,)).rowcount == 1
        assert _submit(conn, queue, [fresh]) == ["review"]
        assert conn.execute("select status,attempts from public.astor_jobs where job_key=%s",
                            (key,)).fetchone() == ("failed", 2)


def run(conn, phase, *, open_same):
    if (not __debug__ or not conn.autocommit or conn.info.dbname != DB
            or conn.info.server_version // 10000 != 17
            or phase not in ("prepare", "primary", "standby", "verify")):
        raise RuntimeError("isolated PG17 snapshot database required")
    conn.execute("set search_path to rehearsal")
    if phase == "prepare":
        with conn.transaction():
            asyncio.run(daily._prepare(conn))
            daily._inspect(conn, set())
            conn.execute("create temp table emlis_snapshot_trial(id int) on commit drop")
            conn.execute(Path(__file__).with_suffix(".sql").read_text())
        return
    if phase == "verify":
        _finished(conn)
        return

    snapshots = daily._stage("worker")
    import astor_job_queue as queue
    import astor_worker as worker
    assert all(Path(m.__file__).parent == Path(snapshots.__file__).parent for m in (queue, worker))
    replay = phase == "standby"
    if replay:
        _finished(conn)
    for scope in daily.EXPECTED:
        with conn.transaction():
            asyncio.run(daily._compute(conn, snapshots, scope, replay=replay))
        period, material = conn.execute("""
            select p.task,s.task from periods p join successors s using(scope) where scope=%s""",
            (scope,)).fetchone()
        if replay:
            for task in (period, material):
                task["payload"]["requested_at"] = LATER
        pair = [material, asyncio.run(_producer(period, material))]
        if replay:
            assert _submit(conn, queue, pair[::-1]) == ["duplicate", "duplicate"]
            if scope == daily.DAY:
                _controls(conn, queue, pair)
        else:
            _exercise(conn, queue, scope, pair, open_same)
    if not replay:
        conn.execute("""create table completed as
            select j.job_key,j.xmin as version,to_jsonb(j) as record from public.astor_jobs j""")
    _finished(conn)
