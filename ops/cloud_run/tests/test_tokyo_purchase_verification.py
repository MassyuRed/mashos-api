"""Purchase verification on the pinned Tokyo API, isolated as in test_cutover_payments.

Set EMLIS_PAYMENT_REPO to a local checkout with the release commit. Store replies,
Apple signature acceptance, user authentication and storage are simulated.
"""
import asyncio
import os
from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from ops.cloud_run.tests.test_cutover_payments import api, release  # noqa: F401


TESTER = "00000001-0000-4000-8000-000000000001"
REVIEWER = "00000002-0000-4000-8000-000000000002"
OTHER = "00000003-0000-4000-8000-000000000003"
PRODUCT = "synthetic.plus"
PROOF = "fixture-transaction"
FLAG = "COCOLON_IAP_ALLOW_UNVERIFIED"


CASES = [
    ("test", 200, None),
    ("restore", 200, None),
    ("other-owner", 409, "purchase_already_claimed"),
    ("outside", 403, "test_purchase_not_allowed"),
    ("rejected", 503, "verification_failed"),
    ("unconfigured", 503, "verification_unavailable"),
    ("unconfigured-test", 403, "test_purchase_not_allowed"),
]


@pytest.mark.parametrize("platform,owner", [("ios", REVIEWER), ("ios", TESTER), ("android", TESTER)])
def test_tokyo_purchase_verification(api, release, monkeypatch, platform, owner):
    import api_subscription as route
    import subscription_projection as projection
    import subscription_verifier_android as android
    import subscription_verifier_ios as ios
    import subscription_webhooks_apple as apple
    import subscription_bootstrap_store as catalog

    package, _ = release
    for module in (route, projection, android, ios, apple, catalog):
        assert Path(module.__file__).resolve().is_relative_to(package)
    # Pass the real transfer's destination setting to the deployed handler.
    # Both development overrides are deliberately enabled in the fake source.
    fixture = runpy.run_path(str(Path(__file__).resolve().parents[1] / "provision/test_from_render.py"))
    bridge, source = fixture["m"], fixture["Source"]()
    source.settings["api"].update({FLAG: "true", FLAG + "_USER_IDS": owner})
    payload = bridge["collect"](source, bridge["inputs"](fixture["args"]()))
    settings = bridge["CONFIG"]["normalize"](payload)["api"]
    assert not any(FLAG in path for path in source.calls)
    assert settings[FLAG] == "false" and FLAG + "_USER_IDS" not in settings
    assert FLAG + "_USER_IDS" not in os.environ
    monkeypatch.setenv(FLAG, settings[FLAG])
    monkeypatch.setenv("COCOLON_IAP_TEST_CHECKOUT_USER_ID", TESTER)
    monkeypatch.setenv("COCOLON_IAP_IOS_REVIEW_CHECKOUT_USER_ID", REVIEWER)
    monkeypatch.setattr(route, "touch_active_user", AsyncMock())
    monkeypatch.setattr(catalog, "_fetch_runtime_settings", AsyncMock(return_value={"sales_enabled": False}))
    monkeypatch.setattr(catalog, "_fetch_plan_catalog_rows", AsyncMock(return_value=[]))
    monkeypatch.setattr(catalog, "_fetch_alias_rows", AsyncMock(return_value=[]))
    monkeypatch.setattr(route, "find_purchase_claim", AsyncMock(return_value=None))
    monkeypatch.setattr(route, "find_entitlement_by_store_ref", AsyncMock(return_value=None))

    async def exercise():
        async with api.client as client:
            for case, status, code in CASES:
                with monkeypatch.context() as patch:
                    await check_case(client, patch, platform, owner, case, status, code)

    asyncio.run(exercise())


