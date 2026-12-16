"""Resume a stopped worker on another service's takeover of an isolated PG17 queue.

The primary service can signal only its own child. The standby discovers the
pause through the fixture database and runs normal maintenance and polling.
A separate verifier reads the evidence once both services have returned.
"""
import logging
import os
from pathlib import Path
import signal
import sys
import time
from unittest.mock import patch

from durable_entry import offline_transports
import resident_loop as trial
import resident_race as race

HERE = Path(__file__).resolve().parent
DATABASES = {"reconnect": "emlis_disposable_loop", "held": "emlis_disposable_held"}


def _prepare(db, case):
    trial.run(db, "prepare", open_same=None)
    db.execute((HERE / "rejoin_store.sql").read_text())
    db.execute("""create table resident.responses(actor text,scope text,variant text,outcome text);
        create table resident.attempts(actor text,scope text,source text);
        create table resident.faults(operation text);
        create table resident.rejoin(
            id int primary key check(id=1), scenario text not null, started timestamptz not null,
            primary_session int, standby_session int, paused timestamptz, observed timestamptz,
            resumed timestamptz, unchanged timestamptz, completed timestamptz)""")
    db.execute((HERE / "rejoin_finish.sql").read_text())
    db.execute("""insert into resident.rejoin(id,scenario,started)
        values(1,%s,pg_postmaster_start_time())""", (case,))


def _check_epoch(db, case):
    assert db.execute("""select scenario=%s and started=pg_postmaster_start_time()
        from resident.rejoin where id=1""", (case,)).fetchone() == (True,)


def _activity(db):
    return db.execute("""select count(*)>=10 and max(p.stamp)-min(p.stamp)>=interval '6 seconds'
        from resident.polls p cross join resident.rejoin r
        where p.actor='primary' and p.action='empty' and p.stamp>r.resumed
          and (r.unchanged is null or p.stamp<=r.unchanged)""").fetchone() == (True,)


def _freeze(db):
    # Acknowledging an analysis reservation is a separate operation. Never
    # let that change mask a mutation to the original snapshot or intent.
    return race._frozen(db), db.execute("""select job_key,snapshot_id,intents
        from resident.period_outbox order by job_key""").fetchall()


def _verify(db, case):
    _check_epoch(db, case)
    race._verify(db, case)
    assert _activity(db)
    assert db.execute("""select primary_session<>standby_session
        and paused<=observed and observed<=resumed and resumed<unchanged
        and case when scenario='held' then unchanged<completed else completed<=resumed end
        from resident.rejoin""").fetchone() == (True,)
    # The original backend survived only in the held-lock case. Check the
    # backend that actually polled after SIGCONT, not the supervisor connection.
    assert db.execute("""select count(distinct p.session_id)=1 and
        bool_and((p.session_id=e.session_id)=(r.scenario='held'))
        from resident.polls p cross join resident.rejoin r cross join resident.events e
        where p.actor='primary' and p.action='empty' and p.stamp between r.resumed and r.unchanged
          and e.entry->>'status'='running' and e.entry->>'worker_id'='primary'
          and e.entry#>>'{payload,scope}'=%s""", (trial.WEEK,)).fetchone() == (True,)
    assert db.execute("""select count(*)=3 and count(distinct s.scope)=3
        from resident.period_outbox o join resident.snapshots s on o.snapshot_id=s.id
        where s.variant='public' and jsonb_array_length(o.intents)=2
          and o.job_key=o.intents#>>'{0,job_key}' and o.job_key=o.intents#>>'{1,job_key}'""").fetchone() == (True,)


def _fork_worker(open_db, case):
    # Fork before opening the supervisor's connection. Never share a PG handle.
    child = os.fork()
    if child:
        return child
    try:
        os.closerange(3, 1048576)
        sys.addaudithook(offline_transports)
        logging.disable(logging.CRITICAL)
        with open_db() as db:
            def hold():
                assert db.info.transaction_status.name == "IDLE"
                if case == "reconnect":
                    db.close()
                os.kill(os.getpid(), signal.SIGSTOP)

            trial.run(db, "primary", open_same=open_db, hold=hold)
    except BaseException as exc:
        print("REJOIN_WORKER_ERROR", type(exc).__name__, flush=True)
    # Neither a spontaneous return nor a worker exception is success. Only
    # the supervisor terminates this process after observing its resumed polls.
    os._exit(91)


