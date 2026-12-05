from __future__ import annotations

import asyncio
from base64 import b64encode
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID


@pytest.fixture
def google_relay_auth(monkeypatch):
    import subscription_webhooks as webhooks

    monkeypatch.setenv(webhooks.GOOGLE_RELAY_BEARER_ENV, "synthetic-relay-token")
    monkeypatch.delenv(webhooks.GOOGLE_PUBSUB_AUDIENCE_ENV, raising=False)
    monkeypatch.delenv(webhooks.GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL_ENV, raising=False)
    return {"Authorization": "Bearer synthetic-relay-token"}


def test_google_webhook_fails_closed_and_preserves_explicit_relay(client, monkeypatch, google_relay_auth):
    import subscription_webhooks as webhooks

    events = []

    async def log_event(**payload):
        events.append(payload)
        return {"processed": True}

    monkeypatch.setattr(webhooks, "log_store_notification", log_event)
    endpoint = "/subscription/webhooks/google"
    assert client.post(endpoint, json={}).status_code == 401
    assert client.post(endpoint, headers={"Authorization": "Bearer wrong"}, json={}).status_code == 401
    assert client.post(endpoint, headers=google_relay_auth, json={}).json() == {"ok": True, "duplicate": True}
    assert len(events) == 1

    monkeypatch.delenv(webhooks.GOOGLE_RELAY_BEARER_ENV)
    monkeypatch.setenv(webhooks.GOOGLE_PUBSUB_AUDIENCE_ENV, "https://synthetic.invalid/push")
    assert client.post(endpoint, headers=google_relay_auth, json={}).status_code == 503
    assert len(events) == 1


def test_google_webhook_verifies_oidc_identity_before_recording_event(client, monkeypatch, google_relay_auth):
    import subscription_webhooks as webhooks

    audience = "https://synthetic.invalid/subscription/webhooks/google"
    email = "emlis-push@synthetic.iam.gserviceaccount.com"
    monkeypatch.setenv(webhooks.GOOGLE_PUBSUB_AUDIENCE_ENV, audience)
    monkeypatch.setenv(webhooks.GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL_ENV, email)
    issued = datetime.now(timezone.utc)
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Isolated Google certification fixture")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(issued - timedelta(minutes=1))
        .not_valid_after(issued + timedelta(minutes=10))
        .sign(private_key, hashes.SHA256())
    )
    pem = certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")

    def send_cert_request(url, method="GET", **_kwargs):
        assert url == "https://www.googleapis.com/oauth2/v1/certs"
        assert method == "GET"
        return SimpleNamespace(status=200, data=json.dumps({"fixture-google-key": pem}).encode())

    events = []

    async def log_event(**payload):
        events.append(payload)
        return {"processed": True}

    monkeypatch.setattr(webhooks, "GoogleAuthRequest", lambda: send_cert_request)
    monkeypatch.setattr(webhooks, "log_store_notification", log_event)
    claims = {
        "iss": "https://accounts.google.com", "aud": audience, "sub": "12345",
        "iat": int(issued.timestamp()), "exp": int((issued + timedelta(minutes=1)).timestamp()),
        "email": email, "email_verified": True,
    }
    endpoint = "/subscription/webhooks/google"

    def deliver(changes=None, *, signer=private_key):
        token = jwt.encode({**claims, **(changes or {})}, signer, algorithm="RS256", headers={"kid": "fixture-google-key"})
        return client.post(endpoint, headers={"Authorization": f"Bearer {token}"}, json={"message": {"messageId": "synthetic"}})

    wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert deliver(signer=wrong_key).status_code == 401
    assert deliver({"iss": "https://synthetic.invalid"}).status_code == 401
    assert deliver({"aud": "https://synthetic.invalid/another-subscription"}).status_code == 401
    assert deliver({"email": "unrelated@synthetic.iam.gserviceaccount.com"}).status_code == 401
    assert deliver({"email_verified": False}).status_code == 401
    assert deliver({"iat": claims["iat"] - 240, "exp": claims["iat"] - 120}).status_code == 401
    assert events == []

    assert deliver().json() == {"ok": True, "duplicate": True}
    assert client.post(endpoint, headers=google_relay_auth, json={}).status_code == 200
    assert len(events) == 2


