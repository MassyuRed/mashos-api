import asyncio
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

import account_delete_service as deletion
import api_account_lifecycle as lifecycle
import api_account_visibility as visibility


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

    async def read(path, *, params, **_):
        if path == answer_path:
            if not inventory_valid:
                return broken_inventory
            if params.get("id", "").startswith("gt."):
                return httpx.Response(200, json=[])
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


@pytest.mark.parametrize("failure", ["none", "inventory_page", "dependent_delete"])
def test_complete_account_delete_inventories_every_page_before_removing_owners(monkeypatch, failure):
    user_id = str(UUID(int=1))
    other_id = str(UUID(int=2))
    report_path = "/rest/v1/myweb_reports"
    report_reads_path = "/rest/v1/report_reads"
    reflection_path = "/rest/v1/mymodel_reflections"
    reflection_metrics_path = "/rest/v1/mymodel_qna_metrics"
    answer_path = "/rest/v1/today_question_answers"
    revisions_path = "/rest/v1/today_question_answer_revisions"
    report_ids = [str(UUID(int=n)) for n in range(10, 111)]
    answer_ids = [str(UUID(int=n)) for n in range(200, 203)]
    reflection_ids = [f"reflection-id-{n}" for n in range(3)]
    inventories = {
        report_path: ("user_id", "id", set(report_ids) | {"other-report"}),
        answer_path: ("user_id", "id", set(answer_ids) | {"other-answer"}),
        reflection_path: ("owner_user_id", "public_id", set(reflection_ids) | {"other-reflection"}),
    }
    dependents = {
        report_reads_path: ("report_id", set(report_ids) | {"other-report"}),
        revisions_path: ("answer_id", set(answer_ids) | {"other-answer"}),
        reflection_metrics_path: ("q_instance_id", {f"reflection:{rid}" for rid in reflection_ids} | {"other-metric"}),
    }
    fail_once = failure != "none"

    async def identify(token):
        assert token == "synthetic-owner"
        return user_id

    async def read(path, *, params, **_):
        nonlocal fail_once
        if path not in inventories:
            return httpx.Response(200, json=[])
        owner_field, select_key, values = inventories[path]
        assert params[owner_field] == f"eq.{user_id}"
        assert params["select"] == select_key
        condition = params.get(select_key, "")
        remaining = sorted(value for value in values if not value.startswith("other-"))
        if condition.startswith("gt."):
            if failure == "inventory_page" and path == report_path and fail_once:
                fail_once = False
                return httpx.Response(503)
            remaining = [value for value in remaining if value > condition[3:]]
        return httpx.Response(200, json=[{select_key: value} for value in remaining[:2]])

    async def remove(path, *, params, **_):
        nonlocal fail_once
        assert not any(name in path for name in ("subscription", "purchase", "billing"))
        if path in inventories:
            owner_field, _, values = inventories[path]
            assert params == {owner_field: f"eq.{user_id}"}
            values.intersection_update(value for value in values if value.startswith("other-"))
        if path in dependents:
            field, values = dependents[path]
            condition = params.get(field, "")
            if condition.startswith("in.("):
                selected = set(condition[4:-1].replace('"', "").split(","))
                if failure == "dependent_delete" and path == report_reads_path and report_ids[-1] in selected and fail_once:
                    fail_once = False
                    return httpx.Response(503)
                values.difference_update(selected)
        return httpx.Response(204)

    async def finish_auth(uid, **_):
        assert uid == user_id
        return httpx.Response(204)

    def read_other_data():
        return (set().union(*(values for _, _, values in inventories.values())),
                set().union(*(values for _, values in dependents.values())))

    remove_rows = AsyncMock(side_effect=remove)
    delete_auth = AsyncMock(side_effect=finish_auth)
    monkeypatch.setattr(visibility, "_resolve_user_id_from_token", identify)
    monkeypatch.setattr(deletion, "sb_get", read)
    monkeypatch.setattr(deletion, "sb_delete", remove_rows)
    monkeypatch.setattr(deletion, "sb_delete_auth_user", delete_auth)
    monkeypatch.setattr(deletion, "_invalidate_deleted_user_cache", AsyncMock())
    monkeypatch.setattr(deletion, "_refresh_related_users", AsyncMock())
    monkeypatch.setattr(deletion, "_refresh_global_surfaces", AsyncMock())
    app = FastAPI()
    lifecycle.register_account_lifecycle_routes(app)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test.invalid") as client:
            assert (await client.post("/account/delete")).status_code == 401
            remove_rows.assert_not_awaited()
            headers = {"Authorization": "Bearer synthetic-owner"}
            if failure != "none":
                initial = read_other_data()
                failed = await client.post("/account/delete", headers=headers)
                assert failed.status_code == 502
                delete_auth.assert_not_awaited()
                if failure == "inventory_page":
                    remove_rows.assert_not_awaited()
                    assert read_other_data() == initial
                else:
                    assert set(report_ids) <= inventories[report_path][2]
                    assert dependents[report_reads_path][1] == {report_ids[-1], "other-report"}
            result = await client.post("/account/delete", headers=headers)
            assert result.status_code == 200
            assert result.json()["sign_out_required"]
            assert read_other_data() == ({"other-report", "other-answer", "other-reflection"},
                                         {"other-report", "other-answer", "other-metric"})
            delete_auth.assert_awaited_once_with(user_id, timeout=8.0)

    asyncio.run(run())
