"""Server emotion visibility through the API and prior queued deliveries."""
from __future__ import annotations

import asyncio
from pathlib import Path
import sys
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

AI_ROOT = Path(__file__).resolve().parents[1]
for path in (AI_ROOT, AI_ROOT / "services", AI_ROOT / "services" / "ai_inference"):
    sys.path.insert(0, str(path))

import api_emotion_log as log
import api_emotion_submit as submit
import api_follow as follow
import api_nexus as nexus
import api_web_push as browser_push
import astor_worker as worker
import emotion_follower_visibility as visibility
import startup_snapshot_store as startup
from api_relationship_compat import register_relationship_compat_routes
from middleware_api_contract import install_api_contract_middleware

AUTHOR = "20b0483e-5729-4f8e-94ad-f43ae9d6e638"
VIEWER = "6edd38b6-0f3f-40ee-9d44-42df9a0206b1"
SECOND_VIEWER = "460edee1-0636-44de-8abe-3fedc2bf3741"
HEAD = "2026-11-21T03:45:56+00:00"
FEED_ITEM = {
    "id": 9,
    "viewer_user_id": VIEWER,
    "owner_user_id": AUTHOR,
    "owner_name": "感情を入力した人",
    "items": [{"type": "喜び", "strength": "strong"}],
    "created_at": HEAD,
}


def test_feed_unread_and_nexus_compat_recheck_current_owner_choices(monkeypatch):
    monkeypatch.delenv("FOLLOWER_SHARING_ENABLED", raising=False)
    state = {"allowed": True, "unavailable": False, "item_read": False}

    async def post_rpc(function, args, **_):
        assert function == "emotion_log_feed_with_read_state"
        assert args["p_viewer_user_id"] == VIEWER and args["p_limit"] in (1, 20)
        if state["unavailable"]:
            return httpx.Response(500, text="PRIVATE DATABASE DIAGNOSTIC")
        return httpx.Response(200, json={
            "items": [{**FEED_ITEM, "is_read": state["item_read"]}] if state["allowed"] else [],
            "last_read_at": None,
            "has_unread": state["allowed"],
        })

    monkeypatch.setattr(visibility, "sb_post_rpc", post_rpc)
    monkeypatch.setattr(log, "_resolve_user_id_from_token", AsyncMock(return_value=VIEWER))
    monkeypatch.setattr(follow, "_fetch_last_read_at", AsyncMock(return_value=None))
    monkeypatch.setattr(follow, "_fetch_latest_pending_request_head_and_count", AsyncMock(return_value=(None, 0)))
    app = FastAPI()
    install_api_contract_middleware(app)
    log.register_emotion_log_routes(app)
    nexus.register_nexus_routes(app)
    register_relationship_compat_routes(app)

    async def flow():
        headers = {"Authorization": "Bearer viewer"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="https://test.invalid", headers=headers) as http:
            response = await http.get("/emotion-log/feed")
            assert response.status_code == 200 and response.json()["items"][0]["id"] == 9
            assert response.headers["cache-control"] == "private, no-store"
            unread = await http.get("/emotion-log/unread-status")
            assert unread.headers["cache-control"] == "private, no-store"
            assert unread.json()["feed_unread"] and unread.json()["feed_head_created_at"] == HEAD
            state["item_read"] = True
            assert (await http.get("/emotion-log/feed")).json()["items"][0]["is_read"] is True
            assert (await http.get("/emotion-log/unread-status")).json()["feed_unread"] is True
            state["allowed"] = False
            assert (await http.get("/emotion-log/feed")).json()["items"] == []
            for alias in ("/nexus/emotion-log", "/friends/feed"):
                forwarded = await http.get(alias)
                assert forwarded.status_code == 200 and forwarded.json()["items"] == []
                assert forwarded.headers["cache-control"] == "private, no-store"
            assert (await http.get("/nexus")).headers["cache-control"] == "private, no-store"
            assert not (await http.get("/emotion-log/unread-status")).json()["feed_unread"]
            state["unavailable"] = True
            denied = await http.get("/emotion-log/feed")
            assert denied.status_code == 503 and "PRIVATE DATABASE DIAGNOSTIC" not in denied.text

    asyncio.run(flow())


