"""Local PG17 only. Resume a superseded worker after losing or retaining its lock.

Set EMLIS_STANDALONE_PG_BIN and EMLIS_CRON_CONTEXTS (the patched stages
directory). Run python -B resident_race.py as a non-root user on Linux.
Three fresh loopback clusters, synthetic inputs, no provider or live delivery.
"""
import concurrent.futures
from hashlib import sha256
import logging
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
from threading import Lock

import httpx
import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from durable_entry import offline_transports
import resident_loop as trial

HERE = Path(__file__).resolve().parent
CASES = ("reconnect", "held", "terminated")
PINS = {
    "astor_worker": "c09b0fa096bad49374e48efc5fe1e1d9fd1d61411590946735e4d3082ccc764f",
    "astor_job_queue": "bde141a208872d6f88e105e5f66978d500e6b736896031c206ead920b8a1b8cd",
    "astor_material_snapshots": "7fa42bc0fd67535d6beb2df37875a340cdc88d6100397496683ea19eb352b24a",
}
ORIGINAL_VERIFY = trial._verify
REPLAY_LOCK = Lock()


def _stage():
    stages = Path(os.environ["EMLIS_CRON_CONTEXTS"]).resolve(strict=True)
    for name, expected in PINS.items():
        path = stages / "worker/ai/services/ai_inference" / (name + ".py")
        assert path.resolve() == path and sha256(path.read_bytes()).hexdigest() == expected, name
        if name == "astor_material_snapshots":
            trial.daily.PINS["worker"][name] = expected
        else:
            trial.PINS[name] = expected
    return stages


def _own():
    return psycopg.connect(hostaddr="127.0.0.1", port=os.environ["TEST_PORT"],
        dbname=trial.DB, user="fixture", password=os.environ["TEST_KEY"],
        autocommit=True, prepare_threshold=None)


def _checked(fn):
    # The worker catches transport errors. A test adapter failure must never
    # masquerade as a rejected claim or a successful no-op.
    async def call(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except Exception:
            with _own() as db:
                db.execute("insert into resident.faults values(%s)", (fn.__name__,))
            raise
    return call


class _Store(trial._Store):
    @_checked
    async def update(self, path, *, params, json, prefer, **kw):
        assert path == "/rest/v1/astor_jobs" and prefer in ("return=minimal", "return=representation")
        assert {"job_key", "job_type", "status"} <= params.keys() and params["job_type"] == "eq." + trial.JOB
        filters, values = [], []
        for key, match in params.items():
            if key == "select":
                assert match == "job_key"
                continue
            assert key in {"job_key", "job_type", "user_id", "status", "worker_id", "attempts",
                           "started_at", "updated_at", "max_attempts", "run_after"}
            comparison, value = match.split(".", 1)
            assert comparison == "eq" or (key == "updated_at" and comparison == "neq")
            op = sql.SQL("{}=%s" if comparison == "eq" else "{}<>%s")
            filters.append(op.format(sql.Identifier(key)))
            values.append(value)
        query = sql.SQL("update resident.jobs j set {} where {} returning to_jsonb(j)").format(
            sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in json),
            sql.SQL(" and ").join(filters))
        rows = self.db.execute(query, [*json.values(), *values]).fetchall()
        if prefer == "return=minimal":
            return httpx.Response(204)
        return httpx.Response(200, json=[{"job_key": j["job_key"]} if "select" in params else j for j, in rows])

    @_checked
    async def save(self, path, *, json_body, prefer, **kw):
        assert path == "/rest/v1/rpc/emlis_store_claimed_snapshot" and prefer == "return=representation"
        owner, row = json_body["p_claim"], json_body["p_row"]
        scope, variant = row["scope"], row["snapshot_type"]
        assert owner["worker_id"] == self.phase and owner["user_id"] == row["user_id"] == trial.daily.OWNER
        assert owner["scope"] == scope and owner["job_key"] == f"{trial.JOB}:{trial.daily.OWNER}:{scope}"
        trial.daily._check(scope, variant, row["payload"])
        if self.phase == "primary" and (scope, variant) == (trial.WEEK, "public"):
            trial._partial(self.db)
            with self.db.transaction():
                self.db.execute("""create table resident.first_done as
                    select xmin as version,to_jsonb(j) as item from resident.jobs j where status='done';
                    create table resident.first_saved as
                    select xmin as version,to_jsonb(s) as item from resident.snapshots s""")
            # Keep the pending body and the OLD claim. No new ownership request.
            self.hold()
            if self.db.closed:
                self.db = _own()
                self.lost_lock = True
        state, = self.db.execute("select public.emlis_store_claimed_snapshot(%s,%s)",
                                 (Jsonb(owner), Jsonb(row))).fetchone()
        self.db.execute("insert into resident.responses values(%s,%s,%s,%s)",
                        (self.phase, scope, variant, state))
        assert state in ("stored", "unchanged", "rejected")
        return httpx.Response(200, json=state)

    async def release(self, **kw):
        if not getattr(self, "lost_lock", False):
            await super().release(**kw)

    @_checked
    async def capture(self, **task):
        # Record each attempt before the fixture's unique key can hide a repeat.
        p = task["payload"]
        self.db.execute("insert into resident.attempts values(%s,%s,%s)",
                        (self.phase, p["scope"], p["trigger"]))
        return await super().capture(**task)