def test_apple_webhook_verifies_chain_and_app_before_recording_event(client, monkeypatch):
    from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier
    import subscription_webhooks as webhooks
    import subscription_webhooks_apple as apple

    issued = datetime.now(timezone.utc)
    app_id = 1234567890
    bundle_id = "synthetic.app"
    monkeypatch.setenv(apple.APPLE_NOTIFICATION_APP_ID_ENV, str(app_id))
    monkeypatch.setenv("COCOLON_IAP_APPLE_BUNDLE_ID", bundle_id)
    monkeypatch.setenv("COCOLON_IAP_APPLE_TRY_SANDBOX", "true")

    def create_cert(label, *, issuer=None, cert_authority=False, policy_oid=None):
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, label)])
        ca_cert, ca_key = issuer if issuer else (None, key)
        builder = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(ca_cert.subject if ca_cert else subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(issued - timedelta(minutes=1))
            .not_valid_after(issued + timedelta(hours=1))
            .add_extension(x509.BasicConstraints(ca=cert_authority, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=not cert_authority, content_commitment=False, key_encipherment=False,
                    data_encipherment=False, key_agreement=False, key_cert_sign=cert_authority,
                    crl_sign=cert_authority, encipher_only=False, decipher_only=False,
                ),
                critical=True,
            )
        )
        if policy_oid:
            builder = builder.add_extension(
                x509.UnrecognizedExtension(x509.ObjectIdentifier(policy_oid), b"\x05\x00"),
                critical=False,
            )
        return builder.sign(ca_key, hashes.SHA256()), key

    root = create_cert("Isolated root", cert_authority=True)
    intermediate = create_cert(
        "Isolated intermediate", issuer=root, cert_authority=True, policy_oid="1.2.840.113635.100.6.2.1",
    )
    leaf = create_cert("Isolated App Store signing", issuer=intermediate, policy_oid="1.2.840.113635.100.6.11.1")
    chain = [
        b64encode(cert.public_bytes(serialization.Encoding.DER)).decode("ascii")
        for cert, _ in (leaf, intermediate, root)
    ]
    authorized_root = root[0].public_bytes(serialization.Encoding.DER)

    def sign(fields):
        properties = {"signedDate": int(issued.timestamp() * 1000), **fields}
        return jwt.encode(properties, leaf[1], algorithm="ES256", headers={"x5c": chain})

    default_verifier = apple._get_signed_data_verifier
    assert len(apple._apple_trust_roots()) == 3
    tested_product = "cocolon_plus_monthly"
    events = []

    async def log_event(**payload):
        events.append(payload)
        return {"processed": True}

    def deliver(environment="Production", **override_data):
        tx = sign({
            "transactionId": "test-transaction-id", "bundleId": bundle_id,
            "environment": environment, "productId": tested_product,
        })
        renewal = sign({"environment": environment, "originalTransactionId": "test-transaction-id"})
        notice = sign({
            "notificationType": "DID_RENEW", "notificationUUID": f"isolated-event-{environment}",
            "data": {
                "environment": environment, "appAppleId": app_id if environment == "Production" else None,
                "bundleId": bundle_id, "signedTransactionInfo": tx, "signedRenewalInfo": renewal,
                **override_data,
            },
        })
        return client.post("/subscription/webhooks/apple", json={"signedPayload": notice})

    monkeypatch.setattr(webhooks, "log_store_notification", log_event)
    assert client.post("/subscription/webhooks/apple", json={}).status_code == 401
    assert deliver().status_code == 401  # The shipped Apple anchors reject the isolated root.
    assert events == []

    monkeypatch.setattr(
        apple, "_get_signed_data_verifier",
        lambda environment, bundle_id, app_id: SignedDataVerifier([authorized_root], False, environment, bundle_id, app_id),
    )
    assert deliver(appAppleId=1234567891).status_code == 401
    assert deliver(bundleId="another.synthetic.app").status_code == 401
    assert deliver(signedTransactionInfo="invalid-signature").status_code == 401
    assert deliver(signedRenewalInfo=sign({"environment": "Sandbox"})).status_code == 401
    assert events == []

    assert deliver().json() == {"ok": True, "duplicate": True}
    assert deliver("Sandbox").json() == {"ok": True, "duplicate": True}
    assert [event["event_id"] for event in events] == ["isolated-event-Production", "isolated-event-Sandbox"]
    assert all(event["payload"]["transaction_info"]["productId"] == tested_product for event in events)

    monkeypatch.setenv("COCOLON_IAP_APPLE_TRY_SANDBOX", "false")
    assert deliver("Sandbox").status_code == 401
    monkeypatch.setenv(apple.APPLE_NOTIFICATION_APP_ID_ENV, "invalid")
    assert deliver().status_code == 503
    assert len(events) == 2
    default_verifier.cache_clear()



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
    client, monkeypatch, store, failure_stage, google_relay_auth,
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
        monkeypatch.setattr(webhooks, "decode_verified_apple_notification", lambda _: (
            "synthetic-notification", "did_renew", {}, {"transactionId": purchase.transaction_id}, {},
        ))
    else:
        monkeypatch.setattr(webhooks, "_decode_google_pubsub_message", lambda _: (
            "synthetic-notification", "subscriptionNotification",
            {"subscriptionNotification": {"purchaseToken": purchase.purchase_token}},
        ))

    endpoint = f"/subscription/webhooks/{provider}"
    headers = google_relay_auth if store == "android" else {}
    failed = client.post(endpoint, headers=headers, json={})
    assert failed.status_code == 503
    assert event["processed"] is False
    assert event["error_message"] == (
        ("ios" if store == "ios" else "google") + "_verification_not_configured"
        if failure_stage == "configuration" else "processing_failed"
    )

    failed_delivery = False
    replay = client.post(endpoint, headers=headers, json={})
    assert replay.status_code == 200
    assert replay.json() == {"ok": True, "processed": True}
    assert event == {"id": 19, "processed": True, "error_message": None}
    assert attempts["verification"] == (1 if failure_stage == "configuration" else 2)
    assert attempts["projection"] == (2 if failure_stage in {"projection", "stale_observation"} else 1)

    duplicate = client.post(endpoint, headers=headers, json={})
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


