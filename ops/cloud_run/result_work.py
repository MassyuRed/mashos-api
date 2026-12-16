"""Durable handoff between the two PG17-backed trial services.

The consumer never regenerates a staged analysis. The witness table
contains only digests and execution facts. It is not a recovery input.
"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
from unittest.mock import patch

from psycopg.types.json import Jsonb

import rejoin_replay as link
import result_generate


def install(receiver):
    with receiver() as db:
        link._guard(db, {x[1] for x in link.DATABASES.values()})
        with db.transaction():
            db.execute(Path(__file__).with_name('result_store.sql').read_text())


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False,
                                     separators=(',', ':')).encode()).hexdigest()


def canonical(row):
    value = row.copy()
    value['updated_at'] = datetime.fromisoformat(value['updated_at']).astimezone(timezone.utc).isoformat()
    return value


async def next_request(job, row):
    # Run the worker's real standard -> deep dispatch decision. Its "done"
    # return is provisional; only the transaction in publish exposes a job.
    import astor_job_queue as queue
    import astor_worker as worker
    current = queue._row_to_job(job)
    stop = asyncio.Event()
    sent, acknowledged = [], []

    async def poll(**kw):
        return current

    async def claim(**kw):
        stop.set()
        assert kw['job_key'] == current.job_key
        return current

    async def generated(*, user_id, payload):
        assert user_id == row['target_user_id'] and payload == current.payload
        return dict(status='ok', scope=payload['scope'], source_hash=row['source_hash'],
                    snapshot_id=row['snapshot_id'])

    async def accept(**kw):
        assert kw['job_key'] == current.job_key
        acknowledged.append(current.job_key)
        return True

    async def maintenance(**kw):
        pass

    async def capture(**task):
        assert acknowledged == [current.job_key]
        sent.append(task)

    with patch.multiple(worker, fetch_next_queued_job=poll, claim_job=claim,
                        _run_worker_maintenance=maintenance, _handle_analyze_emotion_structure_standard_v1=generated,
                        mark_done_if_unchanged=accept, enqueue_job=capture, EMOTION_DEEP_ANALYSIS_ENABLED=True):
        await asyncio.wait_for(worker._aggregate_loop(stop), timeout=8)
    task, = sent
    check_next(job, task)
    return task


def check_next(job, task):
    req = job['payload']
    assert req['distribution_origin'] is True and req['distribution_key'] == '2026-11-01'
    key = 'analysis_emotion_structure_deep:' + job['user_id'] + ':' + req['scope'] + ':' + req['source_hash']
    assert task == dict(job_key=key, job_type='analyze_emotion_structure_deep_v1', user_id=job['user_id'],
                        payload=dict(trigger='analyze_emotion_structure_standard_v1', requested_at=req.get('requested_at'),
                                     scope=req['scope'], source_hash=req['source_hash'], distribution_origin=True,
                                     distribution_key=req['distribution_key']), priority=17)


def acquire(db, k, actor):
    return db.execute('select rehearsal.acquire(%s,%s)', (k, actor)).fetchone()[0]


def save(db, key, worker, attempt):
    return db.execute('select rehearsal.publish(%s,%s,%s)', (key, worker, attempt)).fetchone()[0]


def state(db, key):
    return db.execute('select to_jsonb(j) from public.astor_jobs j where job_key=%s', (key,)).fetchone()[0]


def result(db, key):
    # Check the job, result and durable downstream request share one commit.
    return db.execute("""select r.id::text,r.xmin::text,j.xmin::text,d.xmin::text,
                            to_jsonb(r)-array['id','job_key'],d.task,to_jsonb(j)
        from rehearsal.analysis_results r join rehearsal.next_jobs d on r.id=d.for_result
        join public.astor_jobs j on j.job_key=r.job_key where r.job_key=%s""", (key,)).fetchone()


def check_saved(item, digest):
    uid, a, b, c, row, task, job = item
    assert uid and a == b == c
    assert job['status'] == 'done' and job['finished_at'] and job['last_error'] is None
    assert row['target_user_id'] == job['user_id']
    assert row['snapshot_id'] == job['payload']['snapshot_id']
    assert row['source_hash'] == job['payload']['source_hash']
    assert fingerprint([canonical(row), task]) == digest
    check_next(job, task)
    return fingerprint(item)


def open_work(source, receiver, case, actor, sessions):
    with source() as src, receiver() as guard:
        rows = link._outbox(src)
        assert all(r[5] for r in rows)
        tasks = link._inspect(guard, rows, case, 2)
    for key, original, _ in tasks:
        db = receiver()
        sessions.append(db)
        link._guard(db, {link.DATABASES[case][1]})
        assert acquire(db, key, actor) == 'generate'
        job = state(db, key)
        assert job['attempts'] == 1 and job['payload'] == original['payload']
        row = result_generate.generate(source, job)
        task = asyncio.run(next_request(job, row))
        digest = fingerprint([canonical(row), task])
        with db.transaction():
            db.execute("""insert into rehearsal.pending(job_key,original_request,result,next_job)
                values(%s,%s,%s,%s)""", (key, Jsonb(job['payload']), Jsonb(row), Jsonb(task)))
            db.execute("""insert into rehearsal.witness(job_key,digest,original_owner,backend,original_attempt)
                values(%s,%s,%s,pg_backend_pid(),1)""", (key, digest, actor))
        # Check invalid ownership, routing and snapshot changes before the
        # destructive test. Each mutation is confined to a rollback-only probe.
        assert save(db, key, actor, 2) == 'rejected'
        assert save(db, key, 'wrong', 1) == 'rejected'
        with db.transaction(force_rollback=True):
            db.execute("""update rehearsal.pending set next_job=next_job#-'{payload,distribution_key}'
                       where job_key=%s""", (key,))
            assert save(db, key, actor, 1) == 'rejected'
        with db.transaction(force_rollback=True):
            db.execute("""update rehearsal.pending set result=result-'snapshot_id' where job_key=%s""", (key,))
            assert save(db, key, actor, 1) == 'rejected'
        db.execute('begin')
        assert save(db, key, actor, 1) == 'saved'
        check_saved(result(db, key), digest)
        if case == 'held':
            db.execute('commit')
        else:
            assert db.info.transaction_status.name == 'INTRANS'
        # In both scenarios the session and its lock stay live until SIGKILL.
        # Do not send a completion acknowledgement to the supervisor.


def observe(receiver, case):
    with receiver() as db:
        evidence = db.execute("select job_key,digest,backend from rehearsal.witness order by job_key").fetchall()
        assert len(evidence) == len(set(x[2] for x in evidence)) == 3
        for key, digest, pid in evidence:
            assert acquire(db, key, 'probe') == 'busy'
            job = state(db, key)
            item = result(db, key)
            if case == 'reconnect':
                assert not item and job['status'] == 'running'
                assert db.execute("""select count(*) from pg_stat_activity
                    where pid=%s and datname=current_database() and state='idle in transaction'
                    and xact_start is not null""", (pid,)).fetchone() == (1,)
                assert db.execute("""select writer_pid from rehearsal.pending where job_key=%s""",
                                  (key,)).fetchone() == (pid,)
                proof = 'pending'
            else:
                proof = check_saved(item, digest)
            assert db.execute("""update rehearsal.witness set observed=%s
                   where job_key=%s and observed is null""", (proof, key)).rowcount == 1


def recover(receiver, case, actor):
    # No queue edit or wake-up from the supervisor. PostgreSQL releases
    # ownership when the old process dies. Recovery consumes pending rows.
    with receiver() as view:
        keys = [r[0] for r in view.execute('select job_key from public.astor_jobs order by job_key')]
        assert len(keys) == 3
    deadline = time.monotonic() + 35
    for key in keys:
        with receiver() as db:
            db.execute("set statement_timeout='8s'")
            while (status := acquire(db, key, actor)) == 'busy':
                assert time.monotonic() < deadline
                time.sleep(.2)
            if status == 'resume':
                claimed = state(db, key)
                assert claimed['attempts'] == 2 and claimed['worker_id'] == actor
                assert save(db, key, actor, 1) == 'rejected'
                with receiver() as other:
                    assert acquire(other, key, 'racer') == 'busy'
                    assert save(other, key, actor, 2) == 'rejected'
                assert save(db, key, actor, 2) == 'saved'
            else:
                assert status == 'done'
            # Read the independent evidence only after deciding how to settle.
            digest, old, before = db.execute("""select digest,original_owner,observed
                from rehearsal.witness where job_key=%s""", (key,)).fetchone()
            proof = check_saved(result(db, key), digest)
            assert (status, before) == (('resume','pending') if case == 'reconnect' else ('done',proof))
            assert save(db, key, old, 1) == 'done' and save(db, key, actor, 2) == 'done'
            assert proof == fingerprint(result(db, key))
            assert db.execute("""update rehearsal.witness set recovered=%s where job_key=%s
                              and recovered is null""", (proof, key)).rowcount == 1


def verify(source, receiver, case):
    with source() as src, receiver() as db:
        rows = link._outbox(src)
        assert all(r[5] for r in rows)
        assert db.execute("""select (select count(*) from rehearsal.analysis_results),
            (select count(*) from rehearsal.next_jobs),(select count(*) from public.astor_jobs),
            (select count(*) from rehearsal.pending),(select count(*) from rehearsal.analysis_review),
            (select count(*) from rehearsal.witness)""").fetchone() == (3,3,3,0,0,3)
        for key, intents, scope, sid, digest, *_ in rows:
            expected, before, after, old = db.execute("""select digest,observed,recovered,original_owner
                from rehearsal.witness where job_key=%s""", (key,)).fetchone()
            saved = result(db, key)
            assert check_saved(saved, expected) == after
            assert before == ('pending' if case == 'reconnect' else after)
            job = saved[-1]
            assert job['attempts'] == (2 if case == 'reconnect' else 1)
            assert (job['worker_id'] == old) == (case == 'held')
            assert job['payload']['scope'] == scope and job['payload']['snapshot_id'] == sid
            assert job['payload']['source_hash'] == digest
            assert acquire(db, key, 'late') == 'done'
            assert db.execute('select public.emlis_reserve_period_analysis(%s)',
                              (Jsonb(intents[::-1]),)).fetchone() == ('duplicate',)
            assert result(db, key) == saved
        assert link._outbox(src) == rows
    counts = 'rolled_back=3 preserved=0' if case == 'reconnect' else 'rolled_back=0 preserved=3'
    print('RESULT_SAVED_OK', case, counts, 'results=3 downstream=3', flush=True)