def _held_verify(db):
    # The ordinary verifier requires two claims. In this case the second
    # claimant finds a still-held generation lock and defers once for 10 s.
    trial._preserved(db)
    transitions = db.execute("""select entry->>'status',entry->>'worker_id',(entry->>'attempts')::int
        from resident.events where entry#>>'{payload,scope}'=%s order by n""", (trial.WEEK,)).fetchall()
    assert transitions == [
        ("queued", None, 0), ("running", "primary", 1), ("queued", "standby", 1),
        ("running", "standby", 2), ("queued", "standby", 2), ("running", "standby", 3),
        ("done", "standby", 3)]
    assert db.execute("""select count(*) from resident.events where entry->>'last_error'='locked'
        and entry->>'status'='queued' and (entry->>'run_after')::timestamptz -
        (entry->>'updated_at')::timestamptz >= interval '10 seconds'""").fetchone() == (1,)


def _child(phase, case):
    sys.addaudithook(offline_transports)
    logging.disable(logging.CRITICAL)
    trial._Store = _Store
    if case == "held":
        trial._verify = _held_verify
    with _own() as db:
        def hold():
            assert db.info.transaction_status.name == "IDLE"
            if case == "reconnect":
                db.close()  # Release the generation lock, leave the process intact.
            os.kill(os.getpid(), signal.SIGSTOP)

        trial.run(db, phase, open_same=_own, hold=hold if phase == "primary" else None)


def _frozen(db):
    return tuple(db.execute(sql.SQL("select xmin::text,to_jsonb(t) from resident.{} t order by 2")
                            .format(sql.Identifier(table))).fetchall()
                 for table in ("jobs", "events", "snapshots", "requests", "attempts"))


def _verify(db, case):
    (_held_verify if case == "held" else ORIGINAL_VERIFY)(db)
    assert not db.execute("select * from resident.faults").fetchall()
    assert db.execute("""select count(*) from resident.events where entry->>'status'='queued'
        and entry->>'last_error'='stale_running_requeued' and (entry->>'updated_at')::timestamptz -
        (entry->>'started_at')::timestamptz >= interval '60 seconds'""").fetchone() == (1,)
    assert db.execute("""select count(*) from resident.events where entry->>'status'='done'""").fetchone() == (3,)
    assert db.execute("""select count(*) from resident.jobs where status='done'
        and finished_at is not null and last_error is null""").fetchone() == (3,)
    rejected = [] if case == "terminated" else [("primary", trial.WEEK, "public")]
    assert db.execute("""select actor,scope,variant from resident.responses
        where outcome='rejected'""").fetchall() == rejected
    assert db.execute("select count(*) from resident.responses where outcome='stored'").fetchone() == (6,)
    assert db.execute("select count(*) from resident.snapshots").fetchone() == (6,)
    assert db.execute("select count(*) from resident.attempts").fetchone() == (6,)
    for scope in (trial.DAY, trial.WEEK, trial.MONTH):
        actor = "primary" if scope == trial.DAY else "standby"
        snapshots = db.execute("""select variant,id::text,item,actor from resident.snapshots
            where scope=%s order by variant""", (scope,)).fetchall()
        assert [v for v, *_ in snapshots] == ["internal", "public"]
        for variant, _, item, owner in snapshots:
            assert owner == ("primary" if (scope, variant) == (trial.WEEK, "internal") else actor)
            trial.daily._check(scope, variant, item["payload"])
        pairs = db.execute("""select a.actor,a.source,r.item from resident.attempts a
            join resident.requests r using(scope,source) where scope=%s order by a.source""", (scope,)).fetchall()
        assert [(a, s) for a, s, _ in pairs] == [(actor, "material_snapshot_emotion_period"), (actor, trial.JOB)]
        assert pairs[0][2]["payload"]["snapshot_id"] == snapshots[1][1]
        assert pairs[1][2]["payload"]["distribution_origin"] is True
        assert all(t["payload"]["source_hash"] == snapshots[1][2]["source_hash"] for _, _, t in pairs)


def _wait(check, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.1)
    raise TimeoutError("worker observation timed out")


