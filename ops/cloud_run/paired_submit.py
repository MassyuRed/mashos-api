"""Exercise an atomic outbox-to-queue handoff on the isolated PG17 fixture.

The original producer callbacks carry only half the request. Only the pair
persisted by resident.keep_period_analysis can publish a claimable job.
"""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from threading import Barrier

from psycopg import errors
from psycopg.types.json import Jsonb

import rejoin_replay as link


def prepare(receiver):
    with receiver() as db:
        link._guard(db, {pair[1] for pair in link.DATABASES.values()})
        with db.transaction():
            db.execute("create temp table emlis_pair_init(id int) on commit drop")
            db.execute(Path(__file__).with_suffix(".sql").read_text())


def _request(target, tasks):
    return target.execute("select public.emlis_reserve_period_analysis(%s)", (Jsonb(tasks),)).fetchone()[0]


def _deliver(db, target, pool, row, reverse, cut, observed):
    """One request, one matching receipt, one conditional confirmation.

    observed records the receiver's actions for the trial only. No sender
    decision depends on those records, including when the socket closes.
    """
    key, intents = row[:2]
    tasks = intents[::-1] if reverse else intents
    request = json.dumps(tasks, sort_keys=True, separators=(",", ":")).encode()
    try:
        ack = link._exchange(pool, target, request, cut, observed)
    except link._Disconnected:
        if cut is None:
            raise
        return None
    if ack not in ("created", "duplicate"):
        raise RuntimeError("whole reservation not acknowledged")
    changed = db.execute("""update resident.period_outbox set confirmed_at=clock_timestamp()
        where job_key=%s and intents=%s and confirmed_at is null""", (key, Jsonb(intents))).rowcount
    if changed == 0:
        if db.execute("""select confirmed_at is not null and intents=%s
            from resident.period_outbox where job_key=%s""", (Jsonb(intents), key)).fetchone() != (True,):
            raise RuntimeError("outbox changed during confirmation")
    return changed


def _controls(target, pair):
    """No invalid pair or direct single-leg insert may reach a consumer."""
    material, route = pair
    payload = route["payload"]
    other = dict(route, payload=dict(payload, source_hash="0" * 64))
    deep = dict(snapshot_id="00000000-0000-4000-8000-000000000001", source_hash=payload["source_hash"])
    for invalid in ([material], [route], [material, material], [route, route], pair + [route],
                    [material, other], [material, dict(route, job_key="wrong")],
                    [material, dict(route, user_id=deep["snapshot_id"])],
                    [material, dict(route, payload=dict(payload, distribution_key=None))],
                    [material, dict(route, payload=dict(payload, distribution_origin=None))],
                    [material, dict(route, payload=dict(payload, recover_deep_alignment=deep))]):
        try:
            with target.transaction(force_rollback=True):
                _request(target, invalid)
        except errors.RaiseException:
            continue
        raise AssertionError("accepted conflicting inputs")
    for task in pair:
        try:
            with target.transaction(force_rollback=True):
                target.execute("""insert into public.astor_jobs(job_key,job_type,user_id,payload)
                    values(%s,%s,%s,%s)""", (task["job_key"], task["job_type"], task["user_id"],
                                             Jsonb(task["payload"])))
        except errors.CheckViolation as exc:
            assert exc.diag.constraint_name == "standard_requires_pair"
            continue
        raise AssertionError("inserted an incomplete job")


def _hidden(reader):
    assert not link._queue(reader)
    assert reader.execute("""update public.astor_jobs set status='running', attempts=attempts+1
        where status='queued' and run_after<=clock_timestamp()""").rowcount == 0


def _race(source, receiver, case, rows, cut):
    """Two independent senders, both holding the same unconfirmed outbox."""
    gate = Barrier(2, timeout=16)

    def client(side):
        with source() as db, receiver() as target, ThreadPoolExecutor(max_workers=1) as pool:
            link._guard(db, {link.DATABASES[case][0]})
            link._guard(target, {link.DATABASES[case][1]})
            target.execute("set statement_timeout='12s'")
            pending = link._outbox(db)
            assert pending == rows
            results = []
            for row in pending:
                gate.wait()
                observed = []
                reverse = case == "held"
                if cut is None and side == 1:
                    reverse = not reverse
                changed = _deliver(db, target, pool, row, reverse, cut, observed)
                state, = observed
                results.append((state, changed))
            return results

    with ThreadPoolExecutor(max_workers=2) as clients:
        left, right = list(clients.map(client, (0, 1)))
    for a, b in zip(left, right, strict=True):
        if cut == "after":
            assert sorted((a, b)) == [("created", None), ("duplicate", None)]
        else:
            assert sorted((a, b)) == [("duplicate", 0), ("duplicate", 1)]


