"""Local-only test for concurrent replay after a committed, unacknowledged request."""
import asyncio
import hashlib
import json
import os
import socket
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from psycopg.types.json import Jsonb

import rejoin_replay as link


def claim(db, key, pair):
    return db.execute("""update resident.period_outbox set confirmed_at=clock_timestamp()
        where job_key=%s and intents=%s and confirmed_at is null returning xmin::text,confirmed_at""",
        (key, Jsonb(pair))).fetchall()


def rendezvous(pipe):
    pipe.sendall(b'R')
    assert pipe.recv(1) == b'R'


def sender(source, receiver, case, pipe, side):
    import astor_job_queue as queue
    with source() as db, receiver() as target, ThreadPoolExecutor(max_workers=1) as pool:
        link._guard(db, {link.DATABASES[case][0]})
        link._guard(target, {link.DATABASES[case][1]})
        assert db.execute("select inet_server_addr()=inet '127.0.0.1'").fetchone() == (True,)
        pending = link._outbox(db)
        assert all(r[5] is None for r in pending)
        rendezvous(pipe)
        for key, pair, scope, *_ in pending:
            tasks = pair if (case == 'reconnect') == (side == 'a') else pair[::-1]
            # Both clients pulled the same item. For one period one client
            # loses the final acknowledgement again. For the next, both
            # reach the conditional sender update together. For the third
            # they both see a broken link and must leave the item pending.
            cut = None
            if scope == link.trial.DAY and side == 'a':
                cut = 2
            elif scope == link.trial.MONTH:
                cut = 2
            rendezvous(pipe)
            ack, _ = link._submit(queue, pool, target, tasks, cut)
            rendezvous(pipe)
            if cut is not None:
                assert ack is None
            else:
                assert ack and len(ack) == 2 and all(r in link.ACCEPTED for r in ack)
                changed = claim(db, key, pair)
                assert len(changed) <= 1
                if not changed:
                    assert scope == link.trial.WEEK
                    assert db.execute("""select confirmed_at is not null and intents=%s
                        from resident.period_outbox where job_key=%s""", (Jsonb(pair), key)).fetchone() == (True,)
            rendezvous(pipe)


def verify_replies():
    request = b'{"job_key":"isolated-test","version":2}'
    valid = hashlib.sha256(request).hexdigest()
    stale = hashlib.sha256(request[:-2] + b'1}').hexdigest()
    rejected = [
        json.dumps([stale, 'created']).encode(),
        json.dumps([valid, 'created']).encode()[:-1],
        json.dumps([valid, 'review']).encode(),
        json.dumps([valid, 'error']).encode(),
        b'', b'{}', b'X' * 16900, json.dumps([valid, 'merged', 1]).encode(),
    ]

    def exchange(content):
        def reply(peer, *args):
            with peer:
                assert link._read(peer) == request
                if content:
                    peer.sendall(content)
        with patch.object(link, '_serve', reply):
            return link._exchange(pool, None, request, None, [])

    with ThreadPoolExecutor(max_workers=1) as pool:
        for content in rejected:
            try:
                exchange(content)
            except (RuntimeError, ValueError, link._Disconnected):
                continue
            raise AssertionError('unexpected confirmation')
        for expected in ('created', 'merged', 'duplicate'):
            assert exchange(json.dumps([valid, expected]).encode()) == expected
    print('REJOIN_REPLY_CHECK_OK rejected=8 accepted=3', flush=True)