def test_emotion_read_rejects_invalid_or_unavailable_timestamps_and_preserves_later_arrivals(monkeypatch):
    monkeypatch.setattr(log, "_resolve_user_id_from_token", AsyncMock(return_value=VIEWER))
    monkeypatch.setattr(log, "_fetch_last_read_at", AsyncMock(return_value=None))
    head = AsyncMock(return_value=HEAD)
    save = AsyncMock(return_value=True)
    monkeypatch.setattr(log, "_emotion_log_feed_head_created_at_for_viewer", head)
    monkeypatch.setattr(log, "_upsert_last_read_at", save)
    monkeypatch.setattr(log, "_invalidate_friend_api_caches", AsyncMock())
    app = FastAPI()
    log.register_emotion_log_routes(app)

    async def flow():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test.invalid",
                                     headers={"Authorization": "Bearer viewer"}) as http:
            endpoint = "/emotion-log/unread/read-feed"
            for timestamp, code in [("invalid", 422), ("2099-01-01T00:00:00Z", 409)]:
                response = await http.post(endpoint, json={"last_seen_created_at": timestamp})
                assert response.status_code == code
            save.assert_not_awaited()
            shown = "2026-01-01T00:00:00Z"
            response = await http.post(endpoint, json={"last_seen_created_at": shown})
            assert response.json()["last_read_at"] == shown
            save.assert_awaited_once_with("friend_feed_reads", VIEWER, shown)
            head.return_value = None
            response = await http.post(endpoint, json={"last_seen_created_at": HEAD})
            assert response.status_code == 409
            assert save.await_count == 1

    asyncio.run(flow())


def test_web_push_opens_only_the_permitted_emotion_item_and_reads_that_row(monkeypatch):
    event = "aa000000-0000-4000-8000-000000000001"
    notice = f"/account/web-push/notices/{event}"
    viewer_headers = {"Authorization": "viewer"}
    other_headers = {"Authorization": "other"}
    state = {"type": "emotion_log", "available": True, "read": False}

    async def auth(authorization):
        if authorization is None:
            return {}
        return {"id": VIEWER if authorization == "viewer" else SECOND_VIEWER}

    async def eligible(owner, event_id):
        if owner == VIEWER and event_id == event and state["available"]:
            return {"type": state["type"]}
        return None

    async def rpc(name, arguments):
        assert name == "web_push_emotion_feed_item"
        assert arguments["p_event"] == event and arguments["p_owner"] == VIEWER
        if arguments["p_mark_read"]:
            state["read"] = True
        return {**FEED_ITEM, "is_read": state["read"], "private_body": "never exposed"}

    monkeypatch.setattr(browser_push, "_fetch_auth_user", auth)
    monkeypatch.setattr(browser_push, "eligible_notice", eligible)
    access = AsyncMock(side_effect=rpc)
    monkeypatch.setattr(browser_push, "web_push_rpc", access)
    app = FastAPI()
    browser_push.register_web_push_routes(app)

    async def flow():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test.invalid") as http:
            assert (await http.get(notice)).status_code == 401
            assert (await http.post(notice + "/read")).status_code == 401
            assert (await http.get(notice, headers=other_headers)).status_code == 404
            assert (await http.post(notice + "/read", headers=other_headers)).status_code == 404
            access.assert_not_awaited()

            result = await http.get(notice, headers=viewer_headers)
            assert result.headers["cache-control"] == "private, no-store"
            info = result.json()
            assert info["feed_item_id"] == "9"
            assert info["feed_item"]["id"] == 9 and info["feed_item"]["is_read"] is False
            assert info["feed_item"]["items"] == FEED_ITEM["items"]
            assert "never exposed" not in result.text and not state["read"]

            for _ in range(2):
                result = await http.post(notice + "/read", headers=viewer_headers)
                assert result.json() == {"read": True}
            assert (await http.get(notice, headers=viewer_headers)).json()["feed_item"]["is_read"] is True

            state["type"] = "follow_request"
            assert (await http.get(notice, headers=viewer_headers)).json() == {"type": "follow_request"}
            assert (await http.post(notice + "/read", headers=viewer_headers)).status_code == 404
            state["available"] = False
            assert (await http.get(notice, headers=viewer_headers)).status_code == 404
            assert [call.args[1]["p_mark_read"] for call in access.await_args_list] == [False, True, True, False]

    asyncio.run(flow())


def test_read_cursor_persistence_never_rewinds_when_an_older_write_finishes_late(monkeypatch):
    saved = {}
    old = "2026-10-01T00:00:00Z"
    new = "2026-10-02T00:00:00Z"

    async def post(_path, *, json, prefer):
        assert prefer == "resolution=ignore-duplicates,return=minimal"
        saved.setdefault(json["user_id"], json["last_read_at"])
        return httpx.Response(201)

    async def flow():
        let_older_finish = asyncio.Event()
        older_started = asyncio.Event()

        async def patch(_path, *, params, json, prefer):
            assert prefer == "return=minimal"
            candidate = json["last_read_at"]
            assert params == {"user_id": f"eq.{VIEWER}", "last_read_at": f"lt.{candidate}"}
            if candidate == old:
                older_started.set()
                await let_older_finish.wait()
            if saved[VIEWER] < candidate:
                saved[VIEWER] = candidate
            return httpx.Response(204)

        monkeypatch.setattr(follow, "_sb_post", post)
        monkeypatch.setattr(follow, "_sb_patch", patch)
        delayed = asyncio.create_task(follow._upsert_last_read_at("friend_feed_reads", VIEWER, old))
        await older_started.wait()
        assert await follow._upsert_last_read_at("friend_feed_reads", VIEWER, new)
        let_older_finish.set()
        assert await delayed
        assert saved[VIEWER] == new

    asyncio.run(flow())