def _primary(open_db, case, deadline):
    pid = _fork_worker(open_db, case)
    reaped = False

    def stopped():
        nonlocal reaped
        child, status = os.waitpid(pid, os.WUNTRACED | os.WNOHANG)
        if not child:
            return False
        reaped = os.WIFEXITED(status) or os.WIFSIGNALED(status)
        assert os.WIFSTOPPED(status) and os.WSTOPSIG(status) == signal.SIGSTOP
        return True

    try:
        race._wait(stopped, 48)
        with open_db() as db:
            _check_epoch(db, case)
            trial._partial(db)
            trial._preserved(db)
            assert db.execute("""update resident.rejoin set paused=clock_timestamp(),
                primary_session=pg_backend_pid() where paused is null""").rowcount == 1

            def recovered():
                if case == "reconnect":
                    return db.execute("select 1 from resident.rejoin where completed is not null").fetchone()
                return db.execute("""select 1 from resident.jobs where payload->>'scope'=%s
                    and status='queued' and worker_id='standby' and last_error='locked'""",
                    (trial.WEEK,)).fetchone()

            race._wait(recovered, min(102, deadline - time.monotonic() - 10))
            if case == "reconnect":
                race.ORIGINAL_VERIFY(db)
            before = _freeze(db)
            assert db.execute("""update resident.rejoin set resumed=clock_timestamp()
                where observed is not null and resumed is null""").rowcount == 1
            os.kill(pid, signal.SIGCONT)
            # The old poller must survive the usual five-second retry window.
            # End observation before the ten-second locked-job delay elapses.
            race._wait(lambda: _activity(db), 9)
            os.kill(pid, signal.SIGKILL)
            child, status = os.waitpid(pid, 0)
            reaped = True
            assert child == pid and os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL
            assert before == _freeze(db)
            assert db.execute("""select count(*) from resident.responses where actor='primary'
                and scope=%s and variant='public' and outcome='rejected'""", (trial.WEEK,)).fetchone() == (1,)
            _check_epoch(db, case)
            assert db.execute("""update resident.rejoin set unchanged=clock_timestamp()
                where resumed is not null and unchanged is null""").rowcount == 1
    finally:
        if not reaped:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(pid, 0)


def _standby(open_db, case, deadline):
    # Preload code during primary startup. No queue operation before the OS
    # stop has been acknowledged by the primary supervisor.
    sys.addaudithook(offline_transports)
    logging.disable(logging.CRITICAL)
    trial.daily._stage("worker")
    __import__("astor_worker")
    with open_db() as db:
        _check_epoch(db, case)
        race._wait(lambda: db.execute("select 1 from resident.rejoin where paused is not null").fetchone(),
                   min(52, deadline - time.monotonic() - 102))
        assert db.execute("""update resident.rejoin set observed=clock_timestamp(),
            standby_session=pg_backend_pid() where observed is null and paused is not null""").rowcount == 1
        trial.run(db, "standby", open_same=open_db)
        _check_epoch(db, case)
        assert db.execute("""update resident.rejoin set completed=clock_timestamp()
            where observed is not null and completed is null""").rowcount == 1


def run(connect, case, phase):
    """Called once per isolated process. Return None or raise on any mismatch."""
    if (not __debug__ or case not in DATABASES
            or phase not in ("prepare", "primary", "standby", "verify")):
        raise RuntimeError("invalid rejoin phase")
    deadline = time.monotonic() + 162
    name = DATABASES[case]

    def open_db():
        db = connect()
        if (not db.autocommit or db.info.dbname != name or db.info.server_version // 10000 != 17
                or db.info.transaction_status.name != "IDLE"):
            db.close()
            raise RuntimeError("isolated PG17 connection required")
        return db

    contexts = os.environ.get("EMLIS_CRON_CONTEXTS") or str(HERE.parents[1] / "stages")
    verify = race._held_verify if case == "held" else race.ORIGINAL_VERIFY
    with patch.dict(os.environ, EMLIS_CRON_CONTEXTS=contexts), patch.dict(trial.PINS), \
         patch.dict(trial.daily.PINS["worker"]), patch.object(race, "_own", open_db), \
         patch.multiple(trial, DB=name, _Store=race._Store, _verify=verify):
        race._stage()
        if phase == "primary":
            _primary(open_db, case, deadline)
        elif phase == "standby":
            _standby(open_db, case, deadline)
        else:
            with open_db() as db:
                if phase == "prepare":
                    _prepare(db, case)
                else:
                    _verify(db, case)
        assert time.monotonic() < deadline