@pytest.mark.parametrize(("product_type", "store_status"), [(1, "expired"), (1, "active"), (2, None)])
def test_google_voided_purchase_reconciles_only_a_subscription(
    client, monkeypatch, google_relay_auth, product_type, store_status,
):
    import subscription_webhooks as webhooks
    from subscription_projection import VerifiedPurchase
    from subscription_verifier_android import AndroidVerificationInactive

    events = []
    projected = []
    verified = VerifiedPurchase(
        store="android", product_id="emlis", plan_code="plus", status=store_status or "active",
        verification_status="expired" if store_status == "expired" else "verified",
        store_ref="synthetic-purchase", purchase_token="synthetic-purchase",
        expires_at="2099-01-01T00:00:00+00:00" if store_status == "active" else None,
    )

    async def log_event(**event):
        events.append(event)
        return {"id": 19, "processed": False}

    async def verify(*, purchase_token, product_id):
        assert purchase_token == "synthetic-purchase"
        assert product_id is None  # Voided RTDN has no subscription ID.
        assert store_status is not None
        if store_status == "expired":
            raise AndroidVerificationInactive("subscription_inactive", "Expired", verified)
        return verified  # An older voided order must not revoke a subsequent renewal.

    async def resolve_owner(**kwargs):
        return "synthetic-owner"

    async def project(**args):
        projected.append(args)

    async def mark_event(event_id, *, processed, error_message=None):
        assert event_id == 19
        assert processed is True
        assert error_message == (None if product_type == 1 else "no_purchase_token")

    monkeypatch.setattr(webhooks, "log_store_notification", log_event)
    monkeypatch.setattr(webhooks, "is_android_verification_configured", lambda: True)
    monkeypatch.setattr(webhooks, "verify_android_subscription", verify)
    monkeypatch.setattr(webhooks, "resolve_user_id_for_purchase", resolve_owner)
    monkeypatch.setattr(webhooks, "persist_verified_purchase", project)
    monkeypatch.setattr(webhooks, "mark_store_notification_processed", mark_event)

    decoded = {
        "version": "1.0",
        "packageName": "synthetic.mobile",
        "eventTimeMillis": "1503349566168",
        "voidedPurchaseNotification": {
            "purchaseToken": "synthetic-purchase", "orderId": "GPA.0000-0000-0000-00000..0",
            "productType": product_type, "refundType": 1,
        },
    }
    response = client.post("/subscription/webhooks/google", headers=google_relay_auth, json={
        "message": {"messageId": "voided-event", "data": b64encode(json.dumps(decoded).encode()).decode()},
    })
    assert response.status_code == 200
    assert response.json() == {"ok": True, "processed" if product_type == 1 else "logged_only": True}
    assert events == [{"store": "android", "event_id": "voided-event", "event_type": "voidedPurchaseNotification", "payload": decoded}]
    assert projected == ([{"user_id": "synthetic-owner", "verified_purchase": verified}] if product_type == 1 else [])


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

    async def get_status(_, *, sandbox_only):
        assert not sandbox_only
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


