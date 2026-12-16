"""Exercise regeneration with no recoverable result on either database.

Only non-reversible evidence and clocks cross the failure boundary. The
replacement regenerates from the approved job and aligned source alone.
"""
import asyncio
from datetime import datetime, timezone
import time

from psycopg.types.json import Jsonb

import rejoin_replay as link
import result_generate
import result_work as work


def install(receiver):
    work.install(receiver)
    with receiver() as db:
        link._guard(db, {pair[1] for pair in link.DATABASES.values()})
        db.execute("""alter table rehearsal.witness
            add column old_clock timestamptz not null,
            add column old_salt bigint not null,
            add column new_salt bigint,
            add column new_owner text,
            add column saved_digest text""")


def content(row, task):
    # Leave the actual write clock intact. No other row, nested or routing
    # metadata, not even the original request time, may vary.
    payload = dict(row)
    clock = datetime.fromisoformat(payload.pop('updated_at'))
    assert clock.utcoffset() is not None and not clock.microsecond
    return work.fingerprint([payload, task]), clock.astimezone(timezone.utc)


def generate(source, job):
    row = result_generate.generate(source, job)
    task = asyncio.run(work.next_request(job, row))
    if row['scope'] == 'daily':
        text = row['payload']['narrative']['structural_comment']
        assert '夜は「喜び」、「不安」、「平穏」が同じ回数記録されました' in text
    elif row['scope'] == 'monthly':
        assert [w['n_events'] for w in row['payload']['monthly_report']['weeks']] == [1, 0, 0, 5]
        story = row['payload']['narrative']
        text = story['structural_comment']
        assert '第1週は「平穏」' in text and '第4週は' in text
        assert '第2週' not in text and '第3週' not in text and '兆し' not in text
        assert story['evidence']['items'][-1]['status'] == 'insufficient'
    return row, task


def stage(db, job, row, task):
    assert db.execute("""insert into rehearsal.pending(job_key,original_request,result,next_job)
        values(%s,%s,%s,%s)""", (job['job_key'], Jsonb(job['payload']), Jsonb(row), Jsonb(task))).rowcount == 1


def empty(db):
    assert db.execute("""select (select count(*) from rehearsal.pending),
        (select count(*) from rehearsal.analysis_results),
        (select count(*) from rehearsal.next_jobs)""").fetchone() == (0, 0, 0)


def open_work(source, receiver, case, actor, sessions, memory):
    with source() as src, receiver() as guard:
        rows = link._outbox(src)
        assert all(r[5] for r in rows)
        tasks = link._inspect(guard, rows, case, 2)
        empty(guard)
    for key, original, _ in tasks:
        db = receiver()
        sessions.append(db)
        link._guard(db, {link.DATABASES[case][1]})
        assert work.acquire(db, key, actor) == 'generate'
        job = work.state(db, key)
        assert job['attempts'] == 1 and job['payload'] == original['payload']
        row, task = generate(source, job)
        digest, clock = content(row, task)
        memory.append((row, task))
        db.execute("""insert into rehearsal.witness(job_key,digest,original_owner,backend,
                    original_attempt,old_clock,old_salt) values(%s,%s,%s,pg_backend_pid(),1,%s,%s)""",
                   (key, digest, actor, clock, hash('emlis-runtime')))
        if case == 'held':
            db.execute('begin')
            stage(db, job, row, task)
            assert db.execute("""select result,next_job from rehearsal.pending
                where job_key=%s and writer_pid=pg_backend_pid()""", (key,)).fetchone() == (row, task)
        else:
            assert case == 'reconnect'
            empty(db)


def observe(receiver, case):
    with receiver() as db:
        empty(db)
        evidence = db.execute("select job_key,backend from rehearsal.witness order by job_key").fetchall()
        assert len(evidence) == len(set(x[1] for x in evidence)) == 3
        for key, pid in evidence:
            assert work.acquire(db, key, 'probe') == 'busy'
            job = work.state(db, key)
            assert job['status'] == 'running' and job['attempts'] == 1
            state = db.execute("""select state,xact_start is not null,backend_xid is not null
                from pg_stat_activity where pid=%s and datname=current_database()
                and application_name='emlis-resident-primary'""", (pid,)).fetchone()
            assert state == (('idle in transaction', True, True) if case == 'held'
                             else ('idle', False, False))
            assert db.execute("""update rehearsal.witness set observed=%s
                where job_key=%s and observed is null""", (case, key)).rowcount == 1


