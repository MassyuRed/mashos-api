"""Two continuously polling staged workers, one disposable PG17 snapshot queue.

The controller stops the primary between two separate committed inserts.
No clock override or manual job reset. The standby's actual maintenance loop
decides when to recover. Supabase transport and generation locks are local
adapters. The downstream analysis requests are observed but not executed.
"""
import asyncio
from hashlib import sha256
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from psycopg import sql
from psycopg.types.json import Jsonb

import durable_daily as daily

DB = "emlis_disposable_loop"
JOB = "snapshot_generate_v1"
DAY, WEEK, MONTH = daily.DAY, daily.WEEK, daily.MONTH
PINS = {
    "astor_worker": "f40bb4fce68664a1fe9d69371d54826ecfa53b0336f4b46620d874dbb54fb61c",
    "astor_job_queue": "a012e659d2c6275a125f8e3608d1dcf8610207dbfe0900cfe3e3dc72726ce591",
    "initial_worker": "76c35a22bd60d1274d053e1a2cc9f2a58629dcce5c8b35c0514c43130144c6a2",
}


def _post(db, scope):
    db.execute("""insert into resident.jobs(job_key,job_type,user_id,payload)
        values (%s,%s,%s,%s)""", (f"{JOB}:{daily.OWNER}:{scope}", JOB, daily.OWNER,
        Jsonb(dict(scope=scope, trigger="auto_emotion_period", requested_at=daily.STAMP,
                   distribution_origin=True, distribution_key="2026-11-01"))))


def _prepare(db):
    db.execute("""
        create schema resident;
        create table resident.jobs(
           job_key text primary key, job_type text not null, user_id uuid not null, payload jsonb not null,
           status text not null default 'queued', priority int not null default 12,
           run_after timestamptz not null default now(), attempts int not null default 0,
           max_attempts int not null default 8, worker_id text, started_at timestamptz,
           finished_at timestamptz, last_error text, updated_at timestamptz not null default now());
        create table resident.events(
           n bigint generated always as identity primary key, stamp timestamptz default clock_timestamp(),
           session_id int default pg_backend_pid(), entry jsonb not null);
        create function resident.record_change() returns trigger language plpgsql as $$
        begin
           insert into resident.events(entry) values(to_jsonb(new));
           return new;
        end $$;
        create trigger record_change after insert or update on resident.jobs
            for each row execute function resident.record_change();
        create table resident.polls(
           actor text not null, action text not null, stage int not null,
           stamp timestamptz default clock_timestamp(), session_id int default pg_backend_pid());
        create table resident.inputs(id uuid primary key, owner_id uuid, stamp timestamptz, item jsonb);
        create table resident.snapshots(
           scope text, variant text, actor text not null, id uuid unique not null default gen_random_uuid(),
           item jsonb not null, primary key(scope,variant));
        create table resident.requests(scope text, source text, item jsonb not null, primary key(scope,source));
    """)
    with db.cursor() as cur:
        cur.executemany("insert into resident.inputs values(%s,%s,%s,%s)",
                        [(x["id"], x["user_id"], x["created_at"], Jsonb(x)) for x in daily._inputs()])
    _post(db, DAY)


def _partial(db):
    assert db.execute("""select payload->>'scope',status,attempts,worker_id from resident.jobs
                     order by payload->>'scope'""").fetchall() == [
        (DAY, "done", 1, "primary"), (WEEK, "running", 1, "primary")]
    assert db.execute("select scope,variant from resident.snapshots order by scope,variant").fetchall() == [
        (DAY, "internal"), (DAY, "public"), (WEEK, "internal")]
    assert db.execute("select count(*) from resident.requests where scope=%s", (DAY,)).fetchone() == (2,)


def _preserved(db):
    assert db.execute("""select count(*) from resident.first_done b join resident.jobs j
        on b.version=j.xmin and b.item=to_jsonb(j)""").fetchone() == (1,)
    assert db.execute("""select count(*) from resident.first_saved b join resident.snapshots s
        on b.version=s.xmin and b.item=to_jsonb(s)""").fetchone() == (3,)


