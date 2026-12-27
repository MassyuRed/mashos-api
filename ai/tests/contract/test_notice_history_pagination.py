from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock


def test_notice_history_reaches_old_visible_rows_with_exact_read_state(notice_client, monkeypatch):
    import api_notice
    import notice_store

    anchor = datetime(2000, 12, 31, tzinfo=timezone.utc)
    rows = [dict(id=f"notice-{index:03d}", title=f"Notice {index}", body=f"Full body {index}",
                 published_at=(anchor - timedelta(days=index)).isoformat(),
                 end_at_utc=anchor.isoformat(), status="archived",
                 priority="high" if index == 329 else "normal") for index in range(330)]
    rows.extend(dict(rows[0], id=f"excluded-{index}", **change) for index, change in enumerate([
        {"status": "draft"}, {"target_tiers_json": ["premium"]},
        {"target_platform_json": ["android"]}, {"min_app_version": "99.0"},
        {"start_at_utc": "2099-01-01T00:00:00Z"},
    ]))
    calls = []

    async def owner(_authorization):
        return "verified-owner"

    async def tier(user_id):
        assert user_id == "verified-owner"
        return "free"

    async def select(table, *, params):
        calls.append((table, dict(params)))
        if table == notice_store.APP_NOTICE_USER_STATES_TABLE:
            assert params["user_id"] == "eq.verified-owner"
            read_ids = {"notice-000", "notice-310", "notice-329"}
            return [dict(notice_id=notice_id, read_at="2001-01-01T00:00:00Z")
                    for notice_id in read_ids if f'"{notice_id}"' in params["notice_id"]]
        assert table == notice_store.APP_NOTICES_TABLE
        if "id" in params:
            assert params["select"] == "*"
            return [row for row in reversed(rows) if f'"{row["id"]}"' in params["id"]]
        assert params["status"] == "neq.draft"
        assert params["order"] == "published_at.desc,created_at.desc,id.desc"
        assert params["select"] == notice_store.NOTICE_CURRENT_ROW_SELECT
        catalog = sorted((row for row in rows if row["status"] != "draft"),
                         key=lambda row: (row["published_at"], row["id"]), reverse=True)
        start, size = int(params["offset"]), min(int(params["limit"]), 57)
        return [{key: row[key] for key in params["select"].split(",") if key in row}
                for row in catalog[start : start + size]]

    monkeypatch.setattr(api_notice, "_require_user_id", owner)
    monkeypatch.setattr(notice_store, "APP_NOTICES_ENABLED", True)
    monkeypatch.setattr(notice_store, "_follow_page", AsyncMock(return_value=(0, [])))
    monkeypatch.setattr(api_notice.store, "_client_tier", tier)
    monkeypatch.setattr(api_notice.store, "_select_rows", select)
    headers = {"Authorization": "Bearer test-token", "X-Platform": "ios", "X-App-Version": "1.2.3"}

    deep = notice_client.get("/notices/history", params={"offset": 310, "limit": 3}, headers=headers)
    assert deep.status_code == 200, deep.text
    deep_page = deep.json()
    assert [item["notice_id"] for item in deep_page["items"]] == ["notice-309", "notice-310", "notice-311"]
    assert [item["is_read"] for item in deep_page["items"]] == [False, True, False]
    assert deep_page["items"][1]["body"] == "Full body 310"
    assert (deep_page["unread_count"], deep_page["has_more"], deep_page["next_offset"]) == (327, True, 313)
    assert [int(params["offset"]) for _, params in calls if "offset" in params] == [0, 57, 114, 171, 228, 285, 334]
    assert len([params for _, params in calls if "id" in params]) == 1
    assert all(int(params["limit"]) <= 100 for _, params in calls)

    first = notice_client.get("/notices/history", params={"limit": 1}, headers=headers).json()
    assert first["items"][0]["notice_id"] == "notice-329"
    tail = notice_client.get("/notices/history", params={"offset": 328, "limit": 3}, headers=headers).json()
    assert [item["notice_id"] for item in tail["items"]] == ["notice-327", "notice-328"]
    assert (tail["unread_count"], tail["has_more"], tail["next_offset"]) == (327, False, None)


def test_notice_history_rechecks_audience_before_returning_full_body(monkeypatch):
    import notice_store

    store = notice_store.NoticeStore()
    row = dict(id="historical", title="Visible metadata", published_at="2000-01-01T00:00:00Z", status="archived")
    now_restricted = dict(row, target_platform_json=["android"], body="Restricted full body")
    monkeypatch.setattr(notice_store, "APP_NOTICES_ENABLED", True)
    monkeypatch.setattr(notice_store, "_follow_page", AsyncMock(return_value=(0, [])))
    monkeypatch.setattr(store, "_client_tier", AsyncMock(return_value="free"))
    monkeypatch.setattr(store, "_fetch_notice_history_catalog_rows", AsyncMock(return_value=[row]))
    monkeypatch.setattr(store, "_fetch_state_rows_for_user", AsyncMock(return_value={}))
    monkeypatch.setattr(store, "_fetch_notice_rows_by_ids", AsyncMock(return_value=[now_restricted]))

    page = asyncio.run(store.list_notice_history("owner", {"platform": "ios"}))
    assert page["items"] == []
