from __future__ import annotations


def test_notices_current_contract_headers_and_shape(notice_client, monkeypatch):
    import api_notice as notice_module

    async def fake_require_user_id(_authorization):
        return "user-123"

    async def fake_fetch_current_notice_bundle(_user_id: str, _client_meta):
        return {
            "feature_enabled": True,
            "unread_count": 2,
            "has_unread": True,
            "badge": {
                "show": True,
                "count": 2,
            },
            "popup_notice": {
                "notice_id": "notice-1",
                "notice_key": "update_2026_03_19_ios",
                "version": 1,
                "title": "アップデート版を配布しました",
                "body": "不具合修正を含む最新版はアプリページから確認できます。",
                "body_format": "inline_links_v1",
                "body_segments": [
                    {"type": "text", "text": "不具合修正を含む最新版は"},
                    {"type": "action", "text": "アプリページ", "action_key": "app_page"},
                    {"type": "text", "text": "から確認できます。"},
                ],
                "actions": [
                    {
                        "key": "app_page",
                        "label": "アプリページ",
                        "kind": "url",
                        "route": None,
                        "params": {},
                        "url": "https://example.com/app",
                        "placement": "both",
                    }
                ],
                "category": "update",
                "priority": "high",
                "published_at": "2026-03-19T09:00:00Z",
                "is_read": False,
                "read_at": None,
                "popup_seen_at": None,
                "cta": {
                    "kind": "none",
                    "label": None,
                    "route": None,
                    "params": {},
                    "url": None,
                },
            },
        }

    monkeypatch.setattr(notice_module, "_require_user_id", fake_require_user_id)
    monkeypatch.setattr(notice_module.store, "fetch_current_notice_bundle", fake_fetch_current_notice_bundle)

    response = notice_client.get(
        "/notices/current",
        headers={
            "Authorization": "Bearer test-token",
            "X-App-Version": "1.2.3",
            "X-App-Build": "123",
            "X-Platform": "ios",
        },
    )

    assert response.status_code == 200, response.text
    assert response.headers["X-Cocolon-Contract-Id"] == "notice.current.v1"
    body = response.json()
    assert body["feature_enabled"] is True
    assert body["unread_count"] == 2
    assert body["has_unread"] is True
    assert body["badge"]["show"] is True
    assert body["popup_notice"]["notice_id"] == "notice-1"
    assert body["popup_notice"]["body_format"] == "inline_links_v1"
    assert body["popup_notice"]["body_segments"][1]["action_key"] == "app_page"
    assert body["popup_notice"]["actions"][0]["placement"] == "both"
    assert body["popup_notice"]["cta"]["kind"] == "none"



def test_notices_history_contract_shape(notice_client, monkeypatch):
    import api_notice as notice_module

    async def fake_require_user_id(_authorization):
        return "user-123"

    async def fake_list_notice_history(_user_id: str, _client_meta, *, limit: int, offset: int):
        assert limit == 30
        assert offset == 0
        return {
            "feature_enabled": True,
            "items": [
                {
                    "notice_id": "notice-1",
                    "notice_key": "update_2026_03_19_ios",
                    "version": 1,
                    "title": "アップデート版を配布しました",
                    "body": "不具合修正を含む最新版はアプリページから確認できます。",
                    "body_format": "inline_links_v1",
                    "body_segments": [
                        {"type": "text", "text": "不具合修正を含む最新版は"},
                        {"type": "action", "text": "アプリページ", "action_key": "app_page"},
                        {"type": "text", "text": "から確認できます。"},
                    ],
                    "actions": [
                        {
                            "key": "app_page",
                            "label": "アプリページ",
                            "kind": "url",
                            "route": None,
                            "params": {},
                            "url": "https://example.com/app",
                            "placement": "both",
                        },
                        {
                            "key": "mash_x",
                            "label": "Mash公式X",
                            "kind": "url",
                            "route": None,
                            "params": {},
                            "url": "https://example.com/x",
                            "placement": "inline",
                        },
                    ],
                    "category": "update",
                    "priority": "high",
                    "published_at": "2026-03-19T09:00:00Z",
                    "is_read": False,
                    "read_at": None,
                    "popup_seen_at": "2026-03-19T10:00:00Z",
                    "cta": {
                        "kind": "url",
                        "label": "App Storeを開く",
                        "route": None,
                        "params": {},
                        "url": "https://example.com/app",
                    },
                }
            ],
            "limit": 30,
            "offset": 0,
            "has_more": False,
            "next_offset": None,
            "unread_count": 1,
        }

    monkeypatch.setattr(notice_module, "_require_user_id", fake_require_user_id)
    monkeypatch.setattr(notice_module.store, "list_notice_history", fake_list_notice_history)

    response = notice_client.get(
        "/notices/history",
        headers={
            "Authorization": "Bearer test-token",
            "X-App-Version": "1.2.3",
            "X-App-Build": "123",
            "X-Platform": "ios",
        },
    )

    assert response.status_code == 200, response.text
    assert response.headers["X-Cocolon-Contract-Id"] == "notice.history.list.v1"
    body = response.json()
    assert body["feature_enabled"] is True
    assert body["unread_count"] == 1
    assert len(body["items"]) == 1
    assert body["items"][0]["title"] == "アップデート版を配布しました"
    assert body["items"][0]["actions"][1]["key"] == "mash_x"
    assert body["items"][0]["cta"]["kind"] == "url"