async def observe_followup(queue, running):
    """Inspect only the next request produced by the worker after mock success."""
    import astor_worker as worker
    job = queue._row_to_job(running)
    assert job.status == 'running' and job.attempts == 1
    stop = asyncio.Event()
    calls = []

    async def poll(**kw):
        return job

    async def claim(**kw):
        stop.set()
        return job

    async def result(*, user_id, payload):
        assert user_id == job.user_id and payload == job.payload
        return dict(status='ok', scope=payload['scope'], source_hash=payload['source_hash'])

    async def done(**kw):
        return True

    async def capture(**task):
        calls.append(task)

    with patch.multiple(worker, fetch_next_queued_job=poll, claim_job=claim,
                        _run_worker_maintenance=done, _handle_analyze_emotion_structure_standard_v1=result,
                        mark_done_if_unchanged=done, enqueue_job=capture, EMOTION_DEEP_ANALYSIS_ENABLED=True):
        await asyncio.wait_for(worker._aggregate_loop(stop), timeout=5)
    task, = calls
    assert task['job_type'] == 'analyze_emotion_structure_deep_v1'
    assert task['user_id'] == job.user_id and task['payload']['scope'] == job.payload['scope']
    assert task['payload']['source_hash'] == job.payload['source_hash']
    return (task['payload']['distribution_origin'], task['payload']['distribution_key'])


def exercise_visibility(receiver, queue, rows, case):
    """Compare separate commits and a shared transaction using independent readers.

    Use new synthetic keys so the exact queue and confirmation versions from
    the preceding test are still available. A claim is a SQL state change only.
    This is a comparison, not a replacement worker or production RPC.
    """
    def fixture(pair, mode):
        digest = hashlib.sha256((mode + ':' + pair[0]['job_key']).encode()).hexdigest()
        tasks = []
        for task in pair:
            payload = dict(task['payload'], source_hash=digest)
            if payload.get('recover_deep_alignment'):
                payload['recover_deep_alignment'] = dict(payload['recover_deep_alignment'], source_hash=digest)
            key = task['job_key'].rsplit(':', 1)[0] + ':' + digest
            tasks.append(dict(task, job_key=key, payload=payload))
        return tasks if case == 'reconnect' else tasks[::-1]

    def take(db, key):
        return db.execute("""update public.astor_jobs
            set status='running', worker_id='reader', attempts=attempts+1,
                started_at=clock_timestamp(), updated_at=clock_timestamp()
            where job_key=%s and status='queued' and run_after<=clock_timestamp() and attempts=0
            returning payload""", (key,)).fetchall()

    def version(db, key):
        return db.execute("select xmin::text,to_jsonb(j) from public.astor_jobs j where job_key=%s",
                          (key,)).fetchone()

    with receiver() as writer, receiver() as reader:
        for db in (writer, reader):
            link._guard(db, {link.DATABASES[case][1]})
            assert db.info.hostaddr == '127.0.0.1' and db.info.user == 'fixture'
            db.execute("set statement_timeout='4s'")
        assert writer.info.backend_pid != reader.info.backend_pid
        for _, pair, *_ in rows:
            tasks = fixture(pair, 'separate')
            key = tasks[0]['job_key']
            assert link.snapshot._submit(writer, queue, tasks[:1], lost=True) == ['created']
            assert take(reader, key) == [(tasks[0]['payload'],)]
            running = version(reader, key)
            for _ in range(2):
                assert link.snapshot._submit(writer, queue, tasks[1:]) == ['review']
            assert version(reader, key) == running
            route = asyncio.run(observe_followup(queue, running[1]))
            assert route == ((False, None) if case == 'reconnect' else (True, '2026-11-01'))
            assert reader.execute("""select seen_status, intent from rehearsal.analysis_review
                where job_key=%s""", (key,)).fetchall() == [
                ('running', {k: v for k, v in tasks[1]['payload'].items() if k != 'requested_at'})]

            tasks = fixture(pair, 'together')
            key = tasks[0]['job_key']
            # Drop a real local client with an uncommitted insert. PostgreSQL
            # must release the unique key so a fresh connection can retry.
            interrupted = receiver()
            try:
                link._guard(interrupted, {link.DATABASES[case][1]})
                assert interrupted.info.hostaddr == '127.0.0.1' and interrupted.info.user == 'fixture'
                interrupted.execute('begin')
                assert link.snapshot._submit(interrupted, queue, tasks[:1]) == ['created']
                assert version(reader, key) is None and not take(reader, key)
            finally:
                interrupted.close()
            assert version(reader, key) is None
            with writer.transaction():
                assert link.snapshot._submit(writer, queue, tasks[:1]) == ['created']
                assert version(reader, key) is None and not take(reader, key)
                assert link.snapshot._submit(writer, queue, tasks[1:]) == ['merged']
                assert version(reader, key) is None and not take(reader, key)
            expected = dict(tasks[0]['payload'])
            expected.update({k: v for k, v in tasks[1]['payload'].items() if k not in ('requested_at', 'trigger')})
            assert take(reader, key) == [(expected,)] and not take(reader, key)
            running = version(reader, key)
            # Replay both after the response was ignored and a different client has already claimed.
            with writer.transaction():
                assert link.snapshot._submit(writer, queue, tasks) == ['duplicate', 'duplicate']
            assert version(reader, key) == running and not take(reader, key)
            assert asyncio.run(observe_followup(queue, running[1])) == (True, '2026-11-01')
            assert reader.execute("select count(*) from rehearsal.analysis_review where job_key=%s",
                                  (key,)).fetchone() == (0,)
    print('REJOIN_VISIBILITY_OK', case, 'separate_early=3 late_review=3 atomic_early=0 atomic_complete=3',
          flush=True)
    print('REJOIN_FOLLOWUP_OK', case, 'separate_routed=' + ('0' if case == 'reconnect' else '3'),
          'atomic_routed=3', flush=True)