def _existing(target, queue, row):
    """Replays never rewrite a queued, running or completed reservation."""
    key, pair = row[:2]
    material, route = pair
    conflicting = dict(route, payload=dict(route["payload"], distribution_key="2026-11-02"))
    with target.transaction(force_rollback=True):
        for status in ("queued", "running", "done"):
            if status != "queued":
                assert target.execute("""update public.astor_jobs set status=%s,worker_id='fixture',
                    attempts=1, started_at=clock_timestamp() where job_key=%s""", (status, key)).rowcount == 1
            sql = "select xmin::text,to_jsonb(j) from public.astor_jobs j where job_key=%s"
            before = target.execute(sql, (key,)).fetchone()
            assert _request(target, pair[::-1]) == "duplicate"
            assert link.snapshot._submit(target, queue, pair) == ["duplicate", "duplicate"]
            assert _request(target, [material, conflicting]) == "review"
            assert _request(target, conflicting) == "review"
            assert target.execute(sql, (key,)).fetchone() == before
        assert target.execute("select 1 from rehearsal.analysis_review where job_key=%s", (key,)).fetchone()


def run(source, receiver, case):
    import astor_job_queue as queue

    sender_name, target_name = link.DATABASES[case]
    with source() as db, receiver() as reader, receiver() as target, ThreadPoolExecutor(max_workers=1) as pool:
        link._guard(db, {sender_name})
        link._guard(reader, {target_name})
        link._guard(target, {target_name})
        assert reader.info.backend_pid != target.info.backend_pid
        rows = link._outbox(db)
        assert all(row[5] is None for row in rows)
        _controls(target, rows[0][1])
        _hidden(reader)
        for row in rows:
            _, pair, scope = row[:3]
            callbacks = [item for item, in db.execute(
                "select item from resident.requests where scope=%s order by source", (scope,))]
            for actual, task in zip(callbacks, pair, strict=True):
                payload = dict(actual["payload"], requested_at=task["payload"]["requested_at"])
                assert dict(actual, payload=payload) == task
            for task in (callbacks if case == "reconnect" else callbacks[::-1]):
                assert link.snapshot._submit(target, queue, [task]) == ["review"]
                _hidden(reader)
            observed = []
            assert _deliver(db, target, pool, row, case == "held", "before", observed) is None
            assert not observed
            # Drop the receiving database connection after the insert but
            # before commit. A separate consumer must see no claimable work.
            interrupted = receiver()
            try:
                link._guard(interrupted, {target_name})
                interrupted.execute("begin")
                assert _request(interrupted, pair if case == "reconnect" else pair[::-1]) == "created"
                assert len(link._queue(interrupted)) == 1
                _hidden(reader)
            finally:
                interrupted.close()
            _hidden(reader)
        assert link._outbox(db) == rows

    _race(source, receiver, case, rows, "after")
    with source() as db, receiver() as target:
        link._guard(db, {sender_name})
        link._guard(target, {target_name})
        assert link._outbox(db) == rows
        stored = link._inspect(target, rows, case, 2)
        for row in rows:
            _existing(target, queue, row)
        assert link._queue(target) == stored

    _race(source, receiver, case, rows, None)
    with source() as db, receiver() as target, ThreadPoolExecutor(max_workers=1) as pool:
        link._guard(db, {sender_name})
        link._guard(target, {target_name})
        final = link._outbox(db)
        assert [r[:5] for r in final] == [r[:5] for r in rows] and all(r[5] for r in final)
        for _, pair, scope, *_ in final:
            callbacks = [item for item, in db.execute(
                "select item from resident.requests where scope=%s order by source", (scope,))]
            assert len(callbacks) == 2
            assert link._submit(queue, pool, target, callbacks, None)[0] == ["duplicate", "duplicate"]
        assert link._outbox(db) == final and link._inspect(target, final, case, 2) == stored
    print("PAIRED_SUBMIT_OK", case, "early=0 queued=3 confirmed=3 stable=3", flush=True)