@pytest.mark.parametrize("transaction_id", ["target-original", "target-latest", "target-previous", "unrelated"])
@pytest.mark.parametrize("sandbox_only", [False, True])
def test_apple_status_only_projects_the_requested_subscription_lineage(monkeypatch, verification_clock, transaction_id, sandbox_only):
    import subscription_verifier_ios as verifier
    import subscription_webhooks_apple as apple

    payloads = {
        "target": {
            "transactionId": "target-latest", "originalTransactionId": "target-original",
            "productId": "cocolon_plus_monthly", "bundleId": "synthetic.mobile",
            "appAccountToken": "target-user", "expiresDate": 1800000000000,
        },
        "other": {
            "transactionId": "other-latest", "originalTransactionId": "other-original",
            "productId": "another-product", "bundleId": "synthetic.mobile",
            "appAccountToken": "other-user", "expiresDate": 1900000000000,
        },
        "prior": {"transactionId": "target-previous", "originalTransactionId": "target-original", "bundleId": "synthetic.mobile"},
        "renewal": {},
    }
    if sandbox_only:
        for key in ("target", "other", "prior"):
            payloads[key]["environment"] = "Sandbox"
    requests = []
    signatures = []
    base = verifier._APPLE_SANDBOX_BASE_URL if sandbox_only else verifier._APPLE_PRODUCTION_BASE_URL

    async def apple_get(path, *, sandbox_only):
        requests.append((path, sandbox_only))
        if path == "/inApps/v1/transactions/target-previous":
            return {"signedTransactionInfo": "prior", "_apple_base_url": base}
        if path == "/inApps/v1/transactions/unrelated":
            return {"signedTransactionInfo": "other", "_apple_base_url": base}
        assert path == f"/inApps/v1/subscriptions/{transaction_id}"
        return {"_apple_base_url": base, "data": [
            {"subscriptionGroupIdentifier": "target-group", "lastTransactions": [{
                "originalTransactionId": "target-original", "status": 5,
                "signedTransactionInfo": "target", "signedRenewalInfo": "renewal",
            }]},
            {"subscriptionGroupIdentifier": "other-group", "lastTransactions": [{
                "originalTransactionId": "other-original", "status": 1,
                "signedTransactionInfo": "other", "signedRenewalInfo": "renewal",
            }]},
        ]}

    async def resolve_plan(store, product_id):
        assert (store, product_id) == ("ios", "cocolon_plus_monthly")
        return "plus"

    monkeypatch.setattr(verifier, "_apple_get", apple_get)
    monkeypatch.setattr(verifier, "decode_apple_jws_payload", lambda token: payloads.get(token, {}))
    monkeypatch.setattr(verifier, "_apple_bundle_id", lambda: "synthetic.mobile")
    monkeypatch.setattr(verifier, "resolve_plan_code_by_product_id", resolve_plan)
    monkeypatch.setattr(apple, "verify_apple_sandbox_transaction_signature", lambda **data: signatures.append(data))
    operation = verifier.verify_ios_subscription(transaction_id=transaction_id, sandbox_only=sandbox_only)

    if transaction_id == "unrelated":
        with pytest.raises(verifier.IOSVerificationError, match="does not identify"):
            asyncio.run(operation)
    else:
        with pytest.raises(verifier.IOSVerificationInactive) as revoked:
            asyncio.run(operation)
        purchase = revoked.value.verified_purchase
        assert (purchase.status, purchase.original_transaction_id, purchase.app_user_id_hint) == (
            "revoked", "target-original", "target-user",
        )
        assert purchase.is_test_purchase is sandbox_only
    assert requests == [(f"/inApps/v1/subscriptions/{transaction_id}", sandbox_only)] + (
        [(f"/inApps/v1/transactions/{transaction_id}", sandbox_only)]
        if transaction_id in {"target-previous", "unrelated"} else []
    )
    expected_signatures = [] if not sandbox_only or transaction_id == "unrelated" else (
        ["prior", "target"] if transaction_id == "target-previous" else ["target"]
    )
    assert [proof["signed_tx"] for proof in signatures] == expected_signatures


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
def test_history_observes_a_purchase_change_written_by_another_process(client, monkeypatch, method, google_relay_auth):
    import api_emotion_history_search as history
    import subscription_projection as projection
    import subscription_store as store
    import subscription_webhooks as webhooks

    owner = "synthetic-owner"
    auth = {"Authorization": "Bearer synthetic-token"}
    now = datetime.now(timezone.utc)
    old_record = {"id": "retained-owner-record", "created_at": (now - timedelta(days=100)).isoformat()}
    recent_record = {"id": "owner-recent-record", "created_at": now.isoformat()}
    tier_reads = []
    history_reads = []
    canonical_tier = "plus"
    event_stage = "revoked"
    event_number = 0
    async def read_tier(name, payload, **_kwargs):
        assert name == "subscription_effective_tier"
        assert payload == {"p_user_id": owner}
        tier_reads.append(owner)
        tier = "free" if event_stage == "elapsed" else canonical_tier
        return httpx.Response(200, json=tier, request=httpx.Request("POST", "https://example.invalid"))

    async def resolve_owner(token):
        assert token == "synthetic-token"
        return owner

    async def read_history(*, params):
        assert ("user_id", f"eq.{owner}") in params
        history_reads.append(params)
        assert not any(name == "created_at" for name, _ in params)
        return httpx.Response(200, json=[recent_record, old_record])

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

    monkeypatch.setattr(store, "sb_post_rpc", read_tier)
    monkeypatch.setattr(history, "_resolve_user_id_from_token", resolve_owner)
    monkeypatch.setattr(history, "_sb_get_emotions", read_history)
    monkeypatch.setattr(webhooks, "is_android_verification_configured", lambda: True)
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
        tier_reads.clear()
        history_reads.clear()
        request_args = {"json": {"query": None}} if method == "POST" else {}
        response = client.request(method, "/emotion/history/search", headers=auth, **request_args)
        assert tier_reads == [owner]
        assert len(history_reads) == 1
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["meta"]["applied"]["subscription_tier"] == tier
        assert [item["id"] for item in body["items"]] == records

    def deliver(stage):
        nonlocal event_number, event_stage
        event_number += 1
        event_stage = stage
        response = client.post("/subscription/webhooks/google", headers=google_relay_auth, json={})
        assert response.status_code == 200 and response.json()["processed"]

    read("plus", [recent_record["id"], old_record["id"]])
    deliver("revoked")
    read("free", [recent_record["id"], old_record["id"]])
    deliver("active")
    read("plus", [recent_record["id"], old_record["id"]])
    event_stage = "elapsed"
    read("free", [recent_record["id"], old_record["id"]])
