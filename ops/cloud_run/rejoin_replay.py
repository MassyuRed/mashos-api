"""Offline PG17 replay through a real, private, one-request Unix stream.

The outbox and the reservation queue commit independently. Only complete
acknowledgements delivered to the caller may confirm an outbox row. Server
observations are used solely for the assertions after each disconnection.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from hashlib import sha256
import json
from pathlib import Path
import socket
from unittest.mock import patch

import httpx
from psycopg.types.json import Jsonb

import failover_snapshot as snapshot
import resident_loop as trial


DATABASES = {
    "reconnect": ("emlis_disposable_loop", "emlis_disposable_snapshot"),
    "held": ("emlis_disposable_held", "emlis_disposable_held_snapshot"),
}
ACCEPTED = {"created", "merged", "duplicate"}
PERIODS = {trial.DAY, trial.WEEK, trial.MONTH}


def _guard(db, names):
    if (not __debug__ or not db.autocommit or db.info.server_version // 10000 != 17
            or db.info.dbname not in names or db.info.transaction_status.name != "IDLE"
            or db.execute("select current_database()").fetchone() != (db.info.dbname,)):
        raise RuntimeError("isolated period replay database required")


def prepare(receiver):
    with (receiver() if callable(receiver) else nullcontext(receiver)) as db:
        _guard(db, {names[1] for names in DATABASES.values()})
        with db.transaction():
            db.execute("create schema rehearsal")
            db.execute("create temp table emlis_snapshot_trial(id int) on commit drop")
            db.execute(Path(trial.__file__).with_name("rejoin_receiver.sql").read_text())


def _read(stream):
    data = bytearray()
    while block := stream.recv(4096):
        data.extend(block)
        if len(data) > 16384:
            raise ValueError("oversized fixture message")
    return bytes(data)


def _serve(peer, target, drop, observed):
    with peer:
        request = _read(peer)
        row = json.loads(request)
        result, = target.execute("select public.emlis_reserve_period_analysis(%s)",
                                 (Jsonb(row),)).fetchone()
        assert target.autocommit and target.info.transaction_status.name == "IDLE"
        observed.append(result)
        if drop:
            return  # Close the actual stream after PG committed, without a reply.
        peer.sendall(json.dumps([sha256(request).hexdigest(), result]).encode())


class _Disconnected(ConnectionError):
    pass


def _exchange(pool, target, request, cut, observed):
    client, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    with client, peer:
        client.settimeout(20)
        peer.settimeout(20)
        if cut == "before":
            peer.close()
            try:
                client.sendall(request)
            except (BrokenPipeError, ConnectionResetError) as exc:
                raise _Disconnected("closed before request") from exc
            raise AssertionError("write to closed peer succeeded")
        response = pool.submit(_serve, peer, target, cut == "after", observed)
        client.sendall(request)
        client.shutdown(socket.SHUT_WR)
        raw = _read(client)
        response.result(timeout=20)  # An adapter failure must not look like a lost ACK.
    if not raw:
        raise _Disconnected("EOF before acknowledgement")
    digest, state = json.loads(raw)
    if digest != sha256(request).hexdigest() or state not in ACCEPTED:
        raise RuntimeError("invalid reservation acknowledgement")
    return state


def _submit(queue, pool, target, tasks, cut):
    observed, delivered = [], []

    async def rpc(name, params, *, timeout):
        assert name == "emlis_reserve_period_analysis" and set(params) == {"p_row"}
        request = json.dumps(params["p_row"], sort_keys=True, separators=(",", ":")).encode()
        fault = "before" if cut == 0 else "after" if cut == len(delivered) + 1 else None
        state = _exchange(pool, target, request, fault, observed)
        delivered.append(state)
        return httpx.Response(200, json=state)

    async def send():
        for task in tasks:
            await queue.enqueue_job(**task)

    with patch.multiple(queue, ensure_supabase_config=lambda: None, sb_post_rpc=rpc,
                        sb_get=snapshot._forbid, sb_patch=snapshot._forbid, sb_post=snapshot._forbid):
        try:
            asyncio.run(send())
        except _Disconnected as exc:
            assert cut is not None and len(delivered) == max(0, cut - 1)
            assert str(exc) == ("closed before request" if cut == 0 else "EOF before acknowledgement")
            return None, observed
    assert cut is None and len(delivered) == len(tasks) and delivered == observed
    return delivered, observed


def _outbox(db):
    rows = db.execute("""select o.job_key,o.intents,s.scope,s.id::text,s.item->>'source_hash',
            o.confirmed_at,o.xmin::text
        from resident.period_outbox o join resident.snapshots s on o.snapshot_id=s.id
        where s.variant='public' and s.item->>'user_id'=%s order by o.job_key""",
        (trial.daily.OWNER,)).fetchall()
    assert db.execute("select count(*) from resident.period_outbox").fetchone() == (3,)
    assert len(rows) == 3 and {r[2] for r in rows} == PERIODS
    for key, pair, scope, sid, digest, _, _ in rows:
        a, b = pair
        assert key == f"analysis_emotion_structure_standard:{trial.daily.OWNER}:{scope}:{digest}"
        for task in pair:
            assert task["job_key"] == key and task["user_id"] == trial.daily.OWNER
            assert task["job_type"] == "analyze_emotion_structure_standard_v1" and task["priority"] == 18
            assert task["payload"]["scope"] == scope and task["payload"]["source_hash"] == digest
        assert a["payload"]["trigger"] == "material_snapshot_emotion_period" and a["payload"]["snapshot_id"] == sid
        assert b["payload"]["trigger"] == trial.JOB and b["payload"]["distribution_origin"] is True
        assert b["payload"]["distribution_key"] == "2026-11-01"
    return rows


def _queue(db):
    assert not db.execute("select 1 from rehearsal.analysis_review").fetchone()
    return db.execute("select job_key,to_jsonb(j),xmin::text from public.astor_jobs j order by job_key").fetchall()


def _inspect(db, rows, case, received):
    state = _queue(db)
    if not received:
        assert not state
        return state
    assert len(state) == 3
    for (key, pair, *_), (stored, job, _) in zip(rows, state, strict=True):
        first, second = pair if case == "reconnect" else pair[::-1]
        expected = first["payload"].copy()
        if received == 2:
            expected.update({k: v for k, v in second["payload"].items()
                             if k not in ("requested_at", "trigger")})
        assert key == stored and job["payload"] == expected
        assert job["user_id"] == first["user_id"] and job["job_type"] == first["job_type"]
        assert job["priority"] == first["priority"] and job["status"] == "queued"
        assert job["worker_id"] is None and job["attempts"] == 0 and job["max_attempts"] == 8
    return state


def run(source, receiver, case):
    import astor_job_queue as queue

    sender_name, target_name = DATABASES[case]
    initial, stored = None, []
    # Each scope traverses all three disconnect points. The second scenario
    # reverses producer order, so either producer may create the reservation.
    for cut, expected in ((0, []), (1, ["created"]), (2, ["duplicate", "merged"]),
                          (None, ["duplicate", "duplicate"])):
        with source() as db, receiver() as target, ThreadPoolExecutor(max_workers=1) as pool:
            _guard(db, {sender_name})
            _guard(target, {target_name})
            rows = _outbox(db)
            if initial is None:
                initial = rows
                assert all(row[5] is None for row in initial)
            assert rows == initial and _queue(target) == stored
            for key, intents, *_ in rows:
                tasks = intents if case == "reconnect" else intents[::-1]
                ack, observed = _submit(queue, pool, target, tasks, cut)
                assert observed == expected
                if ack is not None:
                    assert len(ack) == 2 and all(s in ACCEPTED for s in ack)
                    assert db.execute("""update resident.period_outbox set confirmed_at=clock_timestamp()
                        where job_key=%s and intents=%s and confirmed_at is null""",
                        (key, Jsonb(intents))).rowcount == 1
            current = _inspect(target, rows, case, cut if cut is not None else 2)
            if cut is None:
                assert current == stored  # Duplicate submissions must not update a queue version.
            else:
                assert _outbox(db) == initial  # No confirmation from the receiver's private observations.
            stored = current

    # Reopen both databases and compare the live producers to the recovered
    # reservations. The replay path above never needed those volatile calls.
    with source() as db, receiver() as target, ThreadPoolExecutor(max_workers=1) as pool:
        _guard(db, {sender_name})
        _guard(target, {target_name})
        final = _outbox(db)
        assert [r[:5] for r in final] == [r[:5] for r in initial] and all(r[5] for r in final)
        assert not db.execute("select 1 from resident.period_outbox where confirmed_at is null").fetchone()
        assert _inspect(target, final, case, 2) == stored
        for _, intents, scope, *_ in final:
            callbacks = [r for r, in db.execute(
                "select item from resident.requests where scope=%s order by source", (scope,))]
            assert len(callbacks) == 2
            for actual, task in zip(callbacks, intents, strict=True):
                payload = dict(actual["payload"], requested_at=task["payload"]["requested_at"])
                assert dict(actual, payload=payload) == task
            ack, _ = _submit(queue, pool, target, callbacks, None)
            assert ack == ["duplicate", "duplicate"]
        assert _outbox(db) == final and _queue(target) == stored
    print("REJOIN_RESERVATIONS_OK", case, "before=3 after_first=3 after_both=3 queued=3 confirmed=3 stable=3",
          flush=True)
