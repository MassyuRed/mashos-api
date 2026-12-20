"""Only local PostgreSQL. A second family for the same person and day shares one bundle."""
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from ops.cloud_run.live.cron.test_schedule import HERE, install, schedule, clock, bundle
from ops.cloud_run.tests.test_claim_race import sessions  # noqa: F401


SOURCES = ("public.report_distribution_push_candidates", "public.report_distribution_push_deliveries",
           "emlis_delivery.schedule", "emlis_delivery.push_bundle")


def sources(db):
    db.execute("""create table public.report_distribution_push_candidates (
        user_id uuid, distribution_key text, delivered_at timestamptz);
        create table public.report_distribution_push_deliveries (
        user_id uuid, distribution_key text);""")


def snapshot(db, *, reviewer=False):
    with db.transaction():
        db.execute("set transaction read only")
        if reviewer:
            db.execute("set local role handoff_reviewer")
        status = db.execute((HERE / "push_handoff.sql").read_text())
        assert [c.name for c in status.description] == [
            "checked_at", "pending_bundles", "prior_delivery", "invalid_bundles",
            "tokyo_slots", "tokyo_permits", "rls_filtered"]
        (row,) = status.fetchall()
        assert datetime.fromisoformat(row[0]).utcoffset() == timedelta(hours=9)
        return row[1:-1], row[-1]


def test_read_only_handoff(sessions):
    db, task, _ = install(sessions)
    sources(db)

    def snap():
        counts, filtered = snapshot(db)
        assert filtered is False
        return list(counts)

    assert snap() == [0, 0, 0, 0, 0]
    uid = uuid4()
    db.execute("""insert into public.report_distribution_push_candidates values
        (%s,'2026-12-17',null),(%s,'2026-12-17',null),(%s,'2026-12-18',null)""",[uid]*3)
    assert snap() == [2, 0, 0, 0, 0]
    db.execute("insert into public.report_distribution_push_deliveries values (%s,'2026-12-17')",[uid])
    assert snap() == [2, 1, 0, 0, 0]
    db.execute("""insert into public.report_distribution_push_candidates values
        (%s,'2026-12-18',now()),(%s,'2026-02-30',null)""", [uid]*2)
    assert snap() == [3, 2, 1, 0, 0]
    clock(task, "2026-12-17T09:05:00Z")
    assert schedule(task, "push", uuid4())
    assert snap() == [3, 2, 1, 1, 0]


@pytest.mark.parametrize("restricted", SOURCES)
def test_each_filtered_source_suppresses_counts(sessions, restricted):
    # Fixture only. FORCE applies RLS to the owner of exactly one of the
    # four tables so the others stay visible to the same non-superuser.
    db, task, _ = install(sessions)
    sources(db)
    uid, attempt = uuid4(), uuid4()
    db.execute("insert into auth.users values (%s)", (uid,))
    db.execute("insert into public.report_distribution_push_candidates values (%s,'2026-12-17',null)", (uid,))
    db.execute("insert into public.report_distribution_push_deliveries values (%s,'2026-12-17')", (uid,))
    clock(task, "2026-12-17T09:05:00Z")
    assert schedule(task, "push", attempt)
    assert bundle(task, attempt, uid)
    db.execute("create role handoff_reviewer; grant usage on schema emlis_delivery to handoff_reviewer")
    for table in SOURCES:
        db.execute(f"alter table {table} owner to handoff_reviewer")
        db.execute(f"alter table {table} enable row level security")
    assert snapshot(db, reviewer=True) == ((1, 1, 0, 1, 1), False)
    db.execute(f"alter table {restricted} force row level security")
    assert snapshot(db, reviewer=True) == ((None,) * 5, True)
    assert snapshot(db) == ((1, 1, 0, 1, 1), False)
