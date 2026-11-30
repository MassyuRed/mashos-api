import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

import account_delete_service as deletion
import api_account_lifecycle as lifecycle


@pytest.mark.parametrize("broken_inventory", [
    httpx.Response(200, content=b"not json"),
    httpx.Response(200, content=b"null"),
    httpx.Response(200, json=[{"id": "answer-id"}, "invalid entry"]),
    httpx.Response(200, json={"message": "unexpected response"}),
])
def test_delete_account_can_retry_after_invalid_inventory(monkeypatch, broken_inventory):
    user_id = "d4c7ba61-bae2-4de3-8e12-f074b205ec9e"
    answer_path = "/rest/v1/today_question_answers"
    inventory_valid = False

    async def read(path, **_):
        if path == answer_path:
            if not inventory_valid:
                return broken_inventory
            return httpx.Response(200, json=[{"id": "answer-id"}])
        return httpx.Response(200, json=[])

    async def identify(authorization):
        assert authorization == "Bearer synthetic-owner"
        return user_id

    delete = AsyncMock(return_value=httpx.Response(204))
    delete_auth = AsyncMock(return_value=httpx.Response(204))
    monkeypatch.setattr(lifecycle, "_require_user_id", identify)
    monkeypatch.setattr(deletion, "sb_get", read)
    monkeypatch.setattr(deletion, "sb_delete", delete)
    monkeypatch.setattr(deletion, "sb_delete_auth_user", delete_auth)
    monkeypatch.setattr(deletion, "_invalidate_deleted_user_cache", AsyncMock())
    monkeypatch.setattr(deletion, "_refresh_related_users", AsyncMock())
    monkeypatch.setattr(deletion, "_refresh_global_surfaces", AsyncMock())
    app = FastAPI()
    lifecycle.register_account_lifecycle_routes(app)

    async def run():
        nonlocal inventory_valid
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://test.invalid",
            headers={"Authorization": "Bearer synthetic-owner"},
        ) as client:
            failed = await client.post("/account/delete")
            assert failed.status_code == 502
            delete.assert_not_awaited()
            delete_auth.assert_not_awaited()

            inventory_valid = True
            complete = await client.post("/account/delete")
            assert complete.status_code == 200
            assert complete.json()["sign_out_required"]
            assert "today_question_answers" in complete.json()["deleted_tables"]
            assert any(call.args == (answer_path,) for call in delete.await_args_list)
            delete_auth.assert_awaited_once_with(user_id, timeout=8.0)

    asyncio.run(run())
