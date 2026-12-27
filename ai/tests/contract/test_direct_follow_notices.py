"""Exercise the authenticated routes without real users, credentials, or deliveries."""
import asyncio
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from fastapi import HTTPException


def test_follow_notices_are_private_and_never_pop_up(notice_client, monkeypatch):
    import api_notice
    import notice_store

    owner, stranger = str(UUID(int=40)), str(UUID(int=41))
    events = [
        {"id": str(UUID(int=n)), "published_at": f"2026-12-{n:02d}T15:00:00+00:00",
         "display_name": "テスト", "follower_user_id": str(UUID(int=100 + n)), "read_at": None}
        for n in range(10, 0, -1)
    ]
    official = [
        dict(id=str(UUID(int=n)), title="運営", body="更新のお知らせ", status="active", priority=priority,
             published_at="2026-12-08T10:00:00Z", requires_popup=False)
        for n, priority in [(20, "high"), (21, "normal"), (22, "low")]
    ]
    seen = []

    async def who(authorization):
        return {"Bearer a": owner, "Bearer b": stranger}[authorization]

    async def rpc(fn, payload):
        account = payload["p_owner"]
        mine = events if account == owner else []
        if fn == "emlis_follow_notice_page":
            start = payload["p_offset"]
            return httpx.Response(200, json={
                "unread_count": sum(not row["read_at"] for row in mine),
                "items": mine[start:start + payload["p_limit"]],
            })
        assert fn == "emlis_read_follow_notices"
        seen.append(payload)
        matching = [row for row in mine if row["id"] in payload["p_ids"] and not row["read_at"]]
        for row in matching:
            row["read_at"] = "2026-12-27T00:00:00Z"
        return httpx.Response(200, json=len(matching))

    async def details(ids):
        assert not any(key.startswith("follow:") for key in ids)
        return [row for row in official if row["id"] in ids]

    store = api_notice.store
    monkeypatch.setattr(api_notice, "_require_user_id", who)
    monkeypatch.setattr(notice_store, "APP_NOTICES_ENABLED", True)
    monkeypatch.setattr(notice_store, "sb_post_rpc", rpc)
    monkeypatch.setattr(store, "_client_tier", AsyncMock(return_value="free"))
    monkeypatch.setattr(store, "_fetch_current_notice_catalog_rows", AsyncMock(return_value=official))
    monkeypatch.setattr(store, "_fetch_notice_history_catalog_rows", AsyncMock(return_value=official))
    monkeypatch.setattr(store, "_fetch_notice_rows_by_ids", details)
    monkeypatch.setattr(store, "_fetch_state_rows_for_user", AsyncMock(return_value={}))
    monkeypatch.setattr(store, "_upsert_state_rows", AsyncMock(side_effect=AssertionError("shared write")))
    headers = {"Authorization": "Bearer a", "X-Platform": "web"}
    other = dict(headers, Authorization="Bearer b")

    current = notice_client.get("/notices/current", headers=headers).json()
    assert current["badge"] == {"show": True, "count": 13}
    assert current["popup_notice"] is None
    assert notice_client.get("/notices/current", headers=other).json()["unread_count"] == 3
    assert "テスト" not in notice_client.get("/notices/history", headers=other).text
    ordered = []
    for offset in range(0, 13, 3):
        page = notice_client.get("/notices/history", params={"limit": 3, "offset": offset}, headers=headers).json()
        assert page["unread_count"] == 13
        assert page["next_offset"] == (offset + 3 if offset < 12 else None)
        ordered.extend(page["items"])
    ids = ["follow:" + row["id"] for row in events]
    assert [row["notice_id"] for row in ordered] == [
        official[0]["id"], *ids[:3], official[1]["id"], *ids[3:], official[2]["id"],
    ]
    assert ordered[1]["title"] == "テストさんからフォローされました"
    assert ordered[1]["title"] == ordered[2]["title"]
    assert ordered[1]["follower_user_id"] == events[0]["follower_user_id"]
    assert ordered[2]["follower_user_id"] == events[1]["follower_user_id"]
    assert ordered[0]["follower_user_id"] is None
    assert "share_code" not in ordered[1]
    assert ordered[1]["category"] == "direct_follow"
    assert ordered[1]["published_at"] == events[0]["published_at"]
    assert not seen

    def mark(h, keys):
        return notice_client.post("/notices/read", json={"notice_ids": keys}, headers=h)

    assert mark(other, ids[:2]).json()["updated_count"] == 0
    assert mark(headers, ["follow:bad"]).status_code == 400
    assert mark(headers, [ids[0], ids[0], ids[2]]).json() == {"status": "ok", "updated_count": 2, "unread_count": 11}
    assert mark(headers, [ids[0]]).json()["updated_count"] == 0
    assert notice_client.get("/notices/current", headers=headers).json()["unread_count"] == 11
    rows = notice_client.get("/notices/history", headers=headers).json()["items"]
    assert [row["notice_id"] for row in rows if row["is_read"]] == [ids[0], ids[2]]
    assert seen[0]["p_owner"] == stranger and seen[1]["p_owner"] == owner


@pytest.mark.parametrize("status,body,expected", [
    (200, False, 409), (403, {"code": "42501", "message": "relationship_unavailable"}, 404),
    (503, None, 502),
])
def test_follow_rechecks_approval_blocks_and_failed_writes(monkeypatch, status, body, expected):
    import api_follow_graph as graph

    monkeypatch.setattr(graph, "_sb_post_rpc", AsyncMock(return_value=httpx.Response(status, json=body)))
    with pytest.raises(HTTPException) as error:
        asyncio.run(graph._insert_direct_follow("viewer", "owner"))
    assert error.value.status_code == expected
