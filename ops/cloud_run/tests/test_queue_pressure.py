"""Synthetic PostgreSQL 17 queue bursts. No inference, network calls or app data.

The timing interval starts when the queued rows are available to both workers.
It excludes cluster setup and the deliberately interrupted transaction. The
measurements describe this test fixture only, not end-to-end service latency.
"""
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from statistics import median
from threading import Barrier
from time import perf_counter
from uuid import uuid4

import pytest

from test_claim_race import sessions  # noqa: F401  (opt-in disposable cluster)


def _claim(conn, key):
    with conn.transaction():
        conn.execute("set local role service_role")
        return conn.execute("select recovery_model.claim(%s)", (key,)).fetchone()[0]


def _admit(conn, key, token):
    thread = uuid4()
    conn.execute("select set_config('recovery_model.token',%s,true)", (str(token),))
    conn.execute("insert into public.emlis_input_threads values (%s,%s)", (thread, key))
    return thread


def _interrupt_before_dispatch(admin, key):
    import psycopg

    # Use only the fresh private socket created and verified by the fixture.
    assert admin.info.host.startswith("/tmp/emlis-pg-")
    lost = psycopg.connect(host=admin.info.host, port=admin.info.port, dbname=admin.info.dbname,
                           user=admin.info.user, autocommit=True, connect_timeout=2,
                           options="-c statement_timeout=15000")
    try:
        stale = _claim(lost, key)
        assert stale is not None
        lost.execute("begin")
        _admit(lost, key, stale)
        assert lost.execute("select state from recovery_model.jobs where input_id=%s",
                            (key,)).fetchone() == ("admitted",)
    finally:
        # Disconnect with an open transaction. No call-start event was issued.
        lost.close()
    assert _claim(admin, key) is None
    assert admin.execute("select state,token from recovery_model.jobs where input_id=%s",
                         (key,)).fetchone() == ("leased", stale)
    assert not admin.execute("select 1 from public.emlis_input_threads").fetchall()
    admin.execute("update recovery_model.jobs set expires_at=now()-interval '1 hour' where input_id=%s",
                  (key,))
    return stale


@pytest.mark.parametrize("count", [1, 10, 100])
def test_two_workers_recover_and_finish_each_input_once(sessions, count, capsys):
    admin, workers = sessions
    assert admin.info.server_version // 10000 == 17
    assert len({worker.info.backend_pid for worker in workers}) == 2
    keys = [uuid4() for _ in range(count)]
    admin.execute("insert into public.emotions(id) select unnest(%s::uuid[])", (keys,))
    assert admin.execute("select count(*) from recovery_model.jobs where state='queued'").fetchone() == (count,)
    stale = _interrupt_before_dispatch(admin, keys[0])

    # Both sessions try every key. No application-level lock serializes claims.
    started = []
    ready = Barrier(2, action=lambda: started.append(perf_counter()), timeout=5)

    def consume(worker):
        finished = []
        ready.wait()
        for key in keys:
            token = _claim(worker, key)
            if token is None:
                continue
            claimed = perf_counter()
            # The minimal fixture only grants service_role the lease operation.
            # Persist the synthetic thread and events under the fixture owner.
            with worker.transaction():
                thread = _admit(worker, key, token)
                worker.execute("""insert into public.emlis_thread_events values
                    (%s, 'OPERATION', '{"stage":"NATURAL_REPLY_CALL_STARTED"}')""", (thread,))
            with worker.transaction():
                worker.execute("select set_config('recovery_model.token',%s,true)", (str(token),))
                worker.execute("insert into public.emlis_thread_events values (%s,'OBSERVATION','{}')",
                               (thread,))
            finished.append((key, token, claimed, perf_counter()))
        return finished

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(consume, worker) for worker in workers]
        records = [record for future in futures for record in future.result(timeout=30)]

    assert len(records) == count
    assert {r[0] for r in records} == set(keys)
    assert len({r[1] for r in records} | {stale}) == count + 1
    admin.execute("update recovery_model.jobs set expires_at=now()-interval '1 hour'")
    assert admin.execute("""select count(*) from unnest(%s::uuid[]) as inputs(id)
                            where recovery_model.claim(id) is not null""", (keys,)).fetchone() == (0,)
    final = admin.execute("""
        select j.input_id,j.token,j.state,count(e.thread_id),
               count(*) filter (where e.kind='OPERATION' and e.payload->>'stage'='NATURAL_REPLY_CALL_STARTED'),
               count(*) filter (where e.kind='OBSERVATION')
          from recovery_model.jobs j
          left join public.emlis_input_threads t on t.original_emotion_id=j.input_id
          left join public.emlis_thread_events e on e.thread_id=t.id
         group by j.input_id,j.token,j.state
    """).fetchall()
    assert set(final) == {(key, token, "done", 2, 1, 1) for key, token, _, _ in records}

    completion = sorted((r[3] - started[0]) * 1000 for r in records)
    longest_wait = (max(r[2] for r in records) - started[0]) * 1000
    with capsys.disabled():
        print(f"\nQUEUE count={count} first_ms={completion[0]:.3f} median_ms={median(completion):.3f} "
              f"p95_ms={completion[ceil(.95 * count) - 1]:.3f} last_ms={completion[-1]:.3f} "
              f"max_queue_ms={longest_wait:.3f}", flush=True)
