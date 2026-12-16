"""Real post-save dispatch through consent reads and one SQL reservation, without external I/O."""
import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from test_aggregate_jobs import queue
from test_atomic_save import data, execute, SAVE
from test_notification_jobs import db, follow, status, with_feed
from test_post_save import age, ATOMIC, FINISH, isolate, NOTIFY, sql, TAKE, worker
from test_recovery_model import model, rows


@pytest.mark.parametrize("fault", [
    "ack_lost", "muted_before_write", "read_unavailable", "worker_disabled",
    "feed_disabled", "fcm_queue_disabled", "fcm_opt_out",
])
def test_notification_handoff(db, monkeypatch, fault):
    import api_emotion_submit as api
    import emotion_follower_visibility as visibility
    import astor_emotion_log_feed_enqueue as feed

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    def configure(*, worker=True, refresh=True, fcm=True):
        monkeypatch.setattr(feed, "ASTOR_WORKER_QUEUE_ENABLED", worker)
        monkeypatch.setattr(feed, "ASTOR_EMOTION_LOG_FEED_ENQUEUE_ENABLED", refresh)
        monkeypatch.setattr(feed, "ASTOR_FRIEND_FEED_ENQUEUE_ENABLED", refresh)
        monkeypatch.setattr(api, "FCM_PUSH_QUEUE_ENABLED", fcm)

    monkeypatch.setattr(api, "FCM_PUSH_ENABLED", fault != "fcm_opt_out")
    configure(worker=fault != "worker_disabled", refresh=fault != "feed_disabled",
              fcm=fault not in ("fcm_queue_disabled", "fcm_opt_out"))
    cache = AsyncMock()
    monkeypatch.setattr(api, "_invalidate_emotion_log_receiver_caches", cache)

    request = data(db, "plus")
    owner, key = request["p_user_id"], request["p_input_id"]
    request["p_record"].update(notify_followers=True, created_at="2026-12-16T00:00:00.123Z")
    assert "code" not in execute(db, SAVE, request)
    isolate(db, key, "notify")
    allowed, denied, blocked, muted, global_mute = (follow(db, owner)["viewer_user_id"] for _ in range(5))
    rows(db, """insert into public.follow_author_visibility_overrides
        (author_user_id,follower_user_id,can_receive_emotion_notifications) values ($1,$2,false)""",
         owner, denied)
    rows(db, "insert into public.user_blocks(blocker_user_id,blocked_user_id) values ($1,$2)", blocked, owner)
    rows(db, """insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled)
        values ($1,$2,false),($3,$3,false),($4,$1,false)""", muted, owner, global_mute, allowed)

    # Only the HTTP transport is a test double. Evaluate the sender, blocking,
    # and receiver rules on the same disposable database as the reservation.
    def read(query, *values):
        result = db.query(query, values, "service_role", error_message=True)
        assert "code" not in result, result
        return result["rows"]

    async def grants(name, args, **kw):
        assert name == "emotion_notification_recipients_allowed"
        result = read("select public.emotion_notification_recipients_allowed($1,$2) as allowed",
                      args["p_owner_user_id"], args["p_viewer_user_ids"])
        return httpx.Response(200, json=result[0]["allowed"])

    calls, writes = [], []

    async def get(path, *, params, prefer, **kw):
        assert prefer == "count=exact"
        if path == "/rest/v1/myprofile_links":
            assert params["owner_user_id"] == "eq." + owner
            records = read("select viewer_user_id from public.myprofile_links where owner_user_id=$1 "
                           "order by viewer_user_id limit $2 offset $3", owner, params["limit"], params["offset"])
        else:
            assert path == "/rest/v1/emotion_notification_settings" and params["is_enabled"] == "eq.false"
            if fault == "read_unavailable" and len(calls) == 2:
                return httpx.Response(503)
            ids = json.loads("[" + params["viewer_user_id"][4:-1] + "]")
            assert sorted(ids) == sorted([allowed, muted, global_mute])
            records = read("""select viewer_user_id,owner_user_id,is_enabled
                from public.emotion_notification_settings
                where viewer_user_id=any($1::uuid[]) and is_enabled is false
                  and owner_user_id in (viewer_user_id,$2)""", ids, owner)
        span = f"0-{len(records)-1}/{len(records)}" if records else "*/0"
        return httpx.Response(200, json=records, headers={"Content-Range": span})

    monkeypatch.setattr(visibility, "sb_post_rpc", grants)
    monkeypatch.setattr(api, "_sb_get_shared", get)

    async def rpc(name, args):
        calls.append(name)
        if name == NOTIFY:
            if fault == "muted_before_write" and not writes:
                rows(db, """insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled)
                    values ($1,$2,false)""", allowed, owner)
            writes.append(args["p_recipients"])
        result = sql(db, name, **args)
        if name == NOTIFY and fault == "ack_lost":
            raise TimeoutError("Lost after commit")
        return result

    def work():
        return asyncio.run(worker.process_effect(rpc, asyncio.Event()))

    first = [{"viewer_user_id": allowed, "push_enabled": fault != "fcm_opt_out"}]
    if fault == "fcm_opt_out":
        assert work() == "queued" and calls == [TAKE, ATOMIC, NOTIFY]
        cache.assert_awaited_once_with([allowed])
    elif fault in ("read_unavailable", "worker_disabled", "feed_disabled", "fcm_queue_disabled"):
        assert work() == "retry" and calls == [TAKE, ATOMIC, FINISH] and writes == []
        assert status(db, key) == "pending"
        for table in ("friend_emotion_feed", "web_push_events", "astor_jobs"):
            assert not rows(db, f"select from public.{table}")
        cache.assert_not_called()
        configure()
        rows(db, "update recovery_model.effects set available_at=now() where input_id=$1 and kind='notify'", key)
        assert work() == "queued" and calls[-3:] == [TAKE, ATOMIC, NOTIFY]
        cache.assert_awaited_once_with([allowed])
    else:
        assert work() == "uncertain" and calls == [TAKE, ATOMIC, NOTIFY] and writes == [first]
        cache.assert_not_called()
    if fault == "muted_before_write":
        assert status(db, key) == "started"
        age(db, key)
        assert work() == "skipped" and calls[-3:] == [TAKE, ATOMIC, NOTIFY]
        assert status(db, key) == "skipped" and writes == [first, []]
        for table in ("friend_emotion_feed", "web_push_events", "astor_jobs"):
            assert not rows(db, f"select from public.{table}")
    else:
        assert status(db, key) == "queued" and writes == [first]
        assert rows(db, "select viewer_user_id from public.friend_emotion_feed") == [{"viewer_user_id": allowed}]
        assert rows(db, "select owner_id from public.web_push_events") == [{"owner_id": allowed}]
        expected = ["refresh_friend_feed_v1", "send_web_push_v1"]
        if fault != "fcm_opt_out":
            expected.append("send_fcm_push_v1")
        assert sorted(r["job_type"] for r in rows(db, "select job_type from public.astor_jobs")) == sorted(expected)
    count = len(calls)
    assert work() == "idle" and calls[count:] == [TAKE]
