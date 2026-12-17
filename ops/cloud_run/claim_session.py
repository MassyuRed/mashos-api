"""Disposable PG17 claims. Never deliver a reply to an external service."""
from collections import Counter
from pathlib import Path
import time
from uuid import uuid4

import psycopg
from rejoin_entry import CONTROL

CHANNEL = {"emlis_initial_take": "initial", "emlis_effect_take": "effect"}
ITEMS = ("reply", "map", "ingest", "snapshot", "ranking", "account", "global")
SQL = "select recovery_model.take_once(%s,%s,%s)"
WIRE_SQL = b"select recovery_model.take_once($1::uuid,$2::uuid,$3::text)"


def prepare(db):
    assert __debug__ and db.info.dbname == CONTROL and db.autocommit and db.info.server_version // 10000 == 17
    db.execute((Path(__file__).parent / "tests/claim_recovery.sql").read_text(encoding="utf8"))


def drop_result(wire, observer, params, expected):
    """Send in autocommit, witness commit elsewhere, close before reading ANY reply."""
    assert wire.autocommit and observer.autocommit and wire.info.backend_pid != observer.info.backend_pid
    pid = wire.info.backend_pid
    wire.pgconn.send_query_params(WIRE_SQL, [str(x).encode("ascii") for x in params])
    deadline = time.monotonic() + 6
    while wire.pgconn.flush():
        assert time.monotonic() < deadline
        time.sleep(.005)
    # Never fetch the assignment, token or input ID on either connection here.
    while time.monotonic() < deadline:
        row = observer.execute("""
            select last_pid,resumed from recovery_model.claim_receipts
            where request_id=%s and process=%s and channel=%s and input_id is not null
        """, params).fetchone()
        if row == (pid, expected):
            wire.close()
            assert wire.closed
            raise ConnectionResetError("lost take response")
        time.sleep(.025)
    raise AssertionError("no independent commit witness")


class ClaimPoll:
    """Retry only a take, with the same request nonce and same worker process."""
    def __init__(self, connect, process):
        self.connect = connect
        self.process = process
        self.delivered = Counter()

    def take(self, observer, name):
        channel = CHANNEL[name]
        # Only this single-worker synthetic trial selects where to inject loss.
        # Leave an empty queue alone, so no fault is spent on an idle result.
        probe = ("select exists(select from recovery_model.jobs where state='queued' and ready_at is not null)"
                 if channel == "initial" else
                 "select exists(select from recovery_model.effects where state='pending' and available_at<=clock_timestamp())")
        if observer.execute(probe).fetchone() != (True,):
            return None
        width = 1 if channel == "initial" else 6
        ordinal = self.delivered[channel] // width
        losses = 2 if ordinal == 0 else 1 if ordinal < 4 else 0
        params = (uuid4(), self.process, channel)
        backends = set()
        for attempt in range(4):
            try:
                with self.connect(CONTROL) as wire:
                    assert wire.info.dbname == CONTROL and wire.autocommit and wire.info.server_version // 10000 == 17
                    wire.execute("set role service_role")
                    wire.execute("set time zone 'UTC'")
                    wire.execute("set statement_timeout='10s'")
                    assert wire.info.backend_pid not in backends
                    backends.add(wire.info.backend_pid)
                    if attempt < losses:
                        drop_result(wire, observer, params, attempt)
                    result, = wire.execute(SQL, params).fetchone()
                assert result
                self.delivered[channel] += 1
                return result
            except (ConnectionError, psycopg.OperationalError) as exc:
                if isinstance(exc, psycopg.OperationalError) and exc.sqlstate and not (
                        exc.sqlstate.startswith("08") or exc.sqlstate in ("57P01", "57P02")):
                    raise
                if attempt == 3:
                    raise
                time.sleep(.05 * (attempt + 1))
        raise AssertionError("unreachable")


def stats(db, total):
    """Cross-check every input, owner, kind and completion against the DB history."""
    rows = db.execute("""
        select r.input_id, r.item, r.resumed, r.first_pid<>r.last_pid,
               ceil(extract(epoch from (r.resumed_at-r.taken_at))*1000)::int,
               r.taken_at<=coalesce(r.resumed_at,r.taken_at)
                 and coalesce(r.resumed_at,r.taken_at)<r.deadline
                 and coalesce(r.resumed_at,r.taken_at)<=m.finished
        from recovery_model.claim_receipts r
        join recovery_model.soak_worker w on w.process=r.process and not w.replaced
        join recovery_model.soak_records s on s.owner_id=r.owner_id and s.input_id=r.input_id
        join recovery_model.soak_marks m on m.input_id=r.input_id and r.item=m.item
    """).fetchall()
    claims, = db.execute("select count(*) from recovery_model.claim_receipts").fetchone()
    assert claims == len(rows) == len({row[:2] for row in rows}) == 7 * total
    assert all(valid and (bool(n) == changed == (ms is not None)) for _,_,n,changed,ms,valid in rows)
    expected = Counter({2:1, 1:min(total,4)-1, 0:max(0,total-4)})
    for item in ITEMS:
        assert Counter(r[2] for r in rows if r[1] == item) == expected
    return dict(claims=claims, recovered=sum(bool(r[2]) for r in rows), cuts=sum(r[2] for r in rows),
                resume_ms=max((r[4] or 0) for r in rows))