def test_startup_replaces_stale_emotion_flags_without_mutating_cached_snapshot(monkeypatch):
    old_unread = {"feed_unread": True, "requests_unread": False}
    old_snapshot = {"sections": {"emotion_log_unread": old_unread, "friends_unread": old_unread},
                    "flags": {"has_any_emotion_log_unread": True, "has_any_friends_unread": True,
                              "has_popup_notice": True}}
    monkeypatch.setattr(startup, "STARTUP_SNAPSHOT_ENABLED", True)
    monkeypatch.setattr(startup, "get_or_compute", AsyncMock(return_value=old_snapshot))
    current = AsyncMock(return_value={"feed_unread": False, "feed_last_read_at": HEAD})
    monkeypatch.setattr(follow, "get_current_emotion_log_unread_for_user", current)

    actual = asyncio.run(startup.get_startup_snapshot(VIEWER))
    current.assert_awaited_once_with(VIEWER)
    assert actual["sections"]["emotion_log_unread"] == {
        "feed_unread": False, "requests_unread": False, "feed_last_read_at": HEAD}
    assert actual["sections"]["friends_unread"] == actual["sections"]["emotion_log_unread"]
    assert actual["flags"] == {"has_any_emotion_log_unread": False, "has_any_friends_unread": False,
                               "has_popup_notice": True}
    assert old_snapshot["flags"]["has_any_emotion_log_unread"] and old_unread["feed_unread"]


def test_submit_needs_sender_grant_as_well_as_receiver_opt_in(monkeypatch):
    monkeypatch.setattr(submit, "_fetch_follow_viewer_ids", AsyncMock(return_value=[VIEWER, SECOND_VIEWER]))
    not_permitted = AsyncMock(return_value=[VIEWER])
    monkeypatch.setattr(submit, "permitted_emotion_recipients", not_permitted)
    observed = []

    async def receiver_preferences(*, viewer_user_ids, owner_user_id, require_read):
        observed.append((viewer_user_ids, owner_user_id, require_read))
        return []

    monkeypatch.setattr(submit, "_filter_viewer_ids_by_emotion_notification_settings", receiver_preferences)
    insert = AsyncMock()
    push = AsyncMock()
    monkeypatch.setattr(submit, "_insert_emotion_log_feed_rows", insert)
    monkeypatch.setattr(submit, "_push_notify_followers_about_emotion", push)
    asyncio.run(submit._notify_follow_viewers_about_emotion(
        owner_user_id=AUTHOR, emotion_details=FEED_ITEM["items"], created_at=HEAD))
    not_permitted.assert_awaited_once_with(AUTHOR, [VIEWER, SECOND_VIEWER])
    assert observed == [([VIEWER], AUTHOR, True)]
    insert.assert_not_awaited()
    push.assert_not_awaited()


@pytest.fixture
def current_consent(monkeypatch):
    # Keep the worker's consent checks active, including the final owner/recipient read.
    import health_consent_guard
    async def receipt(name, payload, **kwargs):
        assert name == "emlis_server_health_consent"
        assert payload["p_user_id"] in {AUTHOR, VIEWER, SECOND_VIEWER}
        return httpx.Response(200, json={"version": "fixture", "revision": 1, "granted": True})
    monkeypatch.setattr(health_consent_guard, "sb_post_rpc", receipt)