async def check_case(client, monkeypatch, platform, owner, case, status, code):
    import api_subscription as route
    import subscription_projection as projection
    import subscription_verifier_android as android
    import subscription_verifier_ios as ios
    import subscription_webhooks_apple as apple

    user = OTHER if case == "outside" else owner
    assert route._verification_mode_for_user(user) == (False, None)
    monkeypatch.setattr(route, "_resolve_user_id_from_token", AsyncMock(return_value=user))
    persist = AsyncMock(return_value=projection.CanonicalSubscriptionState(user, "plus", []))
    monkeypatch.setattr(projection, "_reconcile_profile", persist)

    configured = not case.startswith("unconfigured")
    marked = case not in ("restore", "unconfigured")
    buyer = OTHER if case == "other-owner" else owner
    if configured:
        monkeypatch.setenv("COCOLON_IAP_APPLE_ISSUER_ID", "fixture")
        monkeypatch.setenv("COCOLON_IAP_APPLE_KEY_ID", "fixture")
        monkeypatch.setenv("COCOLON_IAP_ANDROID_PACKAGE_NAME", "synthetic.mobile")
        monkeypatch.setattr(ios, "_apple_private_key", lambda: "fixture")
        monkeypatch.setattr(android, "_load_service_account_info", lambda: {})
    assert route._store_verification_ready(platform) is configured
    started = AsyncMock(return_value="2026-12-01T00:00:00+00:00")
    monkeypatch.setattr(ios, "start_store_verification", started)
    monkeypatch.setattr(android, "start_store_verification", started)
    monkeypatch.setattr(ios, "resolve_plan_code_by_product_id", AsyncMock(return_value="plus"))
    monkeypatch.setattr(android, "resolve_plan_code_for_purchase", AsyncMock(return_value="plus"))

    signature = Mock(side_effect=ValueError("rejected") if case == "rejected" else None)
    monkeypatch.setattr(apple, "verify_apple_sandbox_transaction_signature", signature)
    apple_reply = AsyncMock(return_value={
        "_apple_base_url": ios._APPLE_SANDBOX_BASE_URL,
        "data": [{"lastTransactions": [{"status": 1, "signedTransactionInfo": "fixture"}]}],
    })
    monkeypatch.setattr(ios, "_apple_get", apple_reply)
    monkeypatch.setattr(ios, "decode_apple_jws_payload", lambda value: {
        "transactionId": PROOF, "productId": PRODUCT, "appAccountToken": buyer,
        "environment": "Sandbox", "bundleId": "invalid.example",
    } if value else {})

    def google_reply(request):
        assert request.url.host == "androidpublisher.googleapis.com"
        assert request.url.path.endswith("/subscriptionsv2/tokens/" + PROOF)
        if case == "rejected":
            return httpx.Response(404)
        return httpx.Response(200, json={
            "subscriptionState": "SUBSCRIPTION_STATE_ACTIVE", "testPurchase": {},
            "lineItems": [{"productId": PRODUCT}],
            "externalAccountIdentifiers": {"obfuscatedExternalAccountId": buyer},
        })

    monkeypatch.setattr(android, "_get_google_access_token", AsyncMock(return_value="fixture"))
    monkeypatch.setattr(android, "httpx", SimpleNamespace(AsyncClient=lambda **kwargs:
                        httpx.AsyncClient(transport=httpx.MockTransport(google_reply), trust_env=False)))
    field = "transaction_id" if platform == "ios" else "purchase_token"
    proof = {"platform": platform, "product_id": PRODUCT, field: PROOF,
             "subscription_tier": "plus", "test_checkout": marked}

    result = await client.post("/subscription/update", json=proof, headers={"Authorization": "Bearer fixture"})
    assert result.status_code == status, (case, result.text)
    checked = configured and case != "outside"
    assert started.await_count == int(checked)
    if checked and platform == "ios":
        assert apple_reply.await_args.kwargs["sandbox_only"] is (marked or owner == REVIEWER)
        signature.assert_called_once_with(signed_tx="fixture", bundle_id="invalid.example")
    if code:
        assert result.json()["detail"]["code"] == code
        persist.assert_not_awaited()
    else:
        assert result.json()["verification"] == platform + "_store_verification"
        persist.assert_awaited_once()
        assert persist.await_args.args == (owner,)
        purchase = persist.await_args.kwargs["purchase"]
        assert (purchase["plan_code"], purchase["verification_status"]) == ("plus", "verified")
