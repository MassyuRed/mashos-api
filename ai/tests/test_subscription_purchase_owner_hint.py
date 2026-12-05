from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
for candidate in (ROOT, ROOT / "services", ROOT / "services" / "ai_inference"):
    path_str = str(candidate)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)

import subscription_projection as sp


def _purchase(store: str, owner_hint: str | None) -> sp.VerifiedPurchase:
    return sp.VerifiedPurchase(
        store=store,
        product_id="synthetic.plus",
        plan_code="plus",
        status="active",
        verification_status="verified",
        store_ref="synthetic-store-ref",
        purchase_token="synthetic-token" if store == "android" else None,
        transaction_id="synthetic-transaction",
        original_transaction_id="synthetic-original" if store == "ios" else None,
        expires_at="2027-01-01T00:00:00+00:00",
        app_user_id_hint=owner_hint,
        verification_started_at="2026-11-30T05:00:00+00:00",
    )


@pytest.fixture
def storage_calls(monkeypatch):
    calls = []

    async def post_rpc(name, payload, **kwargs):
        calls.append((name, payload))
        return httpx.Response(200, json={"status": "ok", "subscription_tier": "plus"},
                              request=httpx.Request("POST", "https://example.invalid"))

    async def state(user_id):
        return sp.CanonicalSubscriptionState(user_id, "plus", [])

    async def touch(*args, **kwargs):
        pass

    monkeypatch.setattr(sp, "sb_post_rpc", post_rpc)
    monkeypatch.setattr(sp, "build_subscription_state", state)
    monkeypatch.setattr("active_users_store.touch_active_user", touch)
    return calls


@pytest.mark.parametrize("store", ["ios", "android"])
def test_store_verified_owner_mismatch_stops_before_storage(store, storage_calls):
    with pytest.raises(sp.PurchaseOwnershipConflictError):
        asyncio.run(sp.persist_verified_purchase(
            user_id="synthetic-B",
            verified_purchase=_purchase(store, "synthetic-A"),
        ))

    assert storage_calls == []


@pytest.mark.parametrize("store", ["ios", "android"])
@pytest.mark.parametrize("owner_hint", ["synthetic-A", None])
def test_matching_owner_and_legacy_missing_hint_preserve_persistence(store, owner_hint, storage_calls):
    result = asyncio.run(sp.persist_verified_purchase(
        user_id="synthetic-A",
        verified_purchase=_purchase(store, owner_hint),
    ))

    assert len(storage_calls) == 1
    rpc, payload = storage_calls[0]
    assert rpc == "subscription_reconcile_tier"
    assert payload["p_user_id"] == "synthetic-A"
    assert payload["p_purchase"]["store"] == store
    assert payload["p_purchase"]["status"] == "active"
    assert payload["p_verification_started_at"] == "2026-11-30T05:00:00+00:00"
    assert result.user_id == "synthetic-A"


@pytest.mark.parametrize("store", ["ios", "android"])
def test_legacy_missing_hint_keeps_existing_claim_owner_boundary(store, storage_calls, monkeypatch):
    async def conflict(name, payload, **kwargs):
        storage_calls.append((name, payload))
        return httpx.Response(200, json={"status": "conflict"},
                              request=httpx.Request("POST", "https://example.invalid"))

    monkeypatch.setattr(sp, "sb_post_rpc", conflict)
    with pytest.raises(sp.PurchaseOwnershipConflictError):
        asyncio.run(sp.persist_verified_purchase(
            user_id="synthetic-A",
            verified_purchase=_purchase(store, None),
        ))

    assert len(storage_calls) == 1
    assert storage_calls[0][0] == "subscription_reconcile_tier"


@pytest.mark.parametrize("store", ["ios", "android"])
def test_matching_uuid_owner_ignores_uuid_text_case(store, storage_calls):
    user_id = "abcdef01-2345-4678-9abc-def012345678"
    result = asyncio.run(sp.persist_verified_purchase(
        user_id=user_id,
        verified_purchase=_purchase(store, user_id.upper()),
    ))
    assert result.user_id == user_id
    assert storage_calls[0][1]["p_user_id"] == user_id


