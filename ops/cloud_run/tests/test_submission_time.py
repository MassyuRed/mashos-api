"""Compare 840c2559's requested_at with durable post-save work. Offline only."""
from datetime import datetime, timezone
import json
from uuid import uuid4

import pytest

from test_aggregate_jobs import queue, offer
from test_atomic_save import SUBMIT, data, execute
from test_post_save import BEGIN, TAKE, sql
from test_recovery_model import model, rows


def utc(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


@pytest.mark.parametrize("stamp,zone,repair", [
    ("2026-12-15T14:59:59.999Z", "UTC", False),
    ("2026-12-15T15:00:00.000Z", "Asia/Tokyo", False),
    ("2026-12-15T15:00:00.123456", "Asia/Tokyo", False),
    ("2026-12-15T23:59:59.999+09:00", "UTC", False),
    ("2026-12-15T07:00:00-08:00", "Asia/Tokyo", False),
    ("2026-12-15T23:59:59+09:00", "Asia/Tokyo", True),
])
def test_saved_wall_clock_and_original_requested_instant(queue, stamp, zone, repair):
    from astor_global_summary_enqueue import resolve_global_summary_activity_date

    db = queue
    rows(db, "begin")
    try:
        rows(db, "select set_config('TimeZone',$1,true)", zone)
        request = data(db, "plus")
        request["p_record"].update(created_at=stamp, notify_followers=True)
        request.update(p_submission_id=str(uuid4()), p_fingerprint="a"*64)
        key, user = request["p_input_id"], request["p_user_id"]
        if repair:
            rows(db, "alter table recovery_model.effects add constraint hold check(false) not valid")
        result = execute(db, SUBMIT, request)
        assert "code" not in result, result
        saved = result["rows"][0]["result"]["inserted"]
        # Same timestamp-without-time-zone conversion as the old row input.
        wall = rows(db, "select to_jsonb($1::timestamp) as value", stamp)[0]["value"]
        assert saved["created_at"] == wall
        if repair:
            rows(db, "alter table recovery_model.effects drop constraint hold")
            assert rows(db, "select recovery_model.repair_effects($1,$2) as ok", user, key) == [{"ok": True}]
        repeated = execute(db, SUBMIT, {**request, "p_input_id": str(uuid4())})
        assert repeated["rows"][0]["result"]["inserted"] == saved
        assert rows(db, "select count(*)::int as n from recovery_model.effects where input_id=$1",
                    key) == [{"n": 7}]
        by_kind = {}
        for _ in range(7):
            job = sql(db, TAKE)
            assert job["p_input_id"] == key
            kind = job["p_kind"]
            by_kind[kind] = sql(db, BEGIN, **job)["created_at"]
            if kind == "global":
                assert offer(db, job, user, timezone="Asia/Tokyo", system_user=str(uuid4()))["rows"] == [{"ok": True}]
        payload = rows(db, "select payload from public.astor_jobs")[0]["payload"]
        assert payload["activity_date"] == resolve_global_summary_activity_date(
            requested_at=stamp, timezone_name="Asia/Tokyo")
        assert utc(payload["requested_at"]) == utc(stamp)
        for kind in ("notify", "ingest"):
            assert by_kind[kind].endswith("Z") and utc(by_kind[kind]) == utc(stamp)
    finally:
        rows(db, "rollback")
