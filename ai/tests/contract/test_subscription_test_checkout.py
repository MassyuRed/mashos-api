from __future__ import annotations

import asyncio

import httpx
import pytest

TEST_OWNER = "abcdef01-2345-4678-9abc-def012345678"
OTHER_OWNER = "abcdef02-2345-4678-9abc-def012345678"
REVIEW_OWNER = "abcdef03-2345-4678-9abc-def012345678"


@pytest.fixture
def checkout(monkeypatch):
    import api_subscription as api
    import subscription_bootstrap_store as catalog

    state = {
        "sale_row": {"sales_enabled": False},
        "plus_rows": [],
        "ios_ready": True,
        "android_ready": True,
    }

    async def owner(token):
        return {"tester": TEST_OWNER, "reviewer": REVIEW_OWNER}.get(token, OTHER_OWNER)

    async def runtime_settings():
        return state["sale_row"]

    async def plan_rows():
        return state["plus_rows"]

    async def alias_rows():
        return []

    monkeypatch.setenv("COCOLON_IAP_TEST_CHECKOUT_USER_ID", TEST_OWNER.upper())
    monkeypatch.setenv("COCOLON_IAP_APPLE_TRY_SANDBOX", "true")
    monkeypatch.delenv("COCOLON_IAP_IOS_REVIEW_CHECKOUT_USER_ID", raising=False)
    monkeypatch.setattr(api, "_resolve_user_id_from_token", owner)
    monkeypatch.setattr(catalog, "_fetch_runtime_settings", runtime_settings)
    monkeypatch.setattr(catalog, "_fetch_plan_catalog_rows", plan_rows)
    monkeypatch.setattr(catalog, "_fetch_alias_rows", alias_rows)
    monkeypatch.setattr(api, "is_ios_verification_configured", lambda: state["ios_ready"])
    monkeypatch.setattr(api, "is_android_verification_configured", lambda: state["android_ready"])
    return state


