"""Only local PostgreSQL. A second family for the same person and day shares one bundle."""
from datetime import datetime, timedelta
from uuid import uuid4

from ops.cloud_run.live.cron.test_schedule import HERE, install, schedule, clock
from ops.cloud_run.tests.test_claim_race import sessions  # noqa: F401


def test_read_only_handoff(sessions):
    db, task, _ = install(sessions)
    db.execute("""create table public.report_distribution_push_candidates (
        user_id uuid, distribution_key text, delivered_at timestamptz);
        create table public.report_distribution_push_deliveries (
        user_id uuid, distribution_key text);""")
    def snap():
        with db.transaction():
            db.execute("set transaction read only")
            status = db.execute((HERE / "push_handoff.sql").read_text())
            timestamp, *counts = status.fetchone()
            assert datetime.fromisoformat(timestamp).utcoffset() == timedelta(hours=9)
            return counts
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