def regenerate(source, receiver, db, key, actor, job):
    # There is no access to witness data in the compute or publication path.
    assert job['attempts'] == 2 and job['worker_id'] == actor
    assert not db.execute('select 1 from rehearsal.pending where job_key=%s', (key,)).fetchone()
    assert not work.result(db, key)
    row, task = generate(source, job)
    generated = work.fingerprint([work.canonical(row), task])
    with db.transaction():
        stage(db, job, row, task)
    assert work.save(db, key, actor, 1) == 'rejected'
    with receiver() as racer:
        assert work.acquire(racer, key, 'racer') == 'busy'
        assert work.save(racer, key, actor, 2) == 'rejected'
    assert work.save(db, key, actor, 2) == 'saved'
    item = work.result(db, key)
    return generated, work.check_saved(item, generated)


def recover(source, receiver, case, actor):
    with receiver() as view:
        keys = [r[0] for r in view.execute('select job_key from public.astor_jobs order by job_key')]
        assert len(keys) == 3
        empty(view)
    deadline = time.monotonic() + 38
    for key in keys:
        with receiver() as db:
            db.execute("set statement_timeout='8s'")
            while (status := work.acquire(db, key, actor)) == 'busy':
                assert time.monotonic() < deadline
                time.sleep(.2)
            assert status == 'generate'
            job = work.state(db, key)
            digest, proof = regenerate(source, receiver, db, key, actor, job)
            assert db.execute("""update rehearsal.witness set recovered=%s, saved_digest=%s,
                new_owner=%s, new_salt=%s where job_key=%s and recovered is null""",
                (proof, digest, actor, hash('emlis-runtime'), key)).rowcount == 1


def verify(source, receiver, case):
    with source() as src, receiver() as db:
        rows = link._outbox(src)
        assert all(r[5] for r in rows)
        assert db.execute("""select (select count(*) from rehearsal.analysis_results),
            (select count(*) from rehearsal.next_jobs),(select count(*) from public.astor_jobs),
            (select count(*) from rehearsal.pending),(select count(*) from rehearsal.analysis_review),
            (select count(*) from rehearsal.witness)""").fetchone() == (3,3,3,0,0,3)
        scopes = set()
        for key, intents, scope, sid, digest, *_ in rows:
            expected, observed, proof, old, new, old_salt, new_salt, clock, regenerated = db.execute(
                """select digest,observed,recovered,original_owner,new_owner,old_salt,new_salt,
                old_clock,saved_digest from rehearsal.witness where job_key=%s and original_attempt=1""",
                (key,)).fetchone()
            assert observed == case and old != new and new_salt is not None and old_salt != new_salt
            saved = work.result(db, key)
            assert work.check_saved(saved, regenerated) == proof
            row, task, job = saved[-3:]
            current, updated = content(row, task)
            assert expected == current and updated > clock
            assert job['worker_id'] == new and job['attempts'] == 2
            assert job['payload']['scope'] == scope and job['payload']['snapshot_id'] == sid
            assert job['payload']['source_hash'] == digest
            scopes.add(row['scope'])
            assert work.acquire(db, key, 'late') == 'done'
            assert work.save(db, key, old, 1) == 'done'
            assert work.save(db, key, new, 2) == 'done'
            assert db.execute('select public.emlis_reserve_period_analysis(%s)',
                              (Jsonb(intents[::-1]),)).fetchone() == ('duplicate',)
            assert work.result(db, key) == saved
        assert link._outbox(src) == rows and scopes == {'daily','weekly','monthly'}
    counts = 'before_checkpoint=3' if case == 'reconnect' else 'uncommitted=3'
    print('REGEN_SAVED_OK', case, counts, 'regenerated=3 results=3 downstream=3', flush=True)
