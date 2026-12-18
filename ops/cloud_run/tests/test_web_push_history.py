"""Synthetic handover checks. Use the same real Web Push SQL as the strict report."""
from pathlib import Path

import pytest

from test_coexist import model
from test_recovery_model import rows
from test_web_push_state import REPORT, db, deliver, issue, web_db


HISTORY = (Path(__file__).resolve().parents[1] / "live/web_push_history.sql").read_text()
TOGETHER = f"select * from ({REPORT}) as guard cross join ({HISTORY}) as history"


def audit(db):
    row, = rows(db, TOGETHER)
    assert all(type(value) in (int, bool) for value in row.values())
    return row


def settle(db):
    rows(db, """update public.astor_jobs set status='done',attempts=1,
             created_at=now()-interval '75 hours',started_at=now()-interval '74 hours',
             finished_at=now()-interval '73 hours',updated_at=now()-interval '73 hours',
             run_after=now()-interval '73 hours'""")
    rows(db, """update public.web_push_events set created_at=now()-interval '75 hours',
             expires_at=now()-interval '51 hours'""")
    rows(db, "select public.web_push_prune()")


@pytest.mark.parametrize("outcome", ["accepted", "unknown", "failed"])
def test_pruned_receipt_cannot_prove_delivery_or_trigger_a_resend(db, monkeypatch, outcome):
    owner, payload = issue(db)
    assert deliver(db, monkeypatch, owner, payload, [outcome])["counts"] == {outcome: 1}
    settle(db)
    before = audit(db)
    assert before["blocked"] and before["accepted"] == 0
    assert before["old_done_without_receipt"] == before["mismatched_jobs"] == 1
    assert before["open_missing"] == before["other_missing"] == 0
    # Even a forced dispatch with the original payload must find no recipient.
    assert deliver(db, monkeypatch, owner, payload, []) == {"status": "settled", "counts": {}}
    assert audit(db) == before


@pytest.mark.parametrize("change", [
    "status='queued'", "status='running'", "status='failed'", "last_error='unknown'",
    "payload='{}'", "payload=jsonb_build_array(payload)", "job_key='web_push:invalid'",
    "job_type='other'", "attempts=0", "attempts=6", "finished_at=null",
    "started_at=null", "run_after=now()", "updated_at=now()-interval '47 hours'",
    "created_at=now()", "updated_at=now()-interval '80 hours'",
])
def test_other_misses_require_separate_review(db, change):
    issue(db)
    settle(db)
    rows(db, "update public.astor_jobs set " + change)
    result = audit(db)
    assert result["blocked"] and result["other_missing"] == 1
    assert result["old_done_without_receipt"] == 0
    assert result["open_missing"] == int(change in ("status='queued'", "status='running'"))


def test_retry_history_and_new_event_are_separate(db):
    issue(db)
    settle(db)
    rows(db, "update public.astor_jobs set attempts=3")
    issue(db)
    row = audit(db)
    assert row["old_done_without_receipt"] == row["old_multiple_attempts"] == 1
    assert row["blocked"] and row["pending"] == row["open_jobs"] == 1
    assert row["missing_events"] == 1 and not row["history_filtered"]


def test_empty_and_filtered(db):
    assert audit(db)["missing_events"] == 0
    issue(db)
    settle(db)
    rows(db, "grant select on public.astor_jobs,public.web_push_events,public.web_push_deliveries to authenticated")
    filtered, = db.query(HISTORY, [], "authenticated")["rows"]
    assert filtered["history_filtered"] and not filtered["old_done_without_receipt"]
