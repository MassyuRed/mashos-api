from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest



@pytest.fixture
def verification_clock(monkeypatch):
    calls = []

    async def start():
        calls.append("start")
        return "2026-11-30T05:00:00+00:00"

    import subscription_verifier_ios as apple
    import subscription_verifier_android as google
    monkeypatch.setattr(apple, "start_store_verification", start)
    monkeypatch.setattr(google, "start_store_verification", start)
    return calls


@pytest.mark.parametrize("store", ["ios", "android"])
@pytest.mark.parametrize("failure_stage", ["configuration", "verification", "projection", "stale_observation"])
def test_store_retry_finishes_same_notification_and_skips_processed_duplicate(
    client, monkeypatch, store, failure_stage,
):
    import subscription_webhooks as webhooks
    from subscription_projection import PurchaseReconciliationRetry, VerifiedPurchase

    event = {"id": 19, "processed": False, "error_message": None}
    failed_delivery = True
    attempts = {"verification": 0, "projection": 0}
    provider = "apple" if store == "ios" else "google"
    purchase = VerifiedPurchase(
        store=store, product_id="synthetic.plus", plan_code="plus", status="active",
        verification_status="verified", store_ref="synthetic-store-reference",
        purchase_token="synthetic-purchase" if store == "android" else None,
        transaction_id="synthetic-transaction" if store == "ios" else None,
    )

    async def log_event(**kwargs):
        assert kwargs["event_id"] == "synthetic-notification"
        assert kwargs["store"] == store
        return dict(event)

    async def mark_event(event_id, *, processed, error_message=None):
        assert event_id == event["id"]
        event.update(processed=processed, error_message=error_message)

    async def verify(**kwargs):
        attempts["verification"] += 1
        if failed_delivery and failure_stage == "verification":
            raise TimeoutError("fixture verification timeout")
        return purchase

    async def resolve_owner(**kwargs):
        return "synthetic-owner"

    async def project(*, user_id, verified_purchase):
        assert user_id == "synthetic-owner"
        assert verified_purchase is purchase
        attempts["projection"] += 1
        if failed_delivery and failure_stage == "projection":
            raise TimeoutError("fixture projection timeout")
        if failed_delivery and failure_stage == "stale_observation":
            raise PurchaseReconciliationRetry("fixture older store response")

    monkeypatch.setattr(webhooks, "log_store_notification", log_event)
    monkeypatch.setattr(webhooks, "mark_store_notification_processed", mark_event)
    monkeypatch.setattr(webhooks, "resolve_user_id_for_purchase", resolve_owner)
    monkeypatch.setattr(webhooks, "persist_verified_purchase", project)
    monkeypatch.setattr(webhooks, f"verify_{store}_subscription", verify)
    monkeypatch.setattr(
        webhooks, f"is_{store}_verification_configured",
        lambda: not failed_delivery or failure_stage != "configuration",
    )

    if store == "ios":
        monkeypatch.setattr(webhooks, "_decode_apple_notification", lambda _: (
            "synthetic-notification", "did_renew", {}, {"transactionId": purchase.transaction_id}, {},
        ))
    else:
        monkeypatch.delenv("COCOLON_IAP_GOOGLE_WEBHOOK_BEARER", raising=False)
        monkeypatch.setattr(webhooks, "_decode_google_pubsub_message", lambda _: (
            "synthetic-notification", "subscriptionNotification",
            {"subscriptionNotification": {"purchaseToken": purchase.purchase_token}},
        ))

    endpoint = f"/subscription/webhooks/{provider}"
    failed = client.post(endpoint, json={})
    assert failed.status_code == 503
    assert event["processed"] is False
    assert event["error_message"] == (
        ("ios" if store == "ios" else "google") + "_verification_not_configured"
        if failure_stage == "configuration" else "processing_failed"
    )

    failed_delivery = False
    replay = client.post(endpoint, json={})
    assert replay.status_code == 200
    assert replay.json() == {"ok": True, "processed": True}
    assert event == {"id": 19, "processed": True, "error_message": None}
    assert attempts["verification"] == (1 if failure_stage == "configuration" else 2)
    assert attempts["projection"] == (2 if failure_stage in {"projection", "stale_observation"} else 1)

    duplicate = client.post(endpoint, json={})
    assert duplicate.status_code == 200
    assert duplicate.json() == {"ok": True, "duplicate": True}
    assert attempts["verification"] == (1 if failure_stage == "configuration" else 2)
    assert attempts["projection"] == (2 if failure_stage in {"projection", "stale_observation"} else 1)


