"""Additional checks using a rollback-only transaction in resident_race."""
from datetime import datetime, timezone
from unittest.mock import patch

import httpx
from psycopg.types.json import Jsonb

import resident_loop as trial


async def control(db, adapter):
    import astor_job_queue as queue

    assert db.execute("select current_setting('listen_addresses'),current_database()").fetchone() == (
        '127.0.0.1', trial.DB)
    store = adapter(db, 'primary', None)
    cases = []
    row = dict(scope=trial.DAY, snapshot_type="internal", user_id=trial.daily.OWNER,
               source_hash="a" * 64, payload={'fixture': True})

    def state():
        return db.execute("select xmin::text,to_jsonb(j) from resident.jobs j").fetchone()

    def done(job):
        return queue.mark_done_if_unchanged(job_key=job.job_key, worker_id=job.worker_id,
                                            expected_updated_at=job.updated_at, claim=job)

    def request(job):
        return dict(job_key=job.job_key, job_type=job.job_type, user_id=job.user_id, worker_id=job.worker_id,
                    started_at=job.started_at, updated_at=job.updated_at, attempts=job.attempts, scope=trial.DAY)

    def put(owner, item=row):
        return db.execute("select public.emlis_store_claimed_snapshot(%s,%s)",
                          (Jsonb(owner), Jsonb(item))).fetchone()[0]

    async def claim(candidate):
        return await queue.claim_job(job_key=candidate.job_key, worker_id='P', attempts=0, candidate=candidate)

    async def late(job):
        before = state()
        assert not await done(job)
        await queue.requeue(job_key=job.job_key, worker_id='P', claim=job, error='late')
        await queue.mark_failed(job_key=job.job_key, worker_id='P', claim=job, error='late')
        assert state() == before

    with patch.multiple(queue, ensure_supabase_config=lambda: None, sb_patch=store.update, sb_get=store.get):
        old = queue._row_to_job(state()[1])
        db.execute("update resident.jobs set updated_at=clock_timestamp(),run_after=clock_timestamp()+interval '30 min'")
        before = state()
        assert not await claim(old) and state() == before
        cases.append('superseded_poll')

        db.execute("update resident.jobs set run_after=now(),updated_at=clock_timestamp()")
        first = await claim(queue._row_to_job(state()[1]))
        assert first and first.attempts == 1
        wrong = dict(worker_id='S', job_type='wrong', job_key='wrong', attempts=2, scope=trial.MONTH,
                     user_id=trial.daily.OTHER, updated_at=trial.daily.STAMP, started_at=trial.daily.STAMP)
        for name, value in wrong.items():
            assert put({**request(first), name: value}) == 'rejected'
            cases.append('store_' + name)
        assert put(request(first)) == 'stored' and put(request(first)) == 'unchanged'
        assert put(request(first), dict(row, source_hash='b' * 64)) == 'rejected'
        assert put(request(first), dict(row, payload={'fixture': False})) == 'rejected'
        cases.append('storage_replay')

        db.execute("""update resident.jobs set payload=payload||'{"new_input":true}'::jsonb,
                      updated_at=clock_timestamp()""")
        public = dict(row, snapshot_type='public')
        assert not await done(first)
        assert put(request(first), public) == 'rejected'
        await queue.requeue(job_key=first.job_key, worker_id='P', claim=first,
                            delay_seconds=300, error='updated_while_running')
        current = state()[1]
        assert current['attempts'] == 0 and current['status'] == 'queued' and current['payload']['new_input'] is True
        delay = datetime.fromisoformat(current['run_after']) - datetime.now(timezone.utc)
        assert 295 < delay.total_seconds() <= 300
        cases.append('same_claim_new_input_300s')

        db.execute("update resident.jobs set run_after=clock_timestamp(),updated_at=clock_timestamp()")
        second = await claim(queue._row_to_job(state()[1]))
        assert second and second.started_at != first.started_at
        assert second.attempts == first.attempts and second.worker_id == first.worker_id
        await late(first)
        assert state()[1]['status'] == 'running'
        cases.append('same_worker_same_attempt')

        async def scan(*args, **kw):
            return httpx.Response(200, json=[dict(state()[1], started_at=trial.daily.STAMP)])

        with patch.object(queue, 'sb_get', scan):
            before = state()
            assert await queue.requeue_stale_running_jobs(worker_id='S', stale_running_seconds=60,
                                                          job_types=[trial.JOB]) == 0
            assert state() == before
            cases.append('stale_scan')

        assert put(request(second), public) == 'stored'
        assert await done(second)
        for name, entry in [('predecessor', first), ('former_claim', second)]:
            await late(entry)
            assert state()[1]['status'] == 'done'
            assert put(request(entry), public) == 'rejected'
            cases.append(name + '_after_done')
        assert db.execute('select count(*) from resident.snapshots').fetchone() == (2,)
        assert db.execute('select count(*) from resident.period_outbox').fetchone() == (1,)
        assert len(cases) == 15
        print('CLAIMS_OK', len(cases), flush=True)