def run(source, receiver, case):
    import astor_job_queue as queue
    if not __debug__ or not os.getenv('EMLIS_CRON_CONTEXTS'):
        raise RuntimeError('local trial only')
    verify_replies()
    with source() as db, receiver() as target, ThreadPoolExecutor(max_workers=1) as pool:
        link._guard(db, {link.DATABASES[case][0]})
        link._guard(target, {link.DATABASES[case][1]})
        for c in (db, target):
            assert c.info.user == 'fixture' and c.info.hostaddr == '127.0.0.1'
            assert c.info.server_version // 10000 == 17
            assert c.execute("select current_setting('listen_addresses')").fetchone() == ('127.0.0.1',)
        db.execute("""create table resident.confirmation_log(job_key text not null);
            create function resident.log_ack() returns trigger language plpgsql as $$
            begin
                insert into resident.confirmation_log values(new.job_key);
                return new;
            end $$;
            create trigger acked after update of confirmed_at on resident.period_outbox
                for each row execute function resident.log_ack()""")
        rows = link._outbox(db)
        assert not link._queue(target)
        for key, pair, *_ in rows:
            tasks = pair if case == 'reconnect' else pair[::-1]
            assert link._submit(queue, pool, target, tasks, 1) == (None, ['created'])
        link._inspect(target, rows, case, 1)
        assert link._outbox(db) == rows

    first, second = socket.socketpair()
    first.settimeout(8)
    second.settimeout(8)
    pid = os.fork()
    if not pid:
        try:
            first.close()
            sender(source, receiver, case, second, 'b')
            second.close()
            os._exit(0)
        except BaseException:
            import traceback
            traceback.print_exc()
            os._exit(91)
    second.close()
    try:
        sender(source, receiver, case, first, 'a')
    finally:
        first.close()
        assert os.waitpid(pid, 0) == (pid, 0)
    with source() as db, receiver() as target, ThreadPoolExecutor(max_workers=1) as pool:
        state = link._outbox(db)
        assert all((r[5] is None) == (r[2] == link.trial.MONTH) for r in state)
        saved = link._inspect(target, state, case, 2)
        assert db.execute("select count(*),count(distinct job_key) from resident.confirmation_log").fetchone() == (2, 2)
        for key, pair, scope, *_ in state:
            assert link._submit(queue, pool, target, pair, None)[0] == ['duplicate', 'duplicate']
            assert len(claim(db, key, pair)) == int(scope == link.trial.MONTH)
        assert link._queue(target) == saved
        assert all(r[5] for r in link._outbox(db))
        assert db.execute("select count(*),count(distinct job_key) from resident.confirmation_log").fetchone() == (3, 3)
    print('REJOIN_OVERLAP_OK', case, 'competing_senders=2 reservations=3 confirmations=3 unchanged=3', flush=True)
    exercise_visibility(receiver, queue, rows, case)