def _headers(token, platform="ios"):
    return {"X-Platform": platform, "Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("platform", ["ios", "android"])
def test_checkout_requires_test_owner_platform_and_explicit_public_hold(client, checkout, monkeypatch, platform):
    public_response = client.get("/subscription/bootstrap", headers=_headers("tester", platform))
    assert public_response.json()["sales_enabled"] is False
    assert public_response.json()["client_sales_enabled"] is False
    assert public_response.json()["plans"]["plus"]["purchasable"] is False

    endpoint = "/subscription/test-checkout"
    assert client.get(endpoint, headers={"X-Platform": platform}).json() == {"enabled": False}
    assert client.get(endpoint, headers=_headers("other", platform)).json() == {"enabled": False}
    assert client.get(endpoint, headers=_headers("tester", "unrecognized")).json() == {"enabled": False}
    permitted = client.get(endpoint, headers=_headers("tester", platform))
    assert permitted.json() == {"enabled": True}
    assert permitted.headers["Cache-Control"] == "private, no-store"
    assert {"authorization", "x-platform"} <= {item.strip().lower() for item in permitted.headers["Vary"].split(",")}

    checkout["sale_row"] = {"sales_enabled": True}
    assert client.get(endpoint, headers=_headers("tester", platform)).json() == {"enabled": False}
    checkout["sale_row"] = None
    assert client.get(endpoint, headers=_headers("tester", platform)).json() == {"enabled": False}
    checkout["sale_row"] = {"sales_enabled": False}
    checkout["plus_rows"] = [{"plan_code": "plus", "visible": True, "purchasable": False}]
    assert client.get(endpoint, headers=_headers("tester", platform)).json() == {"enabled": False}
    checkout["plus_rows"] = []
    checkout[f"{platform}_ready"] = False
    assert client.get(endpoint, headers=_headers("tester", platform)).json() == {"enabled": False}
    checkout[f"{platform}_ready"] = True
    monkeypatch.setenv("COCOLON_IAP_TEST_CHECKOUT_USER_ID", f"{TEST_OWNER},{OTHER_OWNER}")
    assert client.get(endpoint, headers=_headers("tester", platform)).json() == {"enabled": False}


def test_ios_checkout_requires_sandbox_allowed(client, checkout, monkeypatch):
    monkeypatch.setenv("COCOLON_IAP_APPLE_TRY_SANDBOX", "false")
    assert client.get("/subscription/test-checkout", headers=_headers("tester")).json() == {"enabled": False}


def test_review_checkout_only_adds_the_ios_account_during_the_hold(client, checkout, monkeypatch):
    endpoint = "/subscription/test-checkout"
    assert client.get(endpoint, headers=_headers("reviewer")).json() == {"enabled": False}
    monkeypatch.setenv("COCOLON_IAP_IOS_REVIEW_CHECKOUT_USER_ID", REVIEW_OWNER.upper())
    assert client.get(endpoint, headers=_headers("reviewer")).json() == {"enabled": True}
    assert client.get(endpoint, headers=_headers("reviewer", "android")).json() == {"enabled": False}
    assert client.get(endpoint, headers=_headers("other")).json() == {"enabled": False}
    assert client.get(endpoint, headers=_headers("tester", "android")).json() == {"enabled": True}
    assert client.get("/subscription/bootstrap", headers=_headers("reviewer")).json()["sales_enabled"] is False

    monkeypatch.setenv("COCOLON_IAP_APPLE_TRY_SANDBOX", "false")
    assert client.get(endpoint, headers=_headers("reviewer")).json() == {"enabled": False}
    monkeypatch.setenv("COCOLON_IAP_APPLE_TRY_SANDBOX", "true")
    checkout["sale_row"] = {"sales_enabled": True}
    assert client.get(endpoint, headers=_headers("reviewer")).json() == {"enabled": False}


def test_review_checkout_purchase_and_restore_use_verified_sandbox_owner(client, checkout, monkeypatch):
    from dataclasses import replace

    import api_subscription as api
    import subscription_projection as projection

    monkeypatch.setenv("COCOLON_IAP_IOS_REVIEW_CHECKOUT_USER_ID", REVIEW_OWNER)
    receipt = projection.VerifiedPurchase(
        store="ios", product_id="synthetic.plus", plan_code="plus", status="active",
        verification_status="verified", store_ref="synthetic-transaction",
        app_user_id_hint=REVIEW_OWNER, is_test_purchase=True,
    )
    writes = []

    async def verify(**kwargs):
        assert kwargs["sandbox_only"] is True
        return receipt

    async def reconcile(user_id, **kwargs):
        writes.append(user_id)
        return projection.CanonicalSubscriptionState(user_id=user_id, subscription_tier="plus", allowed_myprofile_modes=[])

    monkeypatch.setattr(api, "verify_ios_subscription", verify)
    monkeypatch.setattr(projection, "_reconcile_profile", reconcile)
    endpoint = "/subscription/update"
    proof = {
        "platform": "ios", "subscription_tier": "plus", "product_id": "synthetic.plus",
        "transaction_id": "synthetic-transaction",
    }
    review_headers = _headers("reviewer")

    receipt = replace(receipt, is_test_purchase=False)
    assert client.post(endpoint, headers=review_headers, json={**proof, "test_checkout": True}).status_code == 422
    assert client.post(endpoint, headers=review_headers, json=proof).status_code == 403
    receipt = replace(receipt, is_test_purchase=True, app_user_id_hint=OTHER_OWNER)
    assert client.post(endpoint, headers=review_headers, json=proof).status_code == 409
    assert writes == []

    receipt = replace(receipt, app_user_id_hint=REVIEW_OWNER)
    assert client.post(endpoint, headers=review_headers, json={**proof, "test_checkout": True}).status_code == 200
    assert client.post(endpoint, headers=review_headers, json=proof).status_code == 200
    assert writes == [REVIEW_OWNER, REVIEW_OWNER]


@pytest.mark.parametrize("token,marked,expected", [
    ("reviewer", False, True), ("tester", True, True), ("tester", False, False),
    ("other", False, False), ("other", True, None),
])
def test_ios_verification_environment_follows_authenticated_checkout_scope(client, checkout, monkeypatch, token, marked, expected):
    import api_subscription as api

    requests = []

    async def verify(*, transaction_id, product_id, sandbox_only):
        requests.append(sandbox_only)
        raise api.IOSVerificationError("fixture error")

    monkeypatch.setenv("COCOLON_IAP_IOS_REVIEW_CHECKOUT_USER_ID", REVIEW_OWNER)
    monkeypatch.setattr(api, "verify_ios_subscription", verify)
    response = client.post("/subscription/update", headers=_headers(token), json={
        "platform": "ios", "transaction_id": "synthetic-transaction", "test_checkout": marked,
    })
    assert response.status_code == (403 if expected is None else 503)
    assert requests == ([] if expected is None else [expected])


@pytest.mark.parametrize("owner,expected", [(REVIEW_OWNER, True), (TEST_OWNER, False), (OTHER_OWNER, False)])
def test_expired_ios_review_account_refresh_stays_in_sandbox(checkout, monkeypatch, owner, expected):
    import api_subscription as api
    from subscription_projection import CanonicalSubscriptionState, VerifiedPurchase

    old = CanonicalSubscriptionState(
        user_id=owner, subscription_tier="free", allowed_myprofile_modes=[],
        store="ios", store_ref="synthetic-expired", expires_at="2000-01-01T00:00:00+00:00",
    )
    refreshed = CanonicalSubscriptionState(user_id=owner, subscription_tier="plus", allowed_myprofile_modes=[])
    receipt = VerifiedPurchase(
        store="ios", product_id="synthetic.plus", plan_code="plus", status="active",
        verification_status="verified", store_ref="synthetic-expired", is_test_purchase=expected,
        app_user_id_hint=owner,
    )

    async def verify(*, transaction_id, product_id, sandbox_only):
        assert (transaction_id, sandbox_only) == (old.store_ref, expected)
        return receipt

    async def persist(*, user_id, verified_purchase):
        assert user_id == owner and verified_purchase is receipt
        return refreshed

    monkeypatch.setenv("COCOLON_IAP_IOS_REVIEW_CHECKOUT_USER_ID", REVIEW_OWNER)
    monkeypatch.setattr(api, "verify_ios_subscription", verify)
    monkeypatch.setattr(api, "persist_verified_purchase", persist)
    assert asyncio.run(api._refresh_expired_subscription_from_store(owner, old)) is refreshed


@pytest.mark.parametrize("inactive", [False, True])
def test_test_checkout_rejects_real_purchase_but_preserves_real_restore(client, checkout, monkeypatch, inactive):
    import api_subscription as api
    import subscription_projection as projection

    purchase = projection.VerifiedPurchase(
        store="ios",
        product_id="synthetic.plus",
        plan_code="plus",
        status="expired" if inactive else "active",
        verification_status="verified",
        store_ref="synthetic-transaction",
    )
    stored = []

    async def verify(**kwargs):
        if inactive:
            raise api.IOSVerificationInactive("subscription_inactive", "Expired purchase.", purchase)
        return purchase

    async def persist(*, user_id, verified_purchase):
        stored.append((user_id, verified_purchase))
        return projection.CanonicalSubscriptionState(user_id=user_id, subscription_tier="plus", allowed_myprofile_modes=[])

    monkeypatch.setattr(api, "verify_ios_subscription", verify)
    monkeypatch.setattr(api, "persist_verified_purchase", persist)
    proof = {
        "platform": "ios", "subscription_tier": "plus",
        "transaction_id": "synthetic-transaction", "product_id": "synthetic.plus",
    }
    outsider = client.post("/subscription/update", headers=_headers("other"), json={**proof, "test_checkout": True})
    assert outsider.status_code == 403
    rejected = client.post("/subscription/update", headers=_headers("tester"), json={**proof, "test_checkout": True})
    assert rejected.status_code == 422
    assert rejected.json()["detail"]["code"] == "test_purchase_required"
    assert stored == []

    restored = client.post("/subscription/update", headers=_headers("tester"), json=proof)
    assert restored.status_code == (422 if inactive else 200)
    assert stored == [(TEST_OWNER, purchase)]


def test_unmarked_observer_cannot_create_real_purchase_for_test_owner(client, checkout, monkeypatch):
    import api_subscription as api
    import subscription_projection as projection

    receipt = projection.VerifiedPurchase(
        store="android", product_id="synthetic.plus", plan_code="plus",
        status="active", verification_status="verified", store_ref="synthetic-token",
        purchase_token="synthetic-token", app_user_id_hint=TEST_OWNER,
    )
    binding = None
    writes = []

    async def find_entitlement(store, reference):
        assert (store, reference) == ("android", "synthetic-token")
        return binding

    async def find_claim(**kwargs):
        assert kwargs["purchase_token"] == "synthetic-token"
        return None

    async def reconcile(user_id, **kwargs):
        writes.append(user_id)
        return projection.CanonicalSubscriptionState(user_id=user_id, subscription_tier="plus", allowed_myprofile_modes=[])

    async def verify(**kwargs):
        return receipt

    monkeypatch.setattr(projection, "find_entitlement_by_store_ref", find_entitlement)
    monkeypatch.setattr(projection, "find_purchase_claim", find_claim)
    monkeypatch.setattr(projection, "_reconcile_profile", reconcile)
    monkeypatch.setattr(api, "verify_android_subscription", verify)
    proof = {
        "platform": "android", "subscription_tier": "plus",
        "purchase_token": "synthetic-token", "product_id": "synthetic.plus",
    }
    endpoint = "/subscription/update"
    assert client.post(endpoint, headers=_headers("tester", "android"), json=proof).status_code == 403
    checkout["sale_row"] = None
    assert client.post(endpoint, headers=_headers("tester", "android"), json=proof).status_code == 403
    checkout["sale_row"] = {"sales_enabled": False}
    binding = {"user_id": TEST_OWNER, "raw_payload": {"testPurchase": {}}}
    assert client.post(endpoint, headers=_headers("tester", "android"), json=proof).status_code == 403
    assert writes == []

    binding = {"user_id": TEST_OWNER, "raw_payload": {}}
    assert client.post(endpoint, headers=_headers("tester", "android"), json=proof).status_code == 200
    assert writes == [TEST_OWNER]

    binding = None
    checkout["sale_row"] = {"sales_enabled": True}
    assert client.post(endpoint, headers=_headers("tester", "android"), json=proof).status_code == 200
    assert writes == [TEST_OWNER, TEST_OWNER]

    checkout["sale_row"] = {"sales_enabled": False}
    receipt.app_user_id_hint = OTHER_OWNER
    assert client.post(endpoint, headers=_headers("other", "android"), json=proof).status_code == 200
    assert writes == [TEST_OWNER, TEST_OWNER, OTHER_OWNER]


@pytest.mark.parametrize("store", ["ios", "android"])
@pytest.mark.parametrize("test_purchase,owner,public_sales_open,allowed_stores", [
    (False, TEST_OWNER, False, ()),
    (True, OTHER_OWNER, False, ()),
    (True, TEST_OWNER, False, ("ios", "android")),
    (True, REVIEW_OWNER, False, ("ios",)),
    (False, REVIEW_OWNER, False, ()),
    (False, OTHER_OWNER, False, ("ios", "android")),
    (False, TEST_OWNER, True, ("ios", "android")),
])
def test_store_notifications_keep_test_purchases_owner_bound(
    client, checkout, monkeypatch, store, test_purchase, owner, public_sales_open, allowed_stores,
):
    import subscription_projection as projection
    import subscription_webhooks as webhooks

    monkeypatch.setenv("COCOLON_IAP_IOS_REVIEW_CHECKOUT_USER_ID", REVIEW_OWNER)
    checkout["sale_row"] = {"sales_enabled": public_sales_open}
    allowed = store in allowed_stores
    receipt = projection.VerifiedPurchase(
        store=store, product_id="synthetic.plus", plan_code="plus", status="active",
        verification_status="verified", store_ref="synthetic-store-ref",
        transaction_id="synthetic-transaction", original_transaction_id="synthetic-original",
        purchase_token="synthetic-token" if store == "android" else None,
        app_user_id_hint=owner, is_test_purchase=test_purchase,
    )
    writes = []
    completed = []

    async def log_notification(**kwargs):
        return {"id": 1, "processed": False}

    async def complete(notification_id, **kwargs):
        completed.append(kwargs)

    async def reconcile(user_id, **kwargs):
        writes.append(user_id)
        return projection.CanonicalSubscriptionState(user_id=user_id, subscription_tier="plus", allowed_myprofile_modes=[])

    async def find_entitlement(store, reference):
        return None

    async def find_claim(**kwargs):
        return None

    async def verify(**kwargs):
        if store == "ios":
            assert kwargs["sandbox_only"] is test_purchase
        return receipt

    monkeypatch.setattr(webhooks, "log_store_notification", log_notification)
    monkeypatch.setattr(webhooks, "mark_store_notification_processed", complete)
    monkeypatch.setattr(projection, "_reconcile_profile", reconcile)
    monkeypatch.setattr(projection, "find_entitlement_by_store_ref", find_entitlement)
    monkeypatch.setattr(projection, "find_purchase_claim", find_claim)
    if store == "ios":
        def decode(payload):
            outer = {"data": {"environment": "Sandbox" if test_purchase else "Production"}}
            return "synthetic-event", "DID_RENEW", outer, {"transactionId": "synthetic-transaction"}, {}

        monkeypatch.setattr(webhooks, "decode_verified_apple_notification", decode)
        monkeypatch.setattr(webhooks, "is_ios_verification_configured", lambda: True)
        monkeypatch.setattr(webhooks, "verify_ios_subscription", verify)
        if not test_purchase:
            assert client.post("/subscription/webhooks/apple/sandbox", json={}).status_code == 401
            assert completed == []
        endpoint = "/subscription/webhooks/apple/sandbox" if test_purchase else "/subscription/webhooks/apple"
        response = client.post(endpoint, json={})
    else:
        monkeypatch.setenv(webhooks.GOOGLE_RELAY_BEARER_ENV, "synthetic")
        monkeypatch.setattr(webhooks, "is_android_verification_configured", lambda: True)
        monkeypatch.setattr(webhooks, "verify_android_subscription", verify)
        response = client.post(
            "/subscription/webhooks/google", headers={"Authorization": "Bearer synthetic"},
            json={"developerNotification": {}, "subscriptionNotification": {"purchaseToken": "synthetic-token"}},
        )

    assert response.status_code == 200
    assert response.json() == {"ok": True, "processed" if allowed else "logged_only": True}
    assert writes == ([owner] if allowed else [])
    assert completed == ([{"processed": True}] if allowed else [
        {"processed": True, "error_message": "test_purchase_not_allowed"}
    ])


@pytest.mark.parametrize("test_marker", [None, {}])
def test_google_proof_marks_empty_test_purchase_object(monkeypatch, test_marker):
    import subscription_verifier_android as verifier

    async def token():
        return "synthetic"

    async def time_anchor():
        return "2026-12-05T05:00:00+00:00"

    async def plan_code(*_):
        return "plus"

    def store_response(request):
        assert request.url.host == "androidpublisher.googleapis.com"
        assert "/subscriptionsv2/" in request.url.path
        body = {
            "subscriptionState": "SUBSCRIPTION_STATE_ACTIVE",
            "lineItems": [{"productId": "synthetic.plus"}],
        }
        if test_marker is not None:
            body["testPurchase"] = test_marker
        return httpx.Response(200, json=body)

    store_client = httpx.AsyncClient(transport=httpx.MockTransport(store_response))
    monkeypatch.setattr(verifier, "_get_google_access_token", token)
    monkeypatch.setattr(verifier, "_google_package_name", lambda: "synthetic.mobile")
    monkeypatch.setattr(verifier, "start_store_verification", time_anchor)
    monkeypatch.setattr(verifier, "resolve_plan_code_for_purchase", plan_code)
    monkeypatch.setattr(verifier.httpx, "AsyncClient", lambda **_: store_client)

    purchase = asyncio.run(verifier.verify_android_subscription(purchase_token="synthetic-transaction"))
    assert purchase.is_test_purchase is (test_marker is not None)


@pytest.mark.parametrize("scoped,server_sandbox,receipt_sandbox,signature_valid,expected", [
    (False, True, True, True, True),
    (False, False, True, True, None),
    (False, True, False, True, None),
    (False, True, True, False, None),
    (False, False, False, True, False),
    (True, True, True, True, True),
    (True, True, True, False, None),
    (True, False, False, True, None),
])
def test_apple_test_proof_requires_sandbox_server_and_signature(
    monkeypatch, scoped, server_sandbox, receipt_sandbox, signature_valid, expected,
):
    import subscription_verifier_ios as verifier
    import subscription_webhooks_apple as apple

    async def status(_, *, sandbox_only):
        assert sandbox_only is scoped
        return {
            "_apple_base_url": verifier._APPLE_SANDBOX_BASE_URL if server_sandbox else verifier._APPLE_PRODUCTION_BASE_URL,
            "data": [{"lastTransactions": [{"status": 1, "signedTransactionInfo": "fixture-signed-transaction"}]}],
        }

    def decode(raw):
        if not raw:
            return {}
        return {
            "transactionId": "synthetic-transaction",
            "bundleId": "synthetic.mobile",
            "productId": "synthetic.plus",
            "environment": "Sandbox" if receipt_sandbox else "Production",
        }

    async def plan_code(*_):
        return "plus"

    async def time_anchor():
        return "2026-12-05T05:00:00+00:00"

    signatures = []

    def signature(*, signed_tx, bundle_id):
        signatures.append((signed_tx, bundle_id))
        if not signature_valid:
            raise ValueError("Signature fixture rejected.")

    monkeypatch.setattr(verifier, "_apple_get", status)
    monkeypatch.setattr(verifier, "_apple_bundle_id", lambda: "synthetic.mobile")
    monkeypatch.setattr(verifier, "decode_apple_jws_payload", decode)
    monkeypatch.setattr(verifier, "resolve_plan_code_by_product_id", plan_code)
    monkeypatch.setattr(verifier, "start_store_verification", time_anchor)
    monkeypatch.setattr(apple, "verify_apple_sandbox_transaction_signature", signature)

    operation = verifier.verify_ios_subscription(transaction_id="synthetic-transaction", sandbox_only=scoped)
    if expected is None:
        with pytest.raises(verifier.IOSVerificationError):
            asyncio.run(operation)
    else:
        purchase = asyncio.run(operation)
        assert purchase.is_test_purchase is expected
    assert signatures == ([("fixture-signed-transaction", "synthetic.mobile")] if server_sandbox and receipt_sandbox else [])


@pytest.mark.parametrize("sandbox_only,enabled,prod_status,expected_hosts", [
    (True, True, 401, ("sandbox",)),
    (True, False, 401, ()),
    (False, True, 401, ("production",)),
    (False, True, 404, ("production", "sandbox")),
    (False, False, 404, ("production",)),
    (False, True, 200, ("production",)),
])
def test_apple_api_environment_uses_sandbox_directly_only_when_scoped(
    monkeypatch, sandbox_only, enabled, prod_status, expected_hosts,
):
    import subscription_verifier_ios as verifier

    async def token():
        assert expected_hosts
        return "synthetic"

    attempts = []

    def store_response(request):
        assert request.url.path == "/inApps/v1/subscriptions/synthetic-transaction"
        assert request.headers["Authorization"] == "Bearer synthetic"
        sandbox = request.url.host == httpx.URL(verifier._APPLE_SANDBOX_BASE_URL).host
        attempts.append("sandbox" if sandbox else "production")
        return httpx.Response(200 if sandbox else prod_status, json={"data": []})

    monkeypatch.setenv("COCOLON_IAP_APPLE_TRY_SANDBOX", "true" if enabled else "false")
    monkeypatch.setattr(verifier, "_get_apple_bearer_token", token)
    create_client = httpx.AsyncClient
    transport = httpx.MockTransport(store_response)
    monkeypatch.setattr(verifier.httpx, "AsyncClient", lambda **kwargs: create_client(transport=transport, **kwargs))

    operation = verifier._apple_get("/inApps/v1/subscriptions/synthetic-transaction", sandbox_only=sandbox_only)
    if not expected_hosts:
        with pytest.raises(verifier.IOSVerificationConfigError, match="disabled"):
            asyncio.run(operation)
    elif expected_hosts[-1] == "production" and prod_status != 200:
        with pytest.raises(verifier.IOSVerificationError, match=f"status={prod_status}"):
            asyncio.run(operation)
    else:
        result = asyncio.run(operation)
        assert result["_apple_base_url"] == (
            verifier._APPLE_SANDBOX_BASE_URL if expected_hosts[-1] == "sandbox" else verifier._APPLE_PRODUCTION_BASE_URL
        )
    assert tuple(attempts) == expected_hosts
