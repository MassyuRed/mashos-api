"""One non-notifying Plus diary through the real delivery ledger and queue."""
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from ops.cloud_run.live.test_initial import app, person, save  # noqa: F401
from ops.cloud_run.tests.test_claim_race import sessions  # noqa: F401


def test_saved_diary_queues_each_aggregate_once(app):
    import psycopg
    from psycopg.types.json import Jsonb

    db, api, consumer = app
    owner, system = person(db, "plus"), person(db)
    submission, entry = uuid4(), uuid4()
    submitted = save(api, owner, key=submission, input_id=entry)
    assert submitted["queued"] and submitted["first_request"]
    assert not save(api, owner, key=submission)["first_request"]
    options = {
        "map": {"observed": True},
        "snapshot": {"observed": True},
        "ranking": {},
        "account": {},
        "global": {"system_user": str(system), "timezone": "Asia/Tokyo"},
    }
    take = "select public.emlis_cloud_take_effect(%s,%s,%s)"
    push = "select public.emlis_cloud_queue_aggregate(%s,%s,%s,%s)"
    handled = set()
    # Ingestion has its own consumer. It holds the one remaining lease while
    # the five aggregate reservations and their receipts are checked here.
    for _ in range(6):
        worker, request = uuid4(), uuid4()
        item = consumer.execute(take, (worker, request, False)).fetchone()[0]
        assert item and item["p_input_id"] == str(entry)
        kind = item["p_kind"]
        assert kind not in handled
        handled.add(kind)
        if kind == "ingest":
            ingest_worker = worker
            continue
        assert item["material"]["user_id"] == str(owner)
        stamp = datetime.fromisoformat(item["material"]["created_at"])
        args = (entry, kind, item["p_token"],
                Jsonb(dict(owner=str(owner), delay=300, **options[kind])))
        assert consumer.execute(push, args).fetchone() == (True,)
        # A lost acknowledgment must not authorize a second write or a new
        # claim for this same request, even through another connection.
        assert api.execute(take, (worker, request, True)).fetchone() == (None,)
        with pytest.raises(psycopg.errors.SerializationFailure):
            api.execute(push, args)
    assert handled == set(options) | {"ingest"}
    assert consumer.execute(take, (uuid4(), uuid4(), False)).fetchone() == (None,)
    assert db.conn.execute("""
        select worker_id, state, claims from emlis_delivery.effects
        where input_id=%s and kind='ingest'
    """, (entry,)).fetchone() == (ingest_worker, "leased", 1)
    actual = db.conn.execute("""
        select kind, state, claims, token is null, expires_at is null
        from emlis_delivery.effects where input_id=%s and kind<>'ingest'
    """, (entry,)).fetchall()
    assert set(actual) == {(kind, "done", 1, True, True) for kind in options}
    day = stamp.astimezone(ZoneInfo("Asia/Tokyo")).date().isoformat()
    rows = db.conn.execute("""
        select job_key, user_id, payload from public.astor_jobs
        where status='queued' and attempts=0
    """).fetchall()
    assert {key: uid for key, uid, _ in rows} == {
        f"myprofile_latest_refresh:{owner}": owner,
        f"snapshot:{owner}:global:internal": owner,
        f"account_status_refresh_v1:{owner}": owner,
        "ranking_board_refresh_v1:emotions": owner,
        f"global_summary_refresh_v1:{day}:Asia_Tokyo": system,
    }
    assert db.conn.execute("select count(*) from public.astor_jobs").fetchone() == (5,)
    for key, _, body in rows:
        assert body["trigger"] == "emotion_submit"
        assert datetime.fromisoformat(body["requested_at"]) == stamp
        if key.startswith("snapshot:"):
            assert body["cumulative_refresh_checked"] is True