class _Store:
    def __init__(self, db, phase, hold):
        self.db, self.phase, self.hold = db, phase, hold

    async def get(self, path, *, params, **kw):
        # Translate exactly the read requests made by the staged queue.
        assert path == "/rest/v1/astor_jobs" and params["job_type"] == f'in.("{JOB}")'
        if params["status"] == "eq.queued":
            assert params["order"] == "priority.desc,updated_at.asc" and params["limit"] == "1"
            assert params["run_after"].startswith("lte.")
            rows = self.db.execute("""select to_jsonb(j) from resident.jobs j
                where job_type=%s and status='queued' and run_after<=%s
                order by priority desc,updated_at asc limit 1""", (JOB, params["run_after"][4:])).fetchall()
            action = "ready" if rows else "empty"
        else:
            assert params["status"] == "eq.running" and params["order"] == "started_at.asc,updated_at.asc"
            # The only job type is outside the map-only progress condition.
            assert JOB not in params["or"]
            rows = self.db.execute("""select to_jsonb(j) from resident.jobs j
                where job_type=%s and status='running' order by started_at,updated_at limit %s""",
                (JOB, int(params["limit"]))).fetchall()
            action = "running" if rows else "scan"
        self.db.execute("""insert into resident.polls(actor,action,stage)
            select %s,%s,count(*) from resident.jobs where status='done'""", (self.phase, action))
        return httpx.Response(200, json=[r for r, in rows])

    async def update(self, path, *, params, json, prefer, **kw):
        assert path == "/rest/v1/astor_jobs" and prefer == "return=representation"
        target = json["status"]
        assert target in ("queued", "running", "done") and json["worker_id"] == self.phase
        expected = {"job_key", "status", "updated_at"} if target == "done" else {"job_key", "status"}
        assert set(params) == expected and all(v.startswith("eq.") for v in params.values())
        assert params["status"] == ("eq.queued" if target == "running" else "eq.running")
        if target == "queued":
            assert self.phase == "standby" and json["last_error"] == "stale_running_requeued"
        statement = sql.SQL("update resident.jobs j set {} where {} returning to_jsonb(j)").format(
            sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in json),
            sql.SQL(" and ").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in params))
        rows = self.db.execute(statement, [*json.values(), *(v[3:] for v in params.values())]).fetchall()
        assert len(rows) == 1
        return httpx.Response(200, json=[r for r, in rows])

    async def acquire(self, *, lock_key, **kw):
        ok, = self.db.execute("select pg_try_advisory_lock(hashtextextended(%s,0))", (lock_key,)).fetchone()
        return SimpleNamespace(acquired=ok)

    async def release(self, *, lock_key, **kw):
        assert self.db.execute("select pg_advisory_unlock(hashtextextended(%s,0))", (lock_key,)).fetchone() == (True,)

    async def read(self, path, *, params, **kw):
        p = dict(params)
        assert p["user_id"] == "eq." + daily.OWNER
        if path == "/rest/v1/emotions":
            start, end = [v for k, v in params if k == "created_at"]
            assert start.startswith("gte.") and end.startswith("lte.") and kw["strict"]
            return [item for item, in self.db.execute("""select item-'user_id' from resident.inputs
                where owner_id=%s and stamp between %s and %s order by stamp,id limit %s offset %s""",
                (daily.OWNER, start[4:], end[4:], int(p["limit"]), int(p["offset"])))]
        assert path == "/rest/v1/material_snapshots"
        return [dict(id=i, source_hash=d["source_hash"], created_at=d["created_at"]) for i, d in
                self.db.execute("select id::text,item from resident.snapshots where scope=%s and variant=%s",
                                (p["scope"][3:], p["snapshot_type"][3:]))]

    async def save(self, path, *, json_body, **kw):
        assert path == "/rest/v1/material_snapshots" and json_body["user_id"] == daily.OWNER
        scope, variant = json_body["scope"], json_body["snapshot_type"]
        daily._check(scope, variant, json_body["payload"])
        if self.phase == "primary" and (scope, variant) == (WEEK, "public"):
            _partial(self.db)
            with self.db.transaction():
                self.db.execute("""create table resident.first_done as
                    select xmin as version,to_jsonb(j) as item from resident.jobs j where status='done';
                    create table resident.first_saved as
                    select xmin as version,to_jsonb(s) as item from resident.snapshots s""")
            assert self.db.info.transaction_status.name == "IDLE"
            self.hold()
            raise AssertionError("missing forced exit")
        self.db.execute("insert into resident.snapshots(scope,variant,actor,item) values(%s,%s,%s,%s)",
                        (scope, variant, self.phase, Jsonb(json_body)))
        return httpx.Response(201)

    async def capture(self, **task):
        # Observe the two downstream intents only. The reservation itself is
        # exercised in failover_snapshot against a separate database.
        assert task["job_type"] == "analyze_emotion_structure_standard_v1"
        p = task["payload"]
        self.db.execute("insert into resident.requests values(%s,%s,%s)",
                        (p["scope"], p["trigger"], Jsonb(task)))


