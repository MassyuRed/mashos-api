from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest

OWNER = str(UUID(int=1))
REPORT = str(UUID(int=101))
AUTH = {"Authorization": "Bearer test-token", "X-Watashi-Map-Retained-Read": "v1"}


def _session(monkeypatch, user_id):
    import health_consent_middleware as middleware

    async def resolve(token):
        assert token == "test-token"
        return user_id

    async def consent(owner):
        assert owner == user_id
        return {"version": "fixture", "revision": 1, "granted": True}

    monkeypatch.setattr(middleware, "resolve_user_id_verified_fresh", resolve)
    monkeypatch.setattr(middleware, "require_consent", consent)


def _mock_effective_tier(monkeypatch, user_id, tier):
    import subscription_store

    async def post_rpc(name, payload, **_kwargs):
        assert name == "subscription_effective_tier"
        assert payload == {"p_user_id": user_id}
        return httpx.Response(
            200, json=tier["subscription_tier"], request=httpx.Request("POST", "https://example.invalid"),
        )

    monkeypatch.setattr(subscription_store, "sb_post_rpc", post_rpc)


@pytest.mark.parametrize("observed_mode", ["development", "off"])
def test_free_watashi_map_cannot_expose_saved_content_or_start_work(client, monkeypatch, observed_mode):
    import analysis_cumulative_service as cumulative
    import api_account_visibility
    import api_self_structure
    import report_artifact_read_service

    _session(monkeypatch, OWNER)
    monkeypatch.setenv("COCOLON_ANALYSIS_OBSERVED_MODE", observed_mode)
    monkeypatch.setattr(api_self_structure, "_resolve_user_id_from_token", AsyncMock(return_value=OWNER))
    monkeypatch.setattr(api_account_visibility, "_resolve_user_id_from_token", AsyncMock(return_value=OWNER))
    _mock_effective_tier(monkeypatch, OWNER, {"subscription_tier": "free"})
    read = AsyncMock(return_value={
        "items": [{"id": REPORT}], "matched": True, "subscription_tier": "free", "history_limit": 2,
    })
    monkeypatch.setattr(cumulative, "read_maps", read)
    unrelated = AsyncMock(side_effect=AssertionError("Free must never read legacy content or start work"))
    monkeypatch.setattr(api_self_structure, "_sb_get", unrelated)
    monkeypatch.setattr(report_artifact_read_service, "sb_get", unrelated)
    monkeypatch.setattr(cumulative, "_rpc", unrelated)
    monkeypatch.setattr(cumulative, "map_refresh_status", unrelated)
    monkeypatch.setattr(cumulative, "request_map_refresh", unrelated)

    latest_requests = [
        "/self-structure/latest?ensure=false",
        "/self-structure/latest?background=true&force=true",
        "/self-structure/latest?force=true",
        "/myprofile/latest?ensure=false",
        f"/self-structure/reports/{REPORT}?month=2026-11",
        f"/myprofile/reports/{REPORT}",
        f"/self-structure/reports/{REPORT}/evidence?node=n1",
        "/self-structure/map-corrections?idempotency_key=synthetic",
    ]
    denied = [client.get(path, headers=AUTH) for path in latest_requests]
    denied.append(client.post("/self-structure/monthly/ensure", headers=AUTH, json={"force": True}))
    denied.append(client.post("/myprofile/monthly/ensure", headers=AUTH, json={"force": True}))
    denied.append(client.post("/self-structure/map-corrections", headers=AUTH, json={
        "artifact_ref": REPORT, "kind": "node", "ref": "n1", "field": "label",
        "target_text": "表示内容", "explanation": "見え方の訂正", "idempotency_key": "synthetic",
    }))
    denied.append(client.post("/self-structure/map-corrections", headers=AUTH, json={
        "artifact_ref": REPORT, "kind": "structure", "ref": "s1", "field": "description",
        "target_text": "今の本文", "explanation": "理由はほかにもあります。", "idempotency_key": "note",
    }))
    for response in denied:
        assert response.status_code == 403, response.text
        assert response.json() == {"detail": "watashi_map_paid_plan_required"}
        assert response.headers["cache-control"] == "private, no-store"
        assert REPORT not in response.text

    status = client.get("/self-structure/latest/status", headers=AUTH)
    assert status.status_code == 200, status.text
    assert status.json()["map_subscription_tier"] == "free"
    assert status.json()["has_visible_content"] is False
    assert status.json()["version_key"] is None
    assert status.json()["generated_at"] is None
    assert status.json()["refresh_status"] is None
    assert status.headers["cache-control"] == "private, no-store"

    history = client.get("/self-structure/reports/history?limit=2&offset=1", headers=AUTH)
    assert history.status_code == 200, history.text
    assert history.json() == {
        "status": "ok", "items": [], "limit": 2, "offset": 1, "has_more": False,
        "next_offset": None, "subscription_tier": "free",
    }
    unrelated.assert_not_awaited()