def test_queue_rechecks_actor_and_filters_tokens_before_push(monkeypatch, current_consent):
    packet = {"body": "通知本文", "event_type": "emotion_log", "recipient_mode": "user_ids",
              "actor_user_id": AUTHOR, "recipient_user_ids": [VIEWER, SECOND_VIEWER]}
    token_owner = AsyncMock(return_value={"permitted-token": SECOND_VIEWER})
    monkeypatch.setattr(worker, "_resolve_emotion_log_push_targets", token_owner)
    permission = AsyncMock(return_value=[SECOND_VIEWER])
    monkeypatch.setattr(worker, "_filter_current_emotion_recipients", permission)
    sent = AsyncMock(return_value={"status": "sent"})
    monkeypatch.setattr(worker, "_send_fcm_push", sent)

    result = asyncio.run(worker._handle_send_fcm_push_v1(user_id=AUTHOR, payload=packet))
    assert result["status"] == "sent" and result["recipient_count"] == 1
    permission.assert_awaited_once_with(viewer_user_ids=[VIEWER, SECOND_VIEWER], owner_user_id=AUTHOR)
    token_owner.assert_awaited_once_with([SECOND_VIEWER])
    assert sent.await_args.kwargs["tokens"] == ["permitted-token"]
    assert sent.await_args.kwargs["data"]["user_id"] == SECOND_VIEWER

    sent.reset_mock()
    skipped = asyncio.run(worker._handle_send_fcm_push_v1(user_id=VIEWER, payload=packet))
    assert skipped["status"] == "skipped_invalid_emotion_notification"
    sent.assert_not_awaited()

    permission.side_effect = RuntimeError("EmotionLog visibility unavailable")
    with pytest.raises(RuntimeError, match="visibility unavailable"):
        asyncio.run(worker._handle_send_fcm_push_v1(user_id=AUTHOR, payload=packet))
    sent.assert_not_awaited()


def test_emotion_push_binds_distinct_recipients_and_rejects_a_prefilled_owner(monkeypatch, current_consent):
    recipients = [VIEWER, SECOND_VIEWER]
    sent = AsyncMock(return_value={"status": "sent"})
    permission = AsyncMock(return_value=recipients)
    packet = {"body": "送信者さんが喜びを入力しました", "event_type": "emotion_log",
              "recipient_mode": "user_ids", "actor_user_id": AUTHOR, "recipient_user_ids": recipients,
              "data": {"type": "emotion_log", "target": "emotion_log"}, "exclude_user_ids": [AUTHOR]}
    tokens_by_owner = {VIEWER: "viewer-device", SECOND_VIEWER: "second-device", AUTHOR: "author-device"}
    tokens = AsyncMock(side_effect=lambda ids: {tokens_by_owner[uid]: uid for uid in ids})
    monkeypatch.setattr(worker, "_resolve_emotion_log_push_targets", tokens)
    monkeypatch.setattr(worker, "_filter_current_emotion_recipients", permission)
    monkeypatch.setattr(worker, "_send_fcm_push", sent)

    delivered = asyncio.run(worker._handle_send_fcm_push_v1(user_id=AUTHOR, payload=packet))
    assert delivered["token_count"] == 2
    assert [(call.kwargs["tokens"], call.kwargs["data"]) for call in sent.await_args_list] == [
        ([tokens_by_owner[uid]], {**packet["data"], "user_id": uid}) for uid in recipients
    ]
    sent.reset_mock()
    spoofed = asyncio.run(worker._handle_send_fcm_push_v1(user_id=AUTHOR, payload={
        **packet, "data": {**packet["data"], "user_id": AUTHOR},
    }))
    assert spoofed["status"] == "skipped_invalid_emotion_notification"
    sent.assert_not_awaited()


def test_direct_emotion_push_uses_the_same_recipient_route(monkeypatch):
    sent = AsyncMock(return_value={"status": "sent"})
    monkeypatch.setattr(submit, "FCM_PUSH_ENABLED", True)
    monkeypatch.setattr(submit, "FCM_PUSH_QUEUE_ENABLED", False)
    monkeypatch.setattr(submit, "_is_fcm_enabled", lambda: True)
    monkeypatch.setattr(submit, "_resolve_emotion_log_push_targets", AsyncMock(
        side_effect=lambda ids: {f"token:{uid}": uid for uid in ids}))
    monkeypatch.setattr(submit, "_filter_current_emotion_recipients", AsyncMock(return_value=[VIEWER]))
    monkeypatch.setattr(submit, "_send_fcm_push", sent)
    asyncio.run(submit._push_notify_followers_about_emotion(
        viewer_user_ids=[VIEWER, SECOND_VIEWER], owner_user_id=AUTHOR, owner_name="送信者",
        emotion_details=[{"type": "喜び", "strength": "medium"}], created_at=HEAD,
    ))
    assert sent.await_args.kwargs["tokens"] == [f"token:{VIEWER}"]
    assert sent.await_args.kwargs["data"] == {"type": "emotion_log", "target": "emotion_log", "user_id": VIEWER}


def test_recipient_rpc_must_only_return_the_checked_uuids(monkeypatch):
    monkeypatch.setattr(visibility, "sb_post_rpc", AsyncMock(return_value=httpx.Response(
        200, json=[VIEWER, SECOND_VIEWER])))
    with pytest.raises(RuntimeError, match="visibility unavailable"):
        asyncio.run(visibility.permitted_emotion_recipients(AUTHOR, [VIEWER]))