async def _producer(db, phase, stop):
    # A separate backend inserts fresh work only after repeated idle polls.
    # This does not call the worker or change any existing queue entry.
    async def idle(stage):
        while not stop.is_set():
            if db.execute("""select count(*)>=4 and max(stamp)-min(stamp)>=interval '0.6 seconds'
                from resident.polls where actor=%s and action='empty' and stage=%s""",
                (phase, stage)).fetchone() == (True,):
                return
            await asyncio.sleep(0.2)
        raise AssertionError("premature shutdown")

    await idle(1 if phase == "primary" else 2)
    _post(db, WEEK if phase == "primary" else MONTH)
    if phase == "primary":
        await stop.wait()
    else:
        await idle(3)
        stop.set()


def _verify(db):
    _preserved(db)
    queued = ("queued", 0, None)
    active = ("running", 1, "primary")
    expected = [(DAY, queued), (DAY, active), (DAY, ("done", 1, "primary")),
                (WEEK, queued), (WEEK, active), (WEEK, ("queued", 1, "standby")),
                (WEEK, ("running", 2, "standby")), (WEEK, ("done", 2, "standby")),
                (MONTH, queued), (MONTH, ("running", 1, "standby")), (MONTH, ("done", 1, "standby"))]
    events = db.execute("select entry,stamp,session_id from resident.events order by n").fetchall()
    assert [(e["payload"]["scope"], (e["status"], e["attempts"], e["worker_id"]))
            for e, _, _ in events] == expected
    assert db.execute("""select count(*) from resident.jobs j join resident.events e
        on e.entry=to_jsonb(j) where j.status='done' and j.finished_at is not null
        and j.last_error is null and j.job_type=%s and j.user_id=%s""", (JOB, daily.OWNER)).fetchone() == (3,)
    # The real worker's own timestamps must satisfy the configured floor.
    assert db.execute("""select (entry->>'updated_at')::timestamptz -
        (entry->>'started_at')::timestamptz >= interval '60 seconds' from resident.events
        where entry->>'last_error'='stale_running_requeued' and entry->>'status'='queued'""").fetchall() == [(True,)]
    for actor, stage, done, posted in (("primary", 1, 2, 3), ("standby", 2, 7, 8), ("standby", 3, 10, None)):
        _, stamp, worker = events[done]
        assert db.execute("""select count(*)>=4 and max(stamp)-min(stamp)>=interval '0.6 seconds'
            from resident.polls where actor=%s and action='empty' and stage=%s and session_id=%s
            and stamp between %s and %s""", (actor, stage, worker, stamp,
            events[posted][1] if posted else "infinity")).fetchone() == (True,)
        if posted:
            assert worker != events[posted][2] and worker == events[posted + 1][2]
    assert db.execute("""select count(*) from resident.polls where actor='standby'
        and action='running' and stage=1""").fetchone()[0] >= 1
    rows = db.execute("select scope,variant,id::text,item,actor from resident.snapshots").fetchall()
    assert {(s, v) for s, v, *_ in rows} == {(s, v) for s in daily.EXPECTED for v in ("internal", "public")}
    for scope, variant, i, data, actor in rows:
        assert actor == ("primary" if scope == DAY or (scope, variant) == (WEEK, "internal") else "standby")
        daily._check(scope, variant, data["payload"])
        if variant == "public":
            requests = dict(db.execute("select source,item from resident.requests where scope=%s", (scope,)))
            assert set(requests) == {"material_snapshot_emotion_period", JOB}
            assert requests["material_snapshot_emotion_period"]["payload"]["snapshot_id"] == i
            assert requests[JOB]["payload"]["distribution_origin"] is True
            for task in requests.values():
                assert task["payload"]["source_hash"] == data["source_hash"]
                assert task["job_key"] == f"analysis_emotion_structure_standard:{daily.OWNER}:{scope}:{data['source_hash']}"


