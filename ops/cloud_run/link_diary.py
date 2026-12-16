"""Isolated trial: different Cloud Run jobs share the same disposable SQL fixture.

Only the parent process receives a database transport. Each spawned ASGI or
worker process inherits the offline guard in test_initial_reply_stop. The
transport is never patched, and children exchange SQL requests over a pipe.
"""
from pathlib import Path
import runpy
import tempfile
from uuid import UUID, uuid4

import pytest

import test_initial_reply_stop as bridge
from test_dispatch import take
from test_notification_jobs import follow
from test_post_save import OPS, TAKE, sql, statuses, worker
from test_recovery_model import rows, state
from test_tokyo_diary_flow import ACTION, FEELING, REPLY, THOUGHT, _child, _read


TIERS = ("free", "plus", "premium")
IDS = ("user", "receipt", "viewer", "muted", "key")


def _check(db, meta):
    if not __debug__:
        raise RuntimeError("trial requires assertions")
    assert set(meta) == {*IDS, "tier", "notify"}
    assert meta["tier"] in TIERS and meta["notify"] is (meta["tier"] == "plus")
    identities = [meta[name] for name in IDS]
    assert all(str(UUID(v)) == v and UUID(v).version == 4 for v in identities)
    assert len(set(identities)) == len(identities)
    _isolated(db)
    assert rows(db, """select input_id from recovery_model.receipts
        where owner_id=$1 and submission_id=$2""", meta["user"], meta["receipt"]) == [
            {"input_id": meta["key"]}]


def _isolated(db):
    if not __debug__ or rows(db, """select to_regclass('pg_temp.offline_recovery_fixture')
        is not null as isolated""") != [{"isolated": True}]:
        raise RuntimeError("disposable fixture required")


def _read_child(pipe, user, case, stop):
    async def read(patch, connection, uid, spec, unused):
        import api_emlis_thread
        assert Path(api_emlis_thread.__file__).parent == spec["source"]
        await _read(patch, connection, uid, spec["key"], spec["viewer"])

    bridge._submit = read
    bridge._submit_process(pipe, user, case, stop)


def _run(db, meta, role, *phases):
    # The packaged stage() copies the pinned inputs only. Never read a
    # production checkout or give application code the parent transport.
    stage = runpy.run_path(str(OPS / "stage.py"))
    with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as patch:
        target = Path(tmp) / role
        stage["stage"](OPS.parents[1], role, target, candidate=True)
        source = target / stage["INFERENCE"]
        patch.syspath_prepend(str(source))
        for phase in phases:
            patch.setattr(bridge, "_submit_process", _read_child if phase == "read" else _child)
            case = dict(meta, phase=phase, source=source)
            bridge._run_api(db, meta["user"], case, stop=phase in ("submit", "commit"))


def _kinds(meta):
    return worker.AGGREGATES | {"ingest"} | ({"notify"} if meta["notify"] else set())


def _record(db, meta):
    record, = rows(db, """select id,memo,memo_action,category,emotion_details,is_secret,receive_emlis_questions
        from public.emotions where user_id=$1""", meta["user"])
    key = record["id"]
    assert record == dict(id=key, memo=THOUGHT, memo_action=ACTION, category=["仕事"],
                          emotion_details=FEELING, is_secret=not meta["notify"], receive_emlis_questions=False)
    return key


def submit(db, tier):
    """Stop the API after HTTP 200. Return only the identities needed for handoff."""
    _isolated(db)
    assert tier in TIERS
    user, receipt = str(uuid4()), str(uuid4())
    rows(db, "insert into auth.users values ($1)", user)
    rows(db, "insert into public.profiles values ($1,$2)", user, tier)
    viewer, muted = (follow(db, user)["viewer_user_id"] for _ in range(2))
    rows(db, """insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled)
                values ($1,$2,false)""", muted, user)
    meta = dict(user=user, receipt=receipt, viewer=viewer, muted=muted, tier=tier, notify=tier == "plus")
    _run(db, meta, "api", "submit")
    meta["key"] = _record(db, meta)
    _check(db, meta)
    assert state(db, meta["key"]) == [{"state": "queued"}]
    assert statuses(db, meta["key"]) == dict.fromkeys(_kinds(meta), "pending")
    return meta


def _jobs(db):
    return {job["job_key"]: job for job in rows(db, "select * from public.astor_jobs order by job_key")}


def _finished(db, meta):
    user, key = meta["user"], meta["key"]
    assert _record(db, meta) == key
    assert rows(db, "select state,approved_tier from recovery_model.jobs where input_id=$1", key) == [
        {"state": "done", "approved_tier": meta["tier"]}]
    expected = {**dict.fromkeys(_kinds(meta), "queued"), "ingest": "processed"}
    if meta["tier"] == "free":
        expected["map"] = "skipped"
    assert statuses(db, key) == expected
    feed = rows(db, "select viewer_user_id,items from public.friend_emotion_feed where owner_user_id=$1", user)
    assert feed == ([{"viewer_user_id": meta["viewer"], "items": FEELING}] if meta["notify"] else [])
    events = rows(db, "select owner_id from public.web_push_events where source_id=$1", key)
    assert events == ([{"owner_id": meta["viewer"]}] if meta["notify"] else [])


def work(db, meta):
    """Crash after the observation commit, restart and drain just this input's effects."""
    _check(db, meta)
    key = meta["key"]
    assert state(db, key) == [{"state": "queued"}]
    before = _jobs(db)
    _run(db, meta, "worker", "commit")
    assert state(db, key) == [{"state": "done"}]
    _run(db, meta, "worker", "resume")
    _finished(db, meta)

    # Ranking and global jobs intentionally coalesce across inputs. Compare
    # changed entries, not the total number, and retain every earlier job.
    after = _jobs(db)
    assert before.keys() <= after.keys()
    changed = [job for name, job in after.items() if before.get(name) != job]
    expected = ["snapshot_generate_v1", "refresh_account_status_v1",
                "refresh_ranking_board_v1", "refresh_global_summary_v1"]
    if meta["tier"] != "free":
        expected.append("myprofile_latest_refresh_v1")
    if meta["notify"]:
        expected.extend(["refresh_friend_feed_v1", "send_web_push_v1", "send_fcm_push_v1"])
    assert sorted(job["job_type"] for job in changed) == sorted(expected)
    assert all(job["status"] == "queued" for job in changed)
    assert all(text not in str(changed) for text in (THOUGHT, ACTION, REPLY, meta["muted"]))
    pushes = [j["payload"]["recipient_user_ids"] for j in changed if j["job_type"] == "send_fcm_push_v1"]
    assert pushes == ([[meta["viewer"]]] if meta["notify"] else [])


def reread(db, meta):
    """Restart API, replay the original request, then verify owner-only reads."""
    _check(db, meta)
    _finished(db, meta)
    snapshot = _jobs(db)
    _run(db, meta, "api", "submit", "read")
    _finished(db, meta)
    assert take(db) is None and sql(db, TAKE) is None
    assert _jobs(db) == snapshot
