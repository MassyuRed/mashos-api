"""Aggregate-only readback against the disposable schedule schema and the actual claim RPC."""
from pathlib import Path
from uuid import uuid4

from ops.cloud_run.live.cron.test_schedule import clock, install, schedule
from ops.cloud_run.tests.test_claim_race import sessions  # noqa: F401


SQL = Path(__file__).with_name("reconcile_slots.sql").read_text()


def test_no_runs_and_partial_history_jst(sessions):
    db, worker, _ = install(sessions)
    db.execute("set timezone='America/New_York'")
    assert db.execute(SQL).fetchall() == [
        (role, None, None, 0, 0, 0, 0, 0, None) for role in ("daily", "push")]
    for role, stamp, complete in (
        ("push", "2001-12-31T14:55:10Z", True),
        ("push", "2001-12-31T15:05:00Z", False),
        ("daily", "2001-12-30T15:00:00Z", True),
        ("daily", "2002-01-01T15:00:00Z", True),
    ):
        clock(worker, stamp)
        attempt = uuid4()
        assert schedule(worker, role, attempt)
        if complete:
            assert schedule(worker, role, attempt, True)
    assert db.execute(SQL).fetchall() == [
        ("daily", "2001-12-31T00:00:00+09:00", "2002-01-02T00:00:00+09:00", 2, 2, 0, 0, 0, 1),
        ("push", "2001-12-31T23:55:00+09:00", "2002-01-01T00:05:00+09:00", 2, 1, 0, 1, 0, 1),
    ]


def test_live_hold_misalignment_and_long_history(sessions):
    db, _, _ = install(sessions)
    db.execute("""
        insert into emlis_delivery.schedule
        select 'push', t, gen_random_uuid(), t, t + interval '270 seconds', t
          from generate_series(timestamptz '2001-01-01 00:00+09', timestamptz '2001-01-05 00:00+09',
                               interval '5 minutes') g(t);
        insert into emlis_delivery.schedule values
          ('daily', date_trunc('day', now(), 'Asia/Tokyo'), gen_random_uuid(), now(), now()+interval '630s', null);
    """)
    daily, push = db.execute(SQL).fetchall()
    assert daily[3:] == (1, 0, 1, 0, 0, 0)
    assert push[3:] == (1153, 1153, 0, 0, 0, 0)
    db.execute("update emlis_delivery.schedule set slot_at = slot_at - interval '1s' where job='daily'")
    assert db.execute(SQL).fetchone()[3:] == (1, 0, 1, 0, 1, None)