def test_notice_store_resolves_inline_actions_to_public_shape():
    import notice_store

    row = {
        "id": "notice-inline-1",
        "notice_key": "notice_inline",
        "version": 1,
        "title": "リンク付きお知らせ",
        "body": "最新版は{{app_page}}から確認できます。最新情報は{{mash_x}}をご覧ください。",
        "body_format": "plain_text",
        "actions_json": [
            {
                "key": "app_page",
                "label": "アプリページ",
                "kind": "url",
                "url": "https://example.com/app",
                "placement": "both",
            },
            {
                "key": "mash_x",
                "label": "Mash公式X",
                "kind": "url",
                "url": "https://example.com/x",
                "placement": "inline",
            },
        ],
        "category": "update",
        "priority": "normal",
        "published_at": "2026-03-21T00:00:00Z",
        "cta_kind": "none",
        "cta_label": None,
        "cta_route": None,
        "cta_params_json": {},
        "cta_url": None,
    }

    item = notice_store._notice_public(row, state_row=None)

    assert item["body"] == "最新版はアプリページから確認できます。最新情報はMash公式Xをご覧ください。"
    assert item["body_format"] == "inline_links_v1"
    assert [segment["type"] for segment in item["body_segments"]] == [
        "text",
        "action",
        "text",
        "action",
        "text",
    ]
    assert [action["key"] for action in item["actions"]] == ["app_page", "mash_x"]
    assert item["actions"][0]["placement"] == "both"
    assert item["actions"][1]["placement"] == "inline"



def test_notices_read_is_idempotent(notice_client, monkeypatch):
    import api_notice as notice_module

    state = {"calls": 0}

    async def fake_require_user_id(_authorization):
        return "user-123"

    async def fake_mark_notices_read(_user_id: str, notice_ids):
        assert notice_ids == ["notice-1"]
        state["calls"] += 1
        return 1 if state["calls"] == 1 else 0

    async def fake_fetch_current_notice_bundle(_user_id: str, _client_meta):
        return {
            "feature_enabled": True,
            "unread_count": 0,
            "has_unread": False,
            "badge": {"show": False, "count": 0},
            "popup_notice": None,
        }

    monkeypatch.setattr(notice_module, "_require_user_id", fake_require_user_id)
    monkeypatch.setattr(notice_module.store, "mark_notices_read", fake_mark_notices_read)
    monkeypatch.setattr(notice_module.store, "fetch_current_notice_bundle", fake_fetch_current_notice_bundle)

    headers = {
        "Authorization": "Bearer test-token",
        "X-App-Version": "1.2.3",
        "X-App-Build": "123",
        "X-Platform": "ios",
    }
    payload = {"notice_ids": ["notice-1"]}

    response1 = notice_client.post("/notices/read", headers=headers, json=payload)
    response2 = notice_client.post("/notices/read", headers=headers, json=payload)

    assert response1.status_code == 200, response1.text
    assert response2.status_code == 200, response2.text
    assert response1.headers["X-Cocolon-Contract-Id"] == "notice.read.mark.v1"
    assert response2.headers["X-Cocolon-Contract-Id"] == "notice.read.mark.v1"
    assert response1.json()["updated_count"] == 1
    assert response2.json()["updated_count"] == 0
    assert response2.json()["unread_count"] == 0



def test_notices_popup_seen_is_idempotent(notice_client, monkeypatch):
    import api_notice as notice_module

    async def fake_require_user_id(_authorization):
        return "user-123"

    async def fake_mark_notice_popup_seen(_user_id: str, notice_id: str):
        assert notice_id == "notice-1"
        return True

    monkeypatch.setattr(notice_module, "_require_user_id", fake_require_user_id)
    monkeypatch.setattr(notice_module.store, "mark_notice_popup_seen", fake_mark_notice_popup_seen)

    headers = {"Authorization": "Bearer test-token"}
    payload = {"notice_id": "notice-1"}

    response1 = notice_client.post("/notices/popup-seen", headers=headers, json=payload)
    response2 = notice_client.post("/notices/popup-seen", headers=headers, json=payload)

    assert response1.status_code == 200, response1.text
    assert response2.status_code == 200, response2.text
    assert response1.headers["X-Cocolon-Contract-Id"] == "notice.popup_seen.mark.v1"
    assert response2.headers["X-Cocolon-Contract-Id"] == "notice.popup_seen.mark.v1"
    assert response1.json()["popup_seen"] is True
    assert response2.json()["popup_seen"] is True


def test_popup_dismissal_and_notice_read_preserve_each_others_receipts(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    from notice_store import NoticeStore

    store = NoticeStore()
    state = {}

    async def upsert(rows):
        for row in rows:
            state.update(row)

    monkeypatch.setattr(store, "_fetch_notice_rows_by_ids", AsyncMock(return_value=[{"id": "notice-1"}]))
    # Both writers read the same snapshot from before either operation.
    monkeypatch.setattr(store, "_fetch_state_rows_for_user", AsyncMock(return_value={}))
    monkeypatch.setattr(store, "_upsert_state_rows", upsert)

    async def apply_both():
        assert await store.mark_notices_read("owner", ["notice-1"]) == 1
        assert await store.mark_notice_popup_seen("owner", "notice-1") is True
        assert state["popup_seen_at"] and state["read_at"]
        state.clear()
        assert await store.mark_notice_popup_seen("owner", "notice-1") is True
        assert await store.mark_notices_read("owner", ["notice-1"]) == 1
        assert state["popup_seen_at"] and state["read_at"]

    asyncio.run(apply_both())