def _exercise(db, launch, case):
    trial.run(db, "prepare", open_same=None)
    db.execute((HERE / "resident_store.sql").read_text())
    db.execute("""create table resident.responses(actor text,scope text,variant text,outcome text);
        create table resident.attempts(actor text,scope text,source text);
        create table resident.faults(operation text)""")
    db.execute((HERE / "resident_finish.sql").read_text())
    primary = launch("primary")

    def stopped():
        pid, status = os.waitpid(primary.pid, os.WNOHANG | os.WUNTRACED)
        if pid:
            assert os.WIFSTOPPED(status) and os.WSTOPSIG(status) == signal.SIGSTOP
        return bool(pid)

    _wait(stopped, 40)
    trial._partial(db)
    standby = launch("standby")
    if case == "terminated":
        _wait(lambda: db.execute("""select 1 from resident.polls where actor='standby'
            and action='running' and stage=1""").fetchone(), 30)
        primary.kill()
        assert primary.wait(timeout=5) == -signal.SIGKILL
        assert standby.wait(timeout=110) == 0
        _verify(db, case)
        return
    if case == "reconnect":
        assert standby.wait(timeout=110) == 0
        ORIGINAL_VERIFY(db)
    else:
        _wait(lambda: db.execute("""select 1 from resident.jobs where status='queued'
            and worker_id='standby' and last_error='locked'""").fetchone(), 100)
    before = _frozen(db)
    boundary, = db.execute("select clock_timestamp()").fetchone()
    os.kill(primary.pid, signal.SIGCONT)

    def resumed():
        return db.execute("""select count(*)>=10 and max(stamp)-min(stamp)>=interval '6 seconds'
            from resident.polls where actor='primary' and action='empty' and stamp>%s""",
            (boundary,)).fetchone() == (True,)

    # Cover the normal 5 s retry delay and stop the old poller before the
    # standby's 10 s locked-job delay elapses. Never reset or claim the job.
    _wait(resumed, 9)
    assert primary.poll() is None
    primary.kill()
    primary.wait(timeout=5)
    assert before == _frozen(db)
    assert db.execute("""select count(*) from resident.responses where actor='primary'
        and scope=%s and variant='public' and outcome='rejected'""", (trial.WEEK,)).fetchone() == (1,)
    assert standby.wait(timeout=40) == 0
    _verify(db, case)


def _run(case):
    binaries = Path(os.environ["EMLIS_STANDALONE_PG_BIN"]).resolve(strict=True)
    stages = _stage()
    password = secrets.token_hex(24)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        data, key = root / "cluster", root / "key"
        key.write_text(password + "\n")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]

        def pg(command, *args):
            subprocess.run([binaries / command, *args], check=True, stdout=subprocess.DEVNULL)

        pg("initdb", "-D", data, "-U", "fixture_admin", "--no-locale", "--encoding=UTF8",
           "--auth-host=scram-sha-256", "--auth-local=reject", "--pwfile=" + str(key))
        pg("pg_ctl", "start", "-D", data, "-l", root / "pg.log", "-w", "-o",
           f"-k '' -h 127.0.0.1 -p {port} -c jit=off -c log_min_error_statement=panic")
        children = []

        def launch(phase):
            env = dict(EMLIS_CRON_CONTEXTS=str(stages), PYTHON_DOTENV_DISABLED="1", HOME=os.environ["HOME"], TMPDIR=tmp,
                       PATH=os.environ["PATH"], TEST_PORT=str(port), TEST_KEY=password)
            proc = subprocess.Popen([sys.executable, "-B", __file__, phase, case], env=env)
            children.append(proc)
            return proc

        def connect(user, name):
            return psycopg.connect(hostaddr="127.0.0.1", port=port, dbname=name, user=user,
                                   password=password, autocommit=True, prepare_threshold=None)

        try:
            with connect("fixture_admin", "postgres") as admin:
                assert admin.info.server_version // 10000 == 17
                admin.execute(sql.SQL("create role fixture login createdb nosuperuser nobypassrls password {}")
                              .format(sql.Literal(password)))
            with connect("fixture", "postgres") as creator:
                creator.execute("create database " + trial.DB)
            with connect("fixture", trial.DB) as db:
                _exercise(db, launch, case)
            # The replay adapter temporarily replaces process-wide transports.
            with REPLAY_LOCK:
                from resident_replay import check
                check(connect, case)
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=5)
            pg("pg_ctl", "stop", "-D", data, "-m", "fast", "-w")
    print("RESIDENT_RACE_OK", case, flush=True)


if __name__ == "__main__":
    if not __debug__ or os.geteuid() == 0:
        raise RuntimeError("local non-root PG17 fixture and assertions required")
    _stage()
    if len(sys.argv) == 1:
        sys.addaudithook(offline_transports)
        trial.daily._stage("worker")
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(CASES)) as pool:
            list(pool.map(_run, CASES))
    else:
        assert len(sys.argv) == 3 and sys.argv[1] in ("primary", "standby") and sys.argv[2] in CASES
        if sys.argv[1] == "primary" and sys.argv[2] == "terminated":
            # Use a separate rollback-only transaction before starting the worker.
            import asyncio
            from resident_claim_check import control
            sys.addaudithook(offline_transports)
            trial.daily._stage("worker")
            with _own() as db, db.transaction(force_rollback=True):
                asyncio.run(control(db, _Store))
        _child(*sys.argv[1:])
