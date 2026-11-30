from __future__ import annotations

import asyncio

import httpx
import pytest


@pytest.mark.parametrize("store", ["ios", "android"])
@pytest.mark.parametrize("failure_stage", ["configuration", "verification", "projection"])
def test_store_retry_finishes_same_notification_and_skips_processed_duplicate(
    client, monkeypatch, store, failure_stage,
):
    import subscription_webhooks as webhooks
    from subscription_projection import VerifiedPurchase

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
    assert attempts["projection"] == (2 if failure_stage == "projection" else 1)

    duplicate = client.post(endpoint, json={})
    assert duplicate.status_code == 200
    assert duplicate.json() == {"ok": True, "duplicate": True}
    assert attempts["verification"] == (1 if failure_stage == "configuration" else 2)
    assert attempts["projection"] == (2 if failure_stage == "projection" else 1)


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