def test_late_store_notification_failure_cannot_reopen_a_processed_event(monkeypatch):
    import subscription_projection as projection

    async def apply_patch(table, *, filters, patch):
        assert table == projection.NOTIFICATION_LOG_TABLE
        assert filters == {"id": "eq.19", "processed": "eq.false"}
        assert patch["processed"] is False
        return {}  # The completed row no longer matches the conditional update.

    monkeypatch.setattr(projection, "patch_rows", apply_patch)
    assert asyncio.run(projection.mark_store_notification_processed(19, processed=False)) == {}


@pytest.mark.parametrize("status_code", [200, 503])
def test_google_purchase_acknowledgement_propagates_unsuccessful_response(monkeypatch, status_code):
    import subscription_verifier_android as verifier

    async def get_access_token():
        return "synthetic-provider-token"

    def google_response(request):
        assert request.method == "POST"
        return httpx.Response(status_code)

    provider_client = httpx.AsyncClient(transport=httpx.MockTransport(google_response))
    monkeypatch.setattr(verifier, "_get_google_access_token", get_access_token)
    monkeypatch.setattr(verifier, "_google_package_name", lambda: "synthetic.mobile")
    monkeypatch.setattr(verifier.httpx, "AsyncClient", lambda **kwargs: provider_client)

    acknowledgement = verifier.acknowledge_android_subscription(
        purchase_token="synthetic-purchase", product_id="synthetic.plus",
    )
    if status_code == 200:
        assert asyncio.run(acknowledgement) is None
    else:
        with pytest.raises(verifier.AndroidVerificationError, match="HTTP 503"):
            asyncio.run(acknowledgement)


@pytest.mark.parametrize(
    ("apple_status", "end_days", "grace_days", "effective_end_days", "access"),
    [
        (4, -1, 2, 2, True),  # Billing grace continues past the paid term.
        (4, -2, -1, -1, False),  # A grace period has its own end.
        (4, -1, None, -1, False),
        (4, -1, "invalid", -1, False),
        (1, 1, 2, 1, True),  # Active renewal consumes the new paid term.
        (3, -1, 2, -1, False),  # Billing retry outside grace has no access.
        (5, 1, 2, 1, False),  # Revoked rights never inherit grace.
    ],
)
def test_apple_billing_grace_projects_the_verified_access_period(
    monkeypatch, verification_clock, apple_status, end_days, grace_days, effective_end_days, access,
):
    import subscription_verifier_ios as verifier
    from subscription_projection import verified_purchase_confers_access

    now = datetime.now(timezone.utc).replace(microsecond=0)

    def stamp(days):
        return int((now + timedelta(days=days)).timestamp() * 1000)

    payloads = {
        "transaction": {
            "productId": "synthetic.plus", "bundleId": "synthetic.mobile",
            "originalTransactionId": "original-transaction", "expiresDate": stamp(end_days),
        },
        "renewal": {"autoRenewStatus": 1},
    }
    if grace_days is not None:
        payloads["renewal"]["gracePeriodExpiresDate"] = (
            stamp(grace_days) if isinstance(grace_days, int) else grace_days
        )

    async def get_status(_):
        assert verification_clock == ["start"]
        return {"data": [{"lastTransactions": [{
            "status": apple_status,
            "signedTransactionInfo": "transaction",
            "signedRenewalInfo": "renewal",
        }]}]}

    async def resolve_plan(*_):
        return "plus"

    monkeypatch.setattr(verifier, "_apple_get", get_status)
    monkeypatch.setattr(verifier, "decode_apple_jws_payload", payloads.get)
    monkeypatch.setattr(verifier, "_apple_bundle_id", lambda: "synthetic.mobile")
    monkeypatch.setattr(verifier, "resolve_plan_code_by_product_id", resolve_plan)

    async def verify():
        try:
            return await verifier.verify_ios_subscription(transaction_id="original-transaction")
        except verifier.IOSVerificationInactive as exc:
            return exc.verified_purchase

    purchase = asyncio.run(verify())
    assert purchase.verification_started_at == "2026-11-30T05:00:00+00:00"
    assert purchase.expires_at == (now + timedelta(days=effective_end_days)).isoformat()
    assert verified_purchase_confers_access(purchase) is access