@pytest.mark.parametrize("store", ["ios", "android"])
def test_verified_test_purchases_only_allow_the_configured_plus_account(store, storage_calls, monkeypatch):
    test_user_id = "abcdef01-2345-4678-9abc-def012345678"
    other_user_id = "abcdef02-2345-4678-9abc-def012345678"
    monkeypatch.setenv("COCOLON_IAP_TEST_CHECKOUT_USER_ID", test_user_id.upper())
    test_purchase = _purchase(store, other_user_id)
    test_purchase.is_test_purchase = True

    with pytest.raises(sp.TestPurchaseNotAllowedError):
        asyncio.run(sp.persist_verified_purchase(user_id=other_user_id, verified_purchase=test_purchase))
    with pytest.raises(sp.PurchaseOwnershipConflictError):
        asyncio.run(sp.persist_verified_purchase(user_id=test_user_id, verified_purchase=test_purchase))

    test_purchase.app_user_id_hint = test_user_id
    test_purchase.plan_code = "premium"
    with pytest.raises(sp.TestPurchaseNotAllowedError):
        asyncio.run(sp.persist_verified_purchase(user_id=test_user_id, verified_purchase=test_purchase))
    assert storage_calls == []

    test_purchase.plan_code = "plus"
    snapshot = asyncio.run(sp.persist_verified_purchase(user_id=test_user_id, verified_purchase=test_purchase))
    assert snapshot.user_id == test_user_id
    assert len(storage_calls) == 1


def test_test_store_restore_requires_previous_ownership_when_provider_hint_missing(storage_calls, monkeypatch):
    test_user_id = "abcdef01-2345-4678-9abc-def012345678"
    monkeypatch.setenv("COCOLON_IAP_TEST_CHECKOUT_USER_ID", test_user_id)
    test_purchase = _purchase("ios", None)
    test_purchase.is_test_purchase = True
    linked_owner = None

    async def resolve_owner(**kwargs):
        assert kwargs["original_transaction_id"] == test_purchase.original_transaction_id
        return linked_owner

    monkeypatch.setattr(sp, "resolve_user_id_for_purchase", resolve_owner)
    with pytest.raises(sp.TestPurchaseNotAllowedError):
        asyncio.run(sp.persist_verified_purchase(user_id=test_user_id, verified_purchase=test_purchase))
    assert storage_calls == []

    linked_owner = test_user_id
    snapshot = asyncio.run(sp.persist_verified_purchase(user_id=test_user_id, verified_purchase=test_purchase))
    assert snapshot.user_id == test_user_id
    assert len(storage_calls) == 1


@pytest.mark.parametrize("owner_hint,user_id", [
    ("abcdef01-2345-4678-9abc-def012345678", "abcdef02-2345-4678-9abc-def012345678"),
    ("synthetic-A", "synthetic-a"),
])
def test_different_uuid_and_opaque_case_difference_remain_distinct(owner_hint, user_id, storage_calls):
    with pytest.raises(sp.PurchaseOwnershipConflictError):
        asyncio.run(sp.persist_verified_purchase(
            user_id=user_id,
            verified_purchase=_purchase("ios", owner_hint),
        ))
    assert storage_calls == []


def test_android_predecessor_resolves_to_existing_successor_claim(monkeypatch):
    queries = []

    async def find_claim(**kwargs):
        queries.append(kwargs)
        if kwargs.get("original_transaction_id") == "old-token":
            return {"user_id": "synthetic-owner"}
        return None

    monkeypatch.setattr(sp, "find_purchase_claim", find_claim)
    owner = asyncio.run(sp.resolve_user_id_for_purchase(store="android", purchase_token="old-token"))
    assert owner == "synthetic-owner"
    assert queries[1] == {"store": "android", "original_transaction_id": "old-token"}
