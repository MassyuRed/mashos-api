"""Throwaway PostgreSQL 17 only. Never pass a connection string or production clock override."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

from ops.cloud_run.tests.test_claim_race import sessions  # noqa: F401


HERE = Path(__file__).resolve().parent
KEY = '2026-12-17'


def install(sessions, *, frozen=True):
    db, workers = sessions
    db.execute("""
        create role anon;
        create role authenticated;
        alter role service_role bypassrls;
        create schema auth;
        create table auth.users (id uuid primary key);
        create schema emlis_delivery;
        grant usage on schema emlis_delivery to service_role;
    """)
    for file in ("schedule.sql", "bundle.sql"):
        sql = (HERE / file).read_text()
        # Only this temporary cluster can freeze time. No RPC accepts a caller clock.
        if frozen:
            sql = sql.replace("clock_timestamp()", "current_setting('fixture.stamp')::timestamptz")
        db.execute(sql)
    for conn in workers:
        conn.execute("set role service_role")
        conn.execute("set timezone='America/New_York'")
    return db, *workers


def clock(conn, instant):
    conn.execute("select set_config('fixture.stamp',%s,false)", (instant,))


def schedule(conn, job, attempt, finish=False):
    return conn.execute("select public.emlis_cloud_schedule(%s,%s,%s)",
                        (job, attempt, finish)).fetchone()[0]


def bundle(conn, attempt, uid, key=KEY, finish=False):
    return conn.execute("select public.emlis_cloud_bundle(%s,%s,%s,%s)",
                        (attempt, uid, key, finish)).fetchone()[0]


def test_real_clock_and_grants(sessions):
    db, worker, other = install(sessions, frozen=False)
    info = db.execute("""
        select has_function_privilege('anon',oid,'execute'),
               has_function_privilege('authenticated',oid,'execute'),
               has_function_privilege('service_role',oid,'execute'),prosecdef
        from pg_proc where pronamespace='public'::regnamespace
          and proname in ('emlis_cloud_schedule','emlis_cloud_bundle')
    """).fetchall()
    assert info == [(False, False, True, False)] * 2
    tables = db.execute("""
        select relrowsecurity, has_table_privilege('anon',oid,'select'),
               has_table_privilege('authenticated',oid,'insert'),
               has_table_privilege('service_role',oid,'delete')
          from pg_class where relnamespace='emlis_delivery'::regnamespace and relkind='r'
    """).fetchall()
    assert tables == [(True, False, False, False)] * 2
    for args in (('worker', uuid4()), (None, uuid4()), ('daily', None), ('push', uuid4(), None)):
        assert not schedule(worker, *args)
    for job in ('daily', 'push'):
        attempt = uuid4()
        if schedule(worker, job, attempt):
            assert schedule(other, job, attempt, True)
    assert not bundle(worker, uuid4(), uuid4())


def test_day_boundary_and_ack_loss(sessions):
    db, one, two = install(sessions)
    attempt = uuid4()
    clock(one, '2026-12-16T14:59:59.999Z')
    assert not schedule(one, 'daily', attempt)
    clock(one, '2026-12-16T15:00:00Z')
    assert schedule(one, 'daily', attempt)
    assert not schedule(one, 'daily', attempt)
    assert not schedule(one, 'daily', uuid4(), True)
    clock(two, '2026-12-16T15:10:30Z')
    assert not schedule(two, 'daily', attempt, True)
    assert not schedule(two, 'daily', uuid4())
    clock(two, '2026-12-17T16:00:00Z')
    assert not schedule(two, 'daily', uuid4())
    clock(two, '2026-12-17T15:59:59.999Z')
    assert not schedule(two, 'daily', attempt)
    later = uuid4()
    assert schedule(two, 'daily', later)
    assert schedule(two, 'daily', later, True)
    assert not schedule(two, 'daily', later, True)
    assert not schedule(two, 'daily', uuid4())
    assert db.execute("select count(*),count(finished_at) from emlis_delivery.schedule").fetchone() == (2, 1)


def test_push_bounds_overlap_and_role_isolation(sessions):
    db, one, two = install(sessions)
    first, second = uuid4(), uuid4()
    clock(one, '2026-12-17T00:03:00+09')
    assert not schedule(one, 'push', first)
    clock(one, '2026-12-17T00:02:59+09')
    assert schedule(one, 'push', first)
    assert schedule(one, 'daily', uuid4())
    clock(two, '2026-12-17T00:05:00+09')
    assert not schedule(two, 'push', second)
    clock(two, '2026-12-17T00:07:28.999+09')
    assert not schedule(two, 'push', second)
    clock(two, '2026-12-17T00:07:29+09')
    assert schedule(two, 'push', second)
    assert not schedule(two, 'push', first, True)
    assert not schedule(two, 'daily', second, True)
    assert schedule(two, 'push', second, True)
    assert not schedule(two, 'push', uuid4())
    assert db.execute("select count(*) from emlis_delivery.schedule where finished_at is null").fetchone() == (2,)


def race(one, two, action):
    gate = Barrier(2)

    def run(conn):
        gate.wait(timeout=5)
        return action(conn)

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(run, (one, two)))


def test_concurrent_claim_and_ambiguous_delivery(sessions):
    db, one, two = install(sessions)
    a, b = uuid4(), uuid4()
    db.execute("insert into auth.users values (%s),(%s)", (a, b))
    attempts = {one: uuid4(), two: uuid4()}
    for conn in (one, two):
        clock(conn, '2026-12-17T00:00:00+09')
    winners = race(one, two, lambda conn: schedule(conn, 'push', attempts[conn]))
    assert sorted(winners) == [False, True]
    attempt = attempts[(one, two)[winners.index(True)]]
    daily = uuid4()
    assert schedule(one, 'daily', daily)
    assert not bundle(one, daily, a)
    assert not bundle(two, uuid4(), a)
    for invalid in ('', ' 2026-12-17', '2026-02-31', None):
        assert not bundle(one, attempt, a, invalid)
    assert sorted(race(one, two, lambda conn: bundle(conn, attempt, a))) == [False, True]
    assert not bundle(one, attempt, a)
    assert bundle(two, attempt, b)
    assert bundle(two, attempt, b, finish=True)
    assert not bundle(one, attempt, b, finish=True)
    clock(one, '2026-12-17T00:05:00+09')
    assert not bundle(one, attempt, a, finish=True)
    assert not bundle(one, attempt, b, '2026-12-16')
    later = uuid4()
    assert schedule(one, 'push', later)
    for uid in (a, b):
        assert not bundle(one, later, uid)
        assert not bundle(one, later, uid, finish=True)
    assert bundle(one, later, a, '2026-12-16')
    assert bundle(one, later, a, '2026-12-16', True)
    assert schedule(one, 'push', later, True)
    assert not bundle(one, later, b, '2026-12-16')
    assert db.execute("select count(*),count(finished_at) from emlis_delivery.push_bundle").fetchone() == (3, 2)
    db.execute("delete from auth.users where id=%s", (a,))
    assert db.execute("select user_id from emlis_delivery.push_bundle").fetchall() == [(b,)]


def test_finish_across_boundary_releases_only_the_next_slot(sessions):
    db, one, two = install(sessions)
    first, second = uuid4(), uuid4()
    clock(one, '2026-12-17T23:57:59+09')
    assert schedule(one, 'push', first)
    clock(two, '2026-12-18T00:00:00+09')
    assert not schedule(two, 'push', second)
    assert schedule(two, 'push', first, True)
    assert schedule(two, 'push', second)
    assert not schedule(two, 'push', first, True)
    assert not schedule(two, 'push', uuid4())
    assert db.execute("select count(*),count(finished_at) from emlis_delivery.schedule").fetchone() == (2, 1)
