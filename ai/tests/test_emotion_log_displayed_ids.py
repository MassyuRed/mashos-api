"""Exercise the authenticated feed, cursor and per-row receipt contracts offline."""

import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

import api_emotion_log as log
import emotion_follower_visibility as visibility
from middleware_api_contract import install_api_contract_middleware


VIEWER = "00000000-0000-4000-8000-000000000001"
AUTHOR = "00000000-0000-4000-8000-000000000002"
AT = "2026-12-10T10:01:02.123456Z"
FEED = "/emotion-log/feed"
READ = "/emotion-log/unread/read-feed"
MARKER = "displayed_ids_only"
ITEM = {
    "id": 21, "viewer_user_id": VIEWER, "owner_user_id": AUTHOR, "owner_name": "架空",
    "items": [{"type": "喜び", "strength": "strong"}], "created_at": AT, "is_read": False,
}


@pytest.fixture
def request_api(monkeypatch):
    monkeypatch.setattr(log, "_resolve_user_id_from_token", AsyncMock(return_value=VIEWER))
    monkeypatch.setattr(log, "_fetch_last_read_at", AsyncMock(return_value=None))
    monkeypatch.setattr(log, "_invalidate_friend_api_caches", AsyncMock())
    monkeypatch.setattr(log, "_emotion_log_feed_head_created_at_for_viewer", AsyncMock(return_value=AT))
    monkeypatch.setattr(log, "_upsert_last_read_at", AsyncMock(return_value=True))
    monkeypatch.setattr(visibility, "sb_post_rpc", AsyncMock())
    app = FastAPI()
    install_api_contract_middleware(app)
    log.register_emotion_log_routes(app)

    def request(path, *, body=None, signed_in=True):
        async def run():
            headers = {"Authorization": "Bearer viewer"} if signed_in else {}
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="https://test.invalid", headers=headers) as client:
                if body is None:
                    return await client.get(path)
                return await client.post(path, json=body)
        return asyncio.run(run())
    return request


def test_feed_and_older_pages_do_not_mark_visible_items(request_api):
    rpc = visibility.sb_post_rpc
    rpc.return_value = httpx.Response(200, json={
        "items": [ITEM], "has_unread": True, "last_read_at": None,
    })
    result = request_api(FEED)
    assert result.headers["cache-control"] == "private, no-store"
    assert result.json()["supports_displayed_ids"] is True
    assert result.json()["items"][0]["is_read"] is False
    rpc.assert_awaited_once_with("emotion_log_feed_with_read_state", {
        "p_viewer_user_id": VIEWER, "p_limit": 20,
    }, timeout=5.0)
    rpc.return_value = httpx.Response(200, json=[dict(ITEM, id=20, is_read=True), dict(ITEM, id=19)])
    page = request_api(FEED + "?before_id=21")
    assert page.headers["cache-control"] == "private, no-store"
    assert page.json()["supports_displayed_ids"] is True
    assert [(row["id"], row["is_read"]) for row in page.json()["items"]] == [(20, True), (19, False)]
    rpc.assert_awaited_with("emlis_notice_page", {"p_viewer": VIEWER, "p_before": 21}, timeout=5.0)
    rpc.return_value = httpx.Response(200, json=[])
    assert request_api(FEED + "?before_id=19").json()["items"] == []
    log._upsert_last_read_at.assert_not_awaited()


@pytest.mark.parametrize("cursor", ["", "0", "1.0", "-1", "01", "a", "1e3", str(2**63)])
def test_malformed_cursor_never_restarts_first_page(request_api, cursor):
    assert request_api(FEED + "?before_id=" + cursor).status_code == 422
    visibility.sb_post_rpc.assert_not_awaited()


@pytest.mark.parametrize("page,status", [
    (None, 409), ([dict(ITEM, viewer_user_id=AUTHOR)], 503),
    ([dict(ITEM, is_read=1)], 503), ([ITEM, ITEM], 503),
    ([dict(ITEM, id=22)], 503), ([dict(ITEM, id=i) for i in range(1, 22)], 503),
])
def test_changed_access_or_invalid_page_returns_no_rows(request_api, page, status):
    visibility.sb_post_rpc.return_value = httpx.Response(200, content="null" if page is None else None, json=page)
    response = request_api(FEED + "?before_id=22")
    assert response.status_code == status
    assert "架空" not in response.text and "items" not in response.json()


@pytest.mark.parametrize("ids", [[21], [8, 21, 2], list(range(1, 21))])
def test_only_displayed_ids_are_acknowledged(request_api, ids):
    rpc = visibility.sb_post_rpc
    rpc.return_value = httpx.Response(200, json=True)
    response = request_api(READ, body={"displayed_ids": ids, "last_seen_created_at": MARKER})
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "last_read_at": None}
    rpc.assert_awaited_once_with("emlis_notice_read", {"p_viewer": VIEWER, "p_ids": ids}, timeout=5.0)
    log._invalidate_friend_api_caches.assert_awaited_once_with(VIEWER)
    log._emotion_log_feed_head_created_at_for_viewer.assert_not_awaited()
    log._upsert_last_read_at.assert_not_awaited()


@pytest.mark.parametrize("invalid", [
    [], None, [0], [-1], [True], ["21"], [1.0], [2**63], [21, 21], list(range(1, 22)), "21",
])
def test_invalid_ids_do_not_advance_timestamp(request_api, invalid):
    assert request_api(READ, body={"displayed_ids": invalid, "last_seen_created_at": MARKER}).status_code == 422
    visibility.sb_post_rpc.assert_not_awaited()
    log._upsert_last_read_at.assert_not_awaited()


@pytest.mark.parametrize("body", [
    {"displayed_ids": [1]}, {"last_seen_created_at": MARKER},
    {"displayed_ids": [1], "last_seen_created_at": AT},
    {"displayed_ids": None, "last_seen_created_at": AT},
    {"displayed_ids": [1], "last_seen_created_at": MARKER, "p_viewer": AUTHOR},
    {"displayed_id": [21]},
])
def test_no_mixed_or_partial_receipt_falls_back_to_bulk_read(request_api, body):
    assert request_api(READ, body=body).status_code == 422
    visibility.sb_post_rpc.assert_not_awaited()
    log._upsert_last_read_at.assert_not_awaited()


@pytest.mark.parametrize("status,answer,expected", [(200, False, 409), (200, 1, 503), (500, "private", 503)])
def test_denied_or_failed_receipts_do_not_advance_timestamp(request_api, status, answer, expected):
    visibility.sb_post_rpc.return_value = httpx.Response(status, json=answer)
    response = request_api(READ, body={"displayed_ids": [1, 2], "last_seen_created_at": MARKER})
    assert response.status_code == expected and "private" not in response.text
    log._invalidate_friend_api_caches.assert_not_awaited()
    log._upsert_last_read_at.assert_not_awaited()


def test_no_unauthenticated_page_or_write(request_api):
    assert request_api(FEED + "?before_id=21", signed_in=False).status_code == 401
    body = {"displayed_ids": [21], "last_seen_created_at": MARKER}
    assert request_api(READ, body=body, signed_in=False).status_code == 401
    visibility.sb_post_rpc.assert_not_awaited()
    log._upsert_last_read_at.assert_not_awaited()


def test_existing_timestamp_client_still_works(request_api):
    response = request_api(READ, body={"last_seen_created_at": AT})
    assert response.status_code == 200 and response.json()["last_read_at"] == AT
    visibility.sb_post_rpc.assert_not_awaited()
    log._upsert_last_read_at.assert_awaited_once_with("friend_feed_reads", VIEWER, AT)
