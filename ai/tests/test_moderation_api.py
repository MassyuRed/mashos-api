from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import api_moderation as api
import moderation_store

REPORTER = "00000000-0000-4000-8000-000000000001"
TARGET = "00000000-0000-4000-8000-000000000002"
ARTIFACT = "00000000-0000-4000-8000-000000000003"
AUTH = {"Authorization": "Bearer synthetic-session"}


@pytest.fixture
def moderation(monkeypatch):
    async def require_user(authorization):
        if authorization != AUTH["Authorization"]:
            raise HTTPException(401)
        return REPORTER

    monkeypatch.setattr(api, "_require_user_id", require_user)
    rpc = AsyncMock(return_value=httpx.Response(200, json=True))
    monkeypatch.setattr(moderation_store, "sb_post_rpc", rpc)
    friend = AsyncMock()
    emotion = AsyncMock()
    monkeypatch.setattr(api, "_invalidate_friend_api_caches", friend)
    monkeypatch.setattr(api, "_invalidate_emotion_log_receiver_caches", emotion)
    app = FastAPI()
    api.register_moderation_routes(app)
    return TestClient(app), rpc, friend, emotion


@pytest.mark.parametrize(("target_type", "report_id", "canonical_id"), [
    ("user", TARGET, TARGET),
    ("piece_post", f"piece:{ARTIFACT}", f"piece:{ARTIFACT}"),
    ("emlis_reply", ARTIFACT, ARTIFACT),
    ("piece_preview", ARTIFACT, ARTIFACT),
    ("piece_saved", ARTIFACT, ARTIFACT),
    ("deep_insight_question", ARTIFACT, ARTIFACT),
    ("watashi_map", "artifact:" + ARTIFACT.replace("-", ""), ARTIFACT),
])
def test_report_binds_the_authenticated_reporter_and_server_target(moderation, target_type, report_id, canonical_id):
    client, rpc, _, _ = moderation
    response = client.post("/moderation/reports", headers=AUTH, json={
        "target_type": target_type, "target_id": report_id, "reason": "privacy", "details": "synthetic detail",
    })
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert response.headers["Cache-Control"] == "private, no-store"
    rpc.assert_awaited_once_with("moderation_submit_content_report_v1", {
        "p_reporter_id": REPORTER,
        "p_target_type": target_type,
        "p_target_id": canonical_id,
        "p_target_uuid": TARGET if target_type == "user" else ARTIFACT,
        "p_reason": "privacy",
        "p_details": "synthetic detail",
        "p_legacy_readable_text": None,
    }, timeout=8.0)


def test_reports_require_auth_and_reject_client_supplied_source_text(moderation):
    client, rpc, _, _ = moderation
    body = {"target_type": "emlis_reply", "target_id": ARTIFACT, "reason": "privacy"}
    assert client.post("/moderation/reports", json=body).status_code == 401
    assert client.post("/moderation/reports", headers=AUTH, json={
        **body, "reporter_id": TARGET, "reported_text": "forged",
    }).status_code == 422
    rpc.assert_not_awaited()


def test_inaccessible_target_and_database_failure_are_distinct(moderation):
    client, rpc, _, _ = moderation
    body = {"target_type": "piece_saved", "target_id": ARTIFACT, "reason": "privacy"}
    rpc.return_value = httpx.Response(400, json={"code": "P0002", "details": "internal"})
    missing = client.post("/moderation/reports", headers=AUTH, json=body)
    assert missing.status_code == 404
    assert "internal" not in missing.text
    rpc.return_value = httpx.Response(503, json={"code": "PGRST000"})
    failed = client.post("/moderation/reports", headers=AUTH, json=body)
    assert failed.status_code == 503


def test_block_and_unblock_invalidate_relationship_and_notification_caches(moderation):
    client, rpc, friend, emotion = moderation
    for method, blocked in (("PUT", True), ("DELETE", False)):
        path = f"/moderation/blocks/{TARGET}"
        response = client.request(method, path, headers=AUTH)
        assert response.status_code == 200
        assert response.json() == {"ok": True}
        rpc.assert_awaited_with("moderation_set_user_block_v1", {
            "p_user_id": REPORTER, "p_target_user_id": TARGET, "p_blocked": blocked,
        }, timeout=8.0)
        friend.assert_awaited_with(REPORTER, TARGET)
        emotion.assert_awaited_with([REPORTER, TARGET])


def test_block_list_is_for_the_signed_in_account_and_is_not_cacheable(moderation):
    client, rpc, _, _ = moderation
    rpc.return_value = httpx.Response(200, json=[{
        "user_id": TARGET, "display_name": None, "created_at": "2026-12-02T08:24:00Z",
    }])
    response = client.get("/moderation/blocks", headers=AUTH)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.json()["items"][0]["user_id"] == TARGET
    rpc.assert_awaited_once_with("moderation_read_user_blocks_v1", {"p_user_id": REPORTER}, timeout=8.0)


@pytest.mark.asyncio
async def test_blocked_relationship_is_projected_as_not_found(monkeypatch):
    rpc = AsyncMock(return_value=httpx.Response(200, json=[TARGET]))
    monkeypatch.setattr(moderation_store, "sb_post_rpc", rpc)
    with pytest.raises(HTTPException) as failure:
        await moderation_store.require_contact_available(REPORTER, TARGET)
    assert failure.value.status_code == 404
    assert "block" not in failure.value.detail.lower()