def run(conn, phase, *, open_same, hold=None):
    if (not __debug__ or not conn.autocommit or conn.info.dbname != DB
            or conn.info.server_version // 10000 != 17
            or phase not in ("prepare", "primary", "standby", "verify")
            or callable(hold) != (phase == "primary")):
        raise RuntimeError("isolated PG17 worker fixture required")
    if phase == "prepare":
        with conn.transaction():
            _prepare(conn)
        return
    if phase == "verify":
        _verify(conn)
        return
    if phase == "standby":
        _partial(conn)
        _preserved(conn)

    materials = daily._stage("worker")
    import astor_job_queue as queue
    import astor_worker as worker
    import initial_worker
    for module in (queue, worker, initial_worker):
        file = Path(module.__file__)
        assert file.parent == Path(materials.__file__).parent
        assert sha256(file.read_bytes()).hexdigest() == PINS[module.__name__]
    adapter = _Store(conn, phase, hold)
    env = dict(ASTOR_WORKER_ID=phase, ASTOR_WORKER_JOB_TYPES=JOB,
               ASTOR_WORKER_INCLUDE_REQUIRED_JOB_TYPES="false", ASTOR_WORKER_QUEUE_STATS_LOG_ENABLED="false",
               ASTOR_WORKER_POLL_INTERVAL_SECONDS="0.25", ASTOR_WORKER_MAINTENANCE_INTERVAL_SECONDS="5",
               ASTOR_WORKER_STALE_RUNNING_SECONDS="60", COCOLON_EMLIS_THREAD_MODE="read_only")
    with open_same() as feed, patch.dict(os.environ, env), \
         patch.multiple(queue, ensure_supabase_config=lambda: None, sb_get=adapter.get, sb_patch=adapter.update), \
         patch.multiple(materials, _has_supabase_config=lambda: True, _sb_get_json=adapter.read,
                        _sb_post_json=adapter.save, enqueue_job=adapter.capture), \
         patch.multiple(worker, try_acquire_lock=adapter.acquire, release_lock=adapter.release,
                        enqueue_job=adapter.capture):
        assert feed.info.dbname == DB and feed.autocommit and feed.info.backend_pid != conn.info.backend_pid
        assert worker._resolve_worker_job_types() == [JOB]
        loop = worker._worker_loop(initial_owner=SimpleNamespace(enforce_application_policy=False),
                                   post_save_loop=lambda stop: _producer(feed, phase, stop))
        asyncio.run(asyncio.wait_for(loop, timeout=100))
    assert phase == "standby"
    _verify(conn)