@pytest.mark.parametrize("tier", ["plus", "premium"])
def test_paid_users_keep_watashi_map_status_and_monthly_history(client, monkeypatch, tier):
    import analysis_cumulative_service as cumulative
    import api_account_visibility
    import api_self_structure

    _session(monkeypatch, OWNER)
    monkeypatch.setenv("COCOLON_ANALYSIS_OBSERVED_MODE", "development")
    monkeypatch.setattr(api_self_structure, "_resolve_user_id_from_token", AsyncMock(return_value=OWNER))
    monkeypatch.setattr(api_account_visibility, "_resolve_user_id_from_token", AsyncMock(return_value=OWNER))
    row = {
        "id": REPORT, "report_type": "monthly", "snapshot_month": "2026-11-01",
        "generated_at": "2026-11-01T00:00:00Z", "content_json": {"watashiMap": {"projection_of": "synthetic"}},
    }
    monkeypatch.setattr(cumulative, "read_maps", AsyncMock(return_value={"items": [row], "subscription_tier": tier}))
    monkeypatch.setattr(cumulative, "map_refresh_status", AsyncMock(return_value=None))

    status = client.get("/self-structure/latest/status", headers=AUTH)
    assert status.status_code == 200, status.text
    assert status.json()["map_subscription_tier"] == tier
    assert status.json()["has_visible_content"] is True
    history = client.get("/self-structure/reports/history", headers=AUTH)
    assert history.status_code == 200, history.text
    assert history.json()["subscription_tier"] == tier
    assert [item["id"] for item in history.json()["items"]] == [REPORT]


def test_map_unread_uses_current_plan_after_downgrade(client, monkeypatch):
    import api_report_reads

    user_id = str(UUID(int=21))
    tier = {"subscription_tier": "plus"}

    _session(monkeypatch, user_id)
    _mock_effective_tier(monkeypatch, user_id, tier)
    monkeypatch.setattr(api_report_reads, "_require_user_id", AsyncMock(return_value=user_id))
    history = AsyncMock(return_value=[REPORT])
    monkeypatch.setattr(api_report_reads, "_fetch_latest_self_structure_ids", history)
    monkeypatch.setattr(api_report_reads, "_fetch_read_id_set", AsyncMock(return_value=set()))
    path = "/report-reads/analysis-unread-status"

    paid = client.get(path, headers=AUTH)
    assert paid.status_code == 200, paid.text
    assert paid.json()["ids_by_type"]["selfStructure"] == [REPORT]
    tier["subscription_tier"] = "free"
    free = client.get(path, headers=AUTH)
    assert free.status_code == 200, free.text
    assert free.json()["viewer_tier"] == "free"
    assert free.json()["ids_by_type"]["selfStructure"] == []
    assert all(free.json()["ids_by_type"][k] == [] for k in ("daily", "weekly", "monthly"))
    assert free.json()["unread_by_type"]["selfStructure"] is False
    history.assert_awaited_once()
