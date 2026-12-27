"""The account screen can use a profile target without disclosing its share code."""
from unittest.mock import AsyncMock

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import api_account_visibility as accounts


def test_other_profile_has_no_codes_but_id_search_and_own_profile_still_work(monkeypatch):
    me = "10000000-0000-4000-8000-000000000001"
    follower = "20000000-0000-4000-8000-000000000002"
    contact = AsyncMock()
    seen = []

    async def fetch(path, *, params):
        assert path == "/rest/v1/profiles"
        seen.append(params)
        target = me if params.get("id") == "eq." + me else follower
        # Even if a legacy response includes extra columns, they must not leak.
        return httpx.Response(200, json=[{"id": target, "display_name": "テスト",
            "friend_code": "EMLIS00001", "myprofile_code": "internal-code"}])

    monkeypatch.setattr(accounts, "_require_user_id", AsyncMock(return_value=me))
    monkeypatch.setattr(accounts, "require_contact_available", contact)
    monkeypatch.setattr(accounts, "_sb_get", fetch)
    monkeypatch.setattr(accounts, "_get_or_create_settings", AsyncMock(side_effect=AssertionError("unneeded")))
    app = FastAPI()
    accounts.register_account_visibility_routes(app)
    client = TestClient(app)

    found = client.get("/account/id-search", params={"code": "emlis00001"})
    assert found.json() == {"user_id": follower, "display_name": "テスト"}
    assert seen[-1]["friend_code"] == "eq.EMLIS00001"
    profile = client.get("/account/profile", params={"target_user_id": follower})
    assert seen[-1]["select"] == "id,display_name"
    assert profile.status_code == 200 and profile.json()["target_user_id"] == follower
    for field in ("share_code", "friend_code", "myprofile_code", "connect_code"):
        assert profile.json()[field] is None
    assert not profile.json()["share_code_visibility"]["can_view"]
    assert not profile.json()["friend_code_visibility"]["can_view"]
    mine = client.get("/account/profile", params={"target_user_id": me}).json()
    assert mine["share_code"] == mine["friend_code"] == "EMLIS00001"
    assert mine["share_code_visibility"]["can_view"]
    contact.side_effect = HTTPException(status_code=404, detail="User not found")
    previous = len(seen)
    assert client.get("/account/profile", params={"target_user_id": follower}).status_code == 404
    assert len(seen) == previous
