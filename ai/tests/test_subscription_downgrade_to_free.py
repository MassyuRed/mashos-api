from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
for candidate in (ROOT, ROOT / "services", ROOT / "services" / "ai_inference"):
    path_str = str(candidate)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)

import api_subscription as api
import subscription_projection as projection
import subscription_store as store
from subscription import SubscriptionTier


@pytest.fixture
def downgrade_client(monkeypatch):
    app = FastAPI()
    api.register_subscription_routes(app)

    async def resolve_owner(token):
        assert token == "synthetic-owner-token"
        return "synthetic-owner"

    monkeypatch.setattr(api, "_resolve_user_id_from_token", resolve_owner)
    return TestClient(app)


@pytest.mark.parametrize("result", ["changed", "already_free"])
def test_downgrade_is_owner_bound_and_returns_free(downgrade_client, monkeypatch, result):
    activity = []

    async def downgrade(user_id):
        assert user_id == "synthetic-owner"
        return result

    async def read_state(user_id):
        assert user_id == "synthetic-owner"
        return projection.CanonicalSubscriptionState(user_id, "free", ["light"])

    async def touch(user_id, **kwargs):
        activity.append((user_id, kwargs["subscription_tier"], kwargs["force"]))

    monkeypatch.setattr(api, "downgrade_legacy_subscription_to_free", downgrade)
    monkeypatch.setattr(api, "build_subscription_state", read_state)
    monkeypatch.setattr(api, "touch_active_user", touch)
    route = "/subscription/downgrade-to-free"
    assert downgrade_client.post(route).status_code == 401
    response = downgrade_client.post(
        route,
        headers={"Authorization": "Bearer synthetic-owner-token"},
        json={"user_id": "another-user", "subscription_tier": "premium"},
    )
    assert response.status_code == 200
    assert response.json()["subscription_tier"] == "free"
    assert response.json()["allowed_self_structure_modes"] == ["light"]
    assert activity == [("synthetic-owner", "free", True)]


@pytest.mark.parametrize(
    ("result", "projected_tier", "status", "code"),
    [
        ("store_managed", "plus", 409, "subscription_store_managed"),
        ("changed", "plus", 409, "subscription_store_managed"),
        ("profile_missing", "free", 404, "profile_missing"),
        (None, "free", 503, "subscription_change_unavailable"),
    ],
)
def test_downgrade_preserves_store_entitlements_and_reports_failure(
    downgrade_client, monkeypatch, result, projected_tier, status, code,
):
    async def downgrade(_user_id):
        if result is None:
            raise httpx.ReadTimeout("isolated failure")
        return result

    async def read_state(user_id):
        return projection.CanonicalSubscriptionState(user_id, projected_tier, ["light"])

    monkeypatch.setattr(api, "downgrade_legacy_subscription_to_free", downgrade)
    monkeypatch.setattr(api, "build_subscription_state", read_state)
    response = downgrade_client.post(
        "/subscription/downgrade-to-free", headers={"Authorization": "Bearer synthetic-owner-token"},
    )
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code


def test_successful_downgrade_is_visible_on_the_next_access_lookup(monkeypatch):
    user_id = "synthetic-subscription-owner"
    stored_tier = "plus"

    async def post_rpc(name, payload, **_kwargs):
        nonlocal stored_tier
        assert payload == {"p_user_id": user_id}
        if name == "subscription_downgrade_legacy_to_free":
            stored_tier = "free"
            result = "changed"
        else:
            assert name == "subscription_effective_tier"
            result = stored_tier
        return httpx.Response(200, json=result, request=httpx.Request("POST", "https://example.invalid"))

    monkeypatch.setattr(store, "sb_post_rpc", post_rpc)
    assert asyncio.run(store.get_subscription_tier_for_user(user_id)) == SubscriptionTier.PLUS
    assert asyncio.run(store.downgrade_legacy_subscription_to_free(user_id)) == "changed"
    assert asyncio.run(store.get_subscription_tier_for_user(user_id)) == SubscriptionTier.FREE


def test_subscription_status_does_not_report_free_when_storage_read_fails(downgrade_client, monkeypatch):
    async def read_entitlements(_user_id):
        raise httpx.ReadTimeout("isolated failure")

    monkeypatch.setattr(projection, "fetch_user_entitlement_rows", read_entitlements)
    response = downgrade_client.get(
        "/subscription/me", headers={"Authorization": "Bearer synthetic-owner-token"},
    )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "subscription_status_unavailable"


@pytest.mark.parametrize("status, direct", [("legacy_profile_tier", False), ("active", True)])
def test_app_managed_read_projection_cannot_restore_previous_tier(monkeypatch, status, direct):
    async def read_state(user_id):
        return projection.CanonicalSubscriptionState(
            user_id, "plus", ["light", "standard"], entitlement_status=status, can_downgrade_to_free=direct,
        )

    async def reconcile(name, payload, **kwargs):
        assert name == "subscription_reconcile_tier"
        assert payload["p_purchase"] is None
        return httpx.Response(200, json={"status": "ok", "subscription_tier": "plus"},
                              request=httpx.Request("POST", "https://example.invalid"))

    async def touch(*args, **kwargs):
        pass

    monkeypatch.setattr(projection, "build_subscription_state", read_state)
    monkeypatch.setattr(projection, "sb_post_rpc", reconcile)
    monkeypatch.setattr("active_users_store.touch_active_user", touch)
    state = asyncio.run(projection.project_profile_tier("synthetic-owner"))
    assert state.subscription_tier == "plus"


@pytest.mark.parametrize("store", [None, "ios", "android"])
def test_state_shows_direct_free_capability_only_without_active_store(monkeypatch, store):
    async def read_profile(_user_id):
        return SubscriptionTier.PLUS

    async def read_entitlements(_user_id):
        rows = [{
            "store": "unknown", "source": "manual_internal_test", "status": "active",
            "plan_code": "plus", "expires_at": "2099-01-01T00:00:00Z",
        }]
        if store:
            rows.append({
                "store": store, "source": "store_verification", "status": "cancelled",
                "plan_code": "plus", "expires_at": "2099-01-01T00:00:00Z",
            })
        return rows

    monkeypatch.setattr(projection, "get_profile_subscription_tier", read_profile)
    monkeypatch.setattr(projection, "fetch_user_entitlement_rows", read_entitlements)
    state = asyncio.run(projection.build_subscription_state("synthetic-owner"))
    assert state.subscription_tier == "plus"
    assert state.can_downgrade_to_free is (store is None)