@pytest.mark.parametrize(
    ("store_state", "enabled", "end_days", "expected_renewal", "access"),
    [
        ("ACTIVE", True, 1, True, True),
        ("CANCELED", False, 1, False, True),
        ("CANCELED", False, -1, False, False),
        ("ACTIVE", None, 1, False, True),
    ],
)
def test_google_purchase_uses_renewal_flag_without_changing_access_until_expiry(
    monkeypatch, verification_clock, store_state, enabled, end_days, expected_renewal, access,
):
    import subscription_verifier_android as verifier
    from subscription_projection import verified_purchase_confers_access

    async def access_token():
        return "synthetic-provider-token"

    async def resolve_plan(*_):
        return "plus"

    def google_response(request):
        assert verification_clock == ["start"]
        assert request.method == "GET"
        renewal_plan = {"recurringPrice": {"units": "680"}}
        if enabled is not None:
            renewal_plan["autoRenewEnabled"] = enabled
        return httpx.Response(200, json={
            "subscriptionState": f"SUBSCRIPTION_STATE_{store_state}",
            "lineItems": [{
                "productId": "synthetic.plus",
                "expiryTime": (datetime.now(timezone.utc) + timedelta(days=end_days)).isoformat(),
                "autoRenewingPlan": renewal_plan,
            }],
        })

    provider_client = httpx.AsyncClient(transport=httpx.MockTransport(google_response))
    monkeypatch.setattr(verifier, "_get_google_access_token", access_token)
    monkeypatch.setattr(verifier, "_google_package_name", lambda: "synthetic.mobile")
    monkeypatch.setattr(verifier, "resolve_plan_code_for_purchase", resolve_plan)
    monkeypatch.setattr(verifier.httpx, "AsyncClient", lambda **kwargs: provider_client)

    purchase = asyncio.run(verifier.verify_android_subscription(purchase_token="synthetic-purchase"))
    assert purchase.verification_started_at == "2026-11-30T05:00:00+00:00"
    assert purchase.auto_renew is expected_renewal
    assert verified_purchase_confers_access(purchase) is access


@pytest.mark.parametrize("store", ["ios", "android"])
@pytest.mark.parametrize("inactive", [False, True])
def test_client_purchase_reverifies_after_overlapping_store_update(client, monkeypatch, store, inactive):
    import api_subscription as subscriptions
    from subscription_projection import CanonicalSubscriptionState, PurchaseReconciliationRetry, VerifiedPurchase

    owner = "synthetic-owner"
    verification_calls = []
    persistence_calls = []
    purchase = VerifiedPurchase(
        store=store, product_id="synthetic.plus", plan_code="plus", status="revoked" if inactive else "active",
        verification_status="revoked" if inactive else "verified", store_ref="synthetic-order",
    )

    async def resolve_owner(access_token):
        assert access_token == "synthetic-token"
        return owner

    async def verify(**kwargs):
        verification_calls.append(kwargs)
        if inactive:
            error_type = (
                subscriptions.AndroidVerificationInactive if store == "android" else subscriptions.IOSVerificationInactive
            )
            raise error_type("subscription_revoked", "Subscription was revoked.", purchase)
        return purchase

    async def reconcile(*, user_id, verified_purchase):
        assert user_id == owner
        assert verified_purchase is purchase
        persistence_calls.append(verified_purchase)
        if len(persistence_calls) == 1:
            raise PurchaseReconciliationRetry("Competing committed store write")
        return CanonicalSubscriptionState(owner, "plus", [])

    monkeypatch.setattr(subscriptions, "_resolve_user_id_from_token", resolve_owner)
    monkeypatch.setattr(subscriptions, f"is_{store}_verification_configured", lambda: True)
    monkeypatch.setattr(subscriptions, f"verify_{store}_subscription", verify)
    monkeypatch.setattr(subscriptions, "persist_verified_purchase", reconcile)

    async def touch(*args, **kwargs):
        pass

    monkeypatch.setattr(subscriptions, "touch_active_user", touch)
    body = {"platform": store, "subscription_tier": "plus", "product_id": "synthetic.plus"}
    body["transaction_id" if store == "ios" else "purchase_token"] = "synthetic-order"
    headers = {"Authorization": "Bearer synthetic-token"}
    stale = client.post("/subscription/update", headers=headers, json=body)
    assert stale.status_code == 503
    assert stale.json()["detail"]["code"] == "subscription_verification_retry"
    assert len(verification_calls) == len(persistence_calls) == 1

    retried = client.post("/subscription/update", headers=headers, json=body)
    assert len(verification_calls) == len(persistence_calls) == 2
    if inactive:
        assert retried.status_code == 422
        assert retried.json()["detail"]["code"] == "subscription_revoked"
    else:
        assert retried.status_code == 200
        assert retried.json()["subscription_tier"] == "plus"


def test_duplicate_notification_insert_preserves_processed_row(monkeypatch):
    import subscription_projection as projection

    existing_row = {"id": 9, "store": "ios", "event_id": "duplicate", "processed": True}

    async def insert(path, *, params, json, headers, **kwargs):
        assert path == "/rest/v1/store_notification_log"
        assert params == {"on_conflict": "store,event_id"}
        assert headers["Prefer"] == "resolution=ignore-duplicates,return=representation"
        assert json["processed"] is False
        return httpx.Response(201, json=[])

    async def get(path, *, params, **kwargs):
        assert path == "/rest/v1/store_notification_log"
        assert params["store"] == "eq.ios"
        assert params["event_id"] == "eq.duplicate"
        return httpx.Response(200, json=[existing_row])

    monkeypatch.setattr(projection, "_sb_post_shared", insert)
    monkeypatch.setattr(projection, "_sb_get_shared", get)
    monkeypatch.setattr(projection, "_headers", lambda *, prefer=None: {"Prefer": prefer})
    event = asyncio.run(projection.log_store_notification(
        store="ios", event_id="duplicate", event_type="did_renew", payload={},
    ))
    assert event == existing_row


@pytest.mark.parametrize("requested", ["synthetic.old", "synthetic.new", None])
@pytest.mark.parametrize("renewed", [False, True])
def test_google_deferred_replacement_uses_the_entitlement_in_force(requested, renewed):
    from subscription_verifier_android import _select_line_item

    now = datetime.now(timezone.utc)
    old_line = {
        "productId": "synthetic.old",
        "expiryTime": (now + timedelta(days=-1 if renewed else 1)).isoformat(),
    }
    new_line = {"productId": "synthetic.new"}
    if renewed:
        new_line["expiryTime"] = (now + timedelta(days=30)).isoformat()

    provider_response = {"linkedPurchaseToken": "previous-token", "lineItems": [old_line, new_line]}
    assert _select_line_item(provider_response, requested) == (new_line if renewed else old_line)


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_history_observes_a_purchase_change_written_by_another_process(client, monkeypatch, method):
    import api_emotion_history_search as history
    import subscription_projection as projection
    import subscription_store as store
    import subscription_webhooks as webhooks
    from publish_governance import parse_iso_utc

    owner = "synthetic-owner"
    auth = {"Authorization": "Bearer synthetic-token"}
    now = datetime.now(timezone.utc)
    old_record = {"id": "retained-owner-record", "created_at": (now - timedelta(days=100)).isoformat()}
    recent_record = {"id": "owner-recent-record", "created_at": now.isoformat()}
    profile_reads = []
    history_reads = []
    canonical_tier = "plus"
    event_stage = "revoked"
    event_number = 0
    reader_cache = {}
    webhook_cache = {}

    async def fetch_profile(user_id):
        assert user_id == owner
        profile_reads.append(user_id)
        return {store.TIER_COLUMN: canonical_tier}

    async def resolve_owner(token):
        assert token == "synthetic-token"
        return owner

    async def read_history(*, params):
        assert ("user_id", f"eq.{owner}") in params
        history_reads.append(params)
        start = next(value.removeprefix("gte.") for name, value in params if name == "created_at" and value.startswith("gte."))
        return httpx.Response(200, json=[
            row for row in (recent_record, old_record) if parse_iso_utc(row["created_at"]) >= parse_iso_utc(start)
        ])

    async def verify_order(**_kwargs):
        return projection.VerifiedPurchase(
            store="android", product_id="synthetic.plus", plan_code="plus",
            status=event_stage, verification_status="revoked" if event_stage == "revoked" else "verified",
            store_ref="synthetic-store-ref", app_user_id_hint=owner,
            verification_started_at="2026-11-30T10:00:00+00:00",
        )

    async def persist_projection(name, payload, **_kwargs):
        nonlocal canonical_tier
        assert name == "subscription_reconcile_tier"
        assert payload["p_user_id"] == owner
        canonical_tier = "free" if payload["p_purchase"]["status"] == "revoked" else "plus"
        return httpx.Response(200, json={"status": "ok", "subscription_tier": canonical_tier},
                              request=httpx.Request("POST", "https://example.invalid"))

    async def fetch_entitlements(user_id):
        assert user_id == owner
        return [{
            "plan_code": "plus", "status": event_stage, "expires_at": "2099-01-01T00:00:00Z",
            "store": "android", "store_ref": "synthetic-store-ref", "source": "google_play_verification",
        }]

    async def log_event(**_kwargs):
        return {"id": event_number, "processed": False}

    async def mark_event(*_args, **_kwargs):
        pass

    async def resolve_purchase_user(**kwargs):
        return kwargs["app_user_id_hint"]

    monkeypatch.setattr(store, "_fetch_profile_row", fetch_profile)
    monkeypatch.setattr(store, "TIER_CACHE_TTL_SECONDS", 60)
    monkeypatch.setattr(history, "_resolve_user_id_from_token", resolve_owner)
    monkeypatch.setattr(history, "_sb_get_emotions", read_history)
    monkeypatch.setattr(webhooks, "is_android_verification_configured", lambda: True)
    monkeypatch.delenv("COCOLON_IAP_GOOGLE_WEBHOOK_BEARER", raising=False)
    monkeypatch.setattr(webhooks, "_decode_google_pubsub_message", lambda _: (
        str(event_number), "subscriptionNotification", {"subscriptionNotification": {"purchaseToken": "synthetic"}},
    ))
    monkeypatch.setattr(webhooks, "log_store_notification", log_event)
    monkeypatch.setattr(webhooks, "mark_store_notification_processed", mark_event)
    monkeypatch.setattr(webhooks, "resolve_user_id_for_purchase", resolve_purchase_user)
    monkeypatch.setattr(webhooks, "verify_android_subscription", verify_order)
    monkeypatch.setattr(projection, "sb_post_rpc", persist_projection)
    monkeypatch.setattr(projection, "fetch_user_entitlement_rows", fetch_entitlements)
    monkeypatch.setattr("active_users_store.touch_active_user", mark_event)

    def read(tier, records):
        monkeypatch.setattr(store, "_tier_cache", reader_cache)
        profile_reads.clear()
        history_reads.clear()
        request_args = {"json": {"query": None}} if method == "POST" else {}
        response = client.request(method, "/emotion/history/search", headers=auth, **request_args)
        assert profile_reads == [owner]
        assert len(history_reads) == 1
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["meta"]["applied"]["subscription_tier"] == tier
        assert [item["id"] for item in body["items"]] == records

    def deliver(stage):
        nonlocal event_number, event_stage
        event_number += 1
        event_stage = stage
        monkeypatch.setattr(store, "_tier_cache", webhook_cache)
        response = client.post("/subscription/webhooks/google", json={})
        assert response.status_code == 200 and response.json()["processed"]

    read("plus", [recent_record["id"], old_record["id"]])
    deliver("revoked")
    read("free", [recent_record["id"]])
    deliver("active")
    read("plus", [recent_record["id"], old_record["id"]])
