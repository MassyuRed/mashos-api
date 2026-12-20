"""Synthetic checkout and signed notifications through the Tokyo API source.

Run this file alone with EMLIS_PAYMENT_REPO pointing to a local git checkout
containing RELEASE. Use the same isolated PostgreSQL options as test_claim_race.
The SQL path runs on a disposable cluster, never a provided database URL.
External providers and store proof acceptance are simulated.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import os
from contextlib import contextmanager
from pathlib import Path
import socket
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import httpx
import pytest

from ops.cloud_run.release.build import SOURCE, build
from ops.cloud_run.tests.test_claim_race import sessions  # noqa: F401


RELEASE = "f88336d171bd1159212b7fc63e7c63c256d228b2"
ORIGIN = "https://api.invalid"
GOOGLE = "/subscription/webhooks/google"
WEBHOOK = "/subscription/web/webhook"
SENDER = "publisher@example.invalid"


@pytest.fixture(scope="module")
def release(tmp_path_factory):
    checkout = os.getenv("EMLIS_PAYMENT_REPO")
    if not checkout:
        pytest.skip("Set EMLIS_PAYMENT_REPO to a local runtime git checkout")
    repo = Path(checkout).resolve(strict=True)
    package = tmp_path_factory.mktemp("payments") / "api"
    build("api", RELEASE, package, repo)
    return package, lambda name: SOURCE["git"](repo, "show", RELEASE + ":" + name).decode()


@contextmanager
def isolate_package(package):
    # Native extensions retain their Python class identities. Only remove imports
    # from this release and preserve the process-wide third-party modules.
    try:
        yield
    finally:
        for name, module in tuple(sys.modules.items()):
            source = getattr(module, "__file__", None)
            if source and Path(source).is_relative_to(package):
                sys.modules.pop(name, None)


@pytest.fixture
def api(release, monkeypatch):
    package, _ = release
    attempts = []

    def deny(*args, **kwargs):
        attempts.append("outbound")
        raise AssertionError("No external connections in payment tests")

    for attribute in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, attribute, deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)
    env = dict(
        HOME="/nonexistent", PYTHON_DOTENV_DISABLED="1", PORT="8080",
        SUPABASE_URL="https://storage.invalid", SUPABASE_SERVICE_ROLE_KEY="fixture",
        COCOLON_EMLIS_THREAD_MODE="active", COCOLON_EMLIS_THREAD_RELEASE_APPROVED="true",
        ACTIVE_USERS_MIDDLEWARE_ENABLED="false", MYMODEL_CORS_ORIGINS="https://web.invalid",
        COCOLON_IAP_PUBLIC_API_BASE_URL=ORIGIN, COCOLON_IAP_GOOGLE_PUBSUB_AUDIENCE=ORIGIN + GOOGLE,
        COCOLON_IAP_GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL=SENDER,
        COCOLON_IAP_APPLE_APP_ID="12345", COCOLON_IAP_APPLE_BUNDLE_ID="invalid.example",
        COCOLON_IAP_APPLE_TRY_SANDBOX="true", EMLIS_STRIPE_ENABLED="true",
        EMLIS_STRIPE_CHECKOUT_ENABLED="false", EMLIS_STRIPE_PREMIUM_CHECKOUT_ENABLED="false",
        EMLIS_STRIPE_ACCOUNT_DELETE_GUARD="true", EMLIS_STRIPE_MODE="live",
        EMLIS_STRIPE_SECRET_KEY="sk_live_fixture", EMLIS_STRIPE_WEBHOOK_SECRET="whsec_fixture",
        EMLIS_STRIPE_PORTAL_CONFIGURATION_ID="bpc_fixture", EMLIS_STRIPE_WEB_ORIGIN="https://web.invalid",
        EMLIS_STRIPE_PLUS_PRICE_ID="price_plus", EMLIS_STRIPE_PREMIUM_PRICE_ID="price_premium",
    )
    monkeypatch.chdir(package)
    monkeypatch.syspath_prepend(str(package))
    with patch.dict(os.environ, env, clear=True), isolate_package(package):
        from launch import configured
        from start_api import build_app

        assert configured("api", os.environ)
        app = build_app()
        import api_stripe_web as stripe
        import subscription_webhooks as stores

        for module in (stripe, stores):
            assert Path(module.__file__).resolve().is_relative_to(package)
        yield SimpleNamespace(stripe=stripe, stores=stores, client=httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN, trust_env=False))
        assert not attempts


def signed(body, secret=b"whsec_fixture", offset=0):
    t = str(int(time.time()) + offset)
    digest = hmac.new(secret, t.encode() + b"." + body, hashlib.sha256).hexdigest()
    return {"Stripe-Signature": f"t={t},v1={digest}", "Content-Type": "application/json"}


def test_closed_sales_and_invalid_notifications(api, monkeypatch):
    blocked = AsyncMock(side_effect=AssertionError("Unexpected provider or DB call"))
    monkeypatch.setattr(api.stripe, "_require_user_id", AsyncMock(return_value=str(uuid4())))
    monkeypatch.setattr(api.stripe, "get_async_client", blocked)
    monkeypatch.setattr(api.stripe, "sb_post_rpc", blocked)
    monkeypatch.setattr(api.stores, "log_store_notification", blocked)

    import jwt
    from cryptography.hazmat.primitives.asymmetric import ec
    unrelated_key = ec.generate_private_key(ec.SECP256R1())

    async def check():
        async with api.client as client:
            for plan in ("plus", "premium"):
                response = await client.post("/subscription/web/checkout", json={"plan_code": plan},
                                             headers={"Origin": "https://web.invalid", "Authorization": "Bearer fake"})
                assert response.status_code == 503 and "billing_checkout_unavailable" in response.text
            data = b'{"livemode":true,"id":"evt_fixture","type":"customer.subscription.updated","data":{"object":{"id":"sub_x"}}}'
            for headers in ({}, signed(data + b" "), signed(data, b"whsec_old"), signed(data, offset=-310)):
                response = await client.post(WEBHOOK, content=data, headers=headers)
                assert response.status_code == 400 and "billing_signature_invalid" in response.text
            sandbox = data.replace(b"true", b"false")
            assert (await client.post(WEBHOOK, content=sandbox, headers=signed(sandbox))).status_code == 400
            unauthenticated = await client.post(GOOGLE, json={})
            assert unauthenticated.status_code == 401
            assert unauthenticated.json().get("detail") == "Unauthorized webhook"
            for suffix, env in (("apple", "Production"), ("apple/sandbox", "Sandbox")):
                envelope = jwt.encode({"data": {"environment": env}}, unrelated_key, algorithm="ES256")
                for payload in ("not.a.signature", envelope):
                    response = await client.post("/subscription/webhooks/" + suffix, json={"signedPayload": payload})
                    assert response.status_code == 401
            monkeypatch.setenv("EMLIS_STRIPE_ENABLED", "false")
            assert (await client.post(WEBHOOK, content=data, headers=signed(data))).status_code == 503
        blocked.assert_not_awaited()

    asyncio.run(check())


def test_store_retries_and_sender(api, monkeypatch):
    stores = api.stores
    seen = {}

    async def log(*, store, event_id, **kwargs):
        key = (store, event_id)
        return {"id": key, "processed": seen.get(key, False)}

    async def mark(key, *, processed, **kwargs):
        seen[key] = processed

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    # Exercise the deployed Google verifier with a one-test signing key.
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()
    certificates = json.dumps({"temporary": public}).encode()
    monkeypatch.setattr(stores, "GoogleAuthRequest", lambda: lambda url, method:
                        SimpleNamespace(status=200, data=certificates))

    def token(**overrides):
        now = int(time.time())
        claims = {"iat": now, "exp": now + 120, "iss": "https://accounts.google.com",
                  "aud": ORIGIN + GOOGLE, "email": SENDER, "email_verified": True, **overrides}
        return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "temporary"})

    delivered = AsyncMock()
    receipt = SimpleNamespace(purchase_token="purchase", transaction_id="tx", original_transaction_id="tx",
                              app_user_id_hint=None, needs_acknowledge=False, is_test_purchase=True)
    monkeypatch.setattr(stores, "log_store_notification", log)
    monkeypatch.setattr(stores, "mark_store_notification_processed", mark)
    monkeypatch.setattr(stores, "persist_verified_purchase", delivered)
    monkeypatch.setattr(stores, "resolve_user_id_for_purchase", AsyncMock(return_value=str(uuid4())))
    monkeypatch.setattr(stores, "is_android_verification_configured", lambda: True)
    monkeypatch.setattr(stores, "is_ios_verification_configured", lambda: True)
    monkeypatch.setattr(stores, "verify_android_subscription", AsyncMock(side_effect=[RuntimeError(), receipt]))
    monkeypatch.setattr(stores, "verify_ios_subscription", AsyncMock(return_value=receipt))

    def apple(payload):
        return ("ios-synthetic", "DID_RENEW", {"data": {"environment": payload["env"]}},
                {"transactionId": "tx", "productId": "plus"}, {})

    monkeypatch.setattr(stores, "decode_verified_apple_notification", apple)

    async def check():
        async with api.client as client:
            raw = json.dumps({"subscriptionNotification": {"purchaseToken": "purchase",
                                                            "subscriptionId": "plus"}}).encode()
            data = {"message": {"messageId": "google-synthetic", "data": base64.b64encode(raw).decode()}}
            for rejected in (token(aud="https://old.invalid" + GOOGLE), token(email="other@example.invalid"),
                             token(email_verified=False), token(iss="https://other.invalid"), token()[:-8] + "abcd"):
                response = await client.post(GOOGLE, json=data, headers={"Authorization": "Bearer " + rejected})
                assert response.status_code == 401 and not seen
            headers = {"Authorization": "Bearer " + token()}
            assert (await client.post(GOOGLE, json=data, headers=headers)).status_code == 503
            delivered.assert_not_awaited()
            path = "/subscription/webhooks/apple/sandbox"
            assert (await client.post(path, json={"env": "Production"})).status_code == 401
            for endpoint, args in ((GOOGLE, dict(json=data, headers=headers)), (path, dict(json={"env": "Sandbox"}))):
                for expected in ("processed", "duplicate"):
                    response = await client.post(endpoint, **args)
                    assert response.status_code == 200 and response.json() == {"ok": True, expected: True}
            assert delivered.await_count == 2

    asyncio.run(check())


def subscription_database(sessions, read):
    """Reuse the existing billing fixture and the production subscription migrations."""
    db = sessions.admin
    db.execute("alter role service_role rename to unused_fixture_role")
    base = read("ai/tests/subscription_reconcile_postgres.cjs").split("const financeFixture = `", 1)[1].split("`;", 1)[0]
    db.execute(base)
    for filename in ("20261130150000_reconcile_store_subscription.sql",
                     "20261210193600_emlis_stripe_web_plus.sql",
                     "20261212133000_emlis_stripe_web_plan_entitlements.sql",
                     "20261213062000_emlis_stripe_require_paid_period.sql"):
        db.execute(read("supabase/migrations/" + filename))
    tier = read("supabase/migrations/20261205113000_subscription_effective_tier.sql")
    db.execute(tier.split("create or replace function public.deep_insight_has_paid_plan", 1)[0] + "commit;")
    service = sessions.workers[0]
    service.execute("set role service_role")
    return db, service


@pytest.mark.parametrize("plan, amount", [("plus", 680), ("premium", 1480)])
def test_webhook_reconciliation_after_cutover(release, sessions, api, monkeypatch, plan, amount):
    from psycopg import sql
    import active_users_store

    db, service = subscription_database(sessions, release[1])
    owner = uuid4()
    db.execute("insert into auth.users values (%s)", [owner])
    db.execute("insert into public.profiles values (%s,'free')", [owner])
    price = "price_" + plan
    reserved = service.execute("select public.emlis_stripe_checkout_reserve(%s,true,%s,%s,%s)",
                               [owner, price, "https://web.invalid", plan]).fetchone()[0]
    assert reserved["status"] == "ok"
    assert service.execute("select public.emlis_stripe_bind_customer(%s,true,'cus_fake')",
                           [owner]).fetchone()[0]["status"] == "ok"
    end = int(time.time()) + 3600
    invoice = {"customer": "cus_fake", "status": "open", "currency": "jpy", "amount_paid": 0,
               "lines": {"data": [{"parent": {"subscription_item_details":
                         {"subscription_item": "si_fake", "proration": False}},
                         "pricing": {"price_details": {"price": price}}, "period": {"end": end}}]}}
    current = {
        "id": "sub_fake", "customer": "cus_fake", "livemode": True, "status": "active",
        "collection_method": "charge_automatically", "latest_invoice": invoice,
        "metadata": {"emlis_owner": str(owner), "emlis_product": plan,
                     "emlis_price_id": price, "emlis_checkout_key": reserved["key"]},
        "items": {"data": [{"price": price, "quantity": 1, "id": "si_fake", "current_period_end": end}]},
    }
    lose_reply = False

    async def rpc(name, payload, **kwargs):
        nonlocal lose_reply
        assert name in {"emlis_stripe_apply_subscription", "subscription_verification_started_at"}
        args = sql.SQL(",").join(sql.SQL("{} => %s").format(sql.Identifier(key)) for key in payload)
        call = sql.SQL("select public.{}({})").format(sql.Identifier(name), args)
        outcome = service.execute(call, tuple(payload.values())).fetchone()[0]
        if name == "subscription_verification_started_at":
            outcome = outcome.isoformat()
        elif lose_reply:
            lose_reply = False
            raise httpx.ReadTimeout("Simulated disconnect after payment commit")
        return httpx.Response(200, json=outcome, request=httpx.Request("POST", "https://storage.invalid"))

    def provider(request):
        assert request.method == "GET" and request.url.path == "/v1/subscriptions/sub_fake"
        assert request.url.params.get("expand[]") == "latest_invoice"
        return httpx.Response(200, json=current)

    def state():
        return service.execute("""
            select subscription_tier, public.subscription_effective_tier(p.id), status, auto_renew
            from public.profiles p join public.subscription_entitlements e on e.user_id=p.id
            where p.id=%s and e.store='stripe'""", [owner]).fetchall()

    async def notify(key, kind, expected="ok", status=200):
        obj = {"id": "sub_fake"}
        if kind.startswith("invoice."):
            obj = {"parent": {"subscription_details": {"subscription": "sub_fake"}}}
        if kind.startswith("checkout.session."):
            obj = {"mode": "subscription", "subscription": "sub_fake"}
        if kind == "charge.refunded":
            obj = {"id": "ch_fake", "refunded": True, "amount_refunded": amount}
        body = json.dumps({"type": kind, "livemode": True, "id": "evt_" + key, "data": {"object": obj}},
                          indent=2).encode()
        response = await api.client.post(WEBHOOK, content=body, headers=signed(body))
        assert response.status_code == status
        if status == 200:
            assert response.json() == {"status": expected}

    async def check():
        nonlocal lose_reply
        async with api.client, httpx.AsyncClient(transport=httpx.MockTransport(provider), trust_env=False) as fake:
            monkeypatch.setattr(active_users_store, "touch_active_user", AsyncMock())
            monkeypatch.setattr(api.stripe, "sb_post_rpc", rpc)
            monkeypatch.setattr(api.stripe, "get_async_client", AsyncMock(return_value=fake))
            await notify("unpaid", "invoice.payment_failed")
            assert state() == [("free", "free", "pending", False)]
            invoice.update(status="paid", amount_paid=amount)
            lose_reply = True
            await notify("paid", "invoice.paid", status=503)
            assert state() == [(plan, plan, "active", True)]
            await notify("paid", "invoice.paid", "duplicate")
            # Simulate every registered event arriving after an active
            # subscription was confirmed. Even stale events must re-read
            # the current state, and replay must not grant a second period.
            expected_types = {
                "customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted",
                "customer.subscription.paused", "customer.subscription.resumed",
                "invoice.paid", "invoice.payment_failed", "invoice.payment_action_required", "invoice.voided",
                "checkout.session.completed", "checkout.session.async_payment_succeeded"
            }
            # Live Workbench destination checked 2026-12-18 (JST). This is a
            # snapshot, not a query against live Stripe during the test.
            assert api.stripe.STRIPE_VERSION == "2026-11-18.endive"
            assert expected_types == (api.stripe.CHECKOUT_EVENTS|api.stripe.INVOICE_EVENTS|api.stripe.SUBSCRIPTION_EVENTS)
            for index, kind in enumerate(sorted(expected_types)):
                key = "trial" + str(index)
                await notify(key, kind)
                await notify(key, kind, "duplicate")
                assert state() == [(plan, plan, "active", True)]
            await notify("late", "invoice.payment_failed")
            assert state() == [(plan, plan, "active", True)]
            # Existing policy gap: a standalone refund is acknowledged, not reconciled.
            await notify("refund", "charge.refunded", "ignored")
            assert state() == [(plan, plan, "active", True)]
            current.update(cancel_at_period_end=True)
            await notify("cancel", "customer.subscription.updated")
            assert state() == [(plan, plan, "cancelled", False)]
            current.update(status="canceled")
            await notify("ended", "customer.subscription.deleted")
            await notify("oldpaid", "invoice.paid")
            assert state() == [("free", "free", "revoked", False)]
            ids = db.execute("select event_id from public.emlis_stripe_webhook_events order by 1").fetchall()
            baseline = ["cancel", "ended", "late", "oldpaid", "paid", "unpaid"]
            replayed = ["trial" + str(i) for i in range(len(expected_types))]
            assert ids == [("evt_" + key,) for key in sorted(baseline + replayed)]

    asyncio.run(check())


@pytest.mark.parametrize("env,path", [
    ("Production", "/subscription/webhooks/apple"),
    ("Sandbox", "/subscription/webhooks/apple/sandbox"),
])
def test_apple_renewal_change_transient_retry_after_switch(api, monkeypatch, env, path):
    # Simulate only provider verification and persistence. Check the release's
    # HTTP response, failure marker, retry of the same event and duplicate guard.
    stores = api.stores
    seen, changes = {}, []
    receipt = SimpleNamespace(transaction_id="tx", original_transaction_id="original",
                              app_user_id_hint=None, is_test_purchase=env == "Sandbox")
    async def log(*, store, event_id, **kwargs):
        assert (store, event_id) == ("ios", "event")
        return {"id": "event", "processed": seen.get(event_id, False)}

    async def mark(key, *, processed, error_message=None):
        changes.append((processed, error_message))
        seen[key] = processed

    payload = ("event", "DID_CHANGE_RENEWAL_STATUS.AUTO_RENEW_DISABLED",
               {"data": {"environment": env}, "version": "2.0"},
               {"originalTransactionId": "original", "productId": "plus"}, {})
    monkeypatch.setattr(stores, "decode_verified_apple_notification", lambda _: payload)
    monkeypatch.setattr(stores, "log_store_notification", log)
    monkeypatch.setattr(stores, "mark_store_notification_processed", mark)
    monkeypatch.setattr(stores, "is_ios_verification_configured", lambda: True)
    verify = AsyncMock(side_effect=[TimeoutError(), receipt])
    monkeypatch.setattr(stores, "verify_ios_subscription", verify)
    monkeypatch.setattr(stores, "resolve_user_id_for_purchase", AsyncMock(return_value=str(uuid4())))
    persist = AsyncMock()
    monkeypatch.setattr(stores, "persist_verified_purchase", persist)

    async def check():
        async with api.client as client:
            body = {"signedPayload": "synthetic"}
            assert (await client.post(path, json=body)).status_code == 503
            assert changes == [(False, "processing_failed")]
            persist.assert_not_awaited()
            for outcome in ("processed", "duplicate"):
                result = await client.post(path, json=body)
                assert result.status_code == 200 and result.json() == {"ok": True, outcome: True}
            assert changes == [(False, "processing_failed"), (True, None)]
            assert verify.await_count == 2
            persist.assert_awaited_once()
    asyncio.run(check())


def test_apple_delivery_counts_do_not_clear_old_failures(sessions):
    db = sessions.admin
    db.execute("create table public.store_notification_log (store text, processed boolean, payload jsonb)")
    query = (Path(__file__).resolve().parents[1] / "live/apple_delivery.sql").read_text()
    assert db.execute(query).fetchall() == [(env, 0, 0, 0, 0) for env in ("Production", "Sandbox", "Unclassified")]

    def add(env, done, kind, tick, series="same", store="ios"):
        data = {"outer": {"data": {"environment": env}, "version": "2.0",
                          "notificationType": kind, "signedDate": tick},
                "transaction_info": {"originalTransactionId": series}}
        db.execute("insert into public.store_notification_log values (%s,%s,%s::jsonb)",
                   (store, done, json.dumps(data)))

    add("Sandbox", False, "DID_CHANGE_RENEWAL_STATUS", 3)
    add("Production", True, "EXPIRED", 4)
    add("Sandbox", True, "EXPIRED", 4, "other")
    add("Sandbox", True, "EXPIRED", 2)
    add("Sandbox", True, "EXPIRED", 4, store="android")
    add("Sandbox", False, "EXPIRED", 4)
    add(None, None, "TEST", "invalid")
    assert db.execute(query).fetchall() == [
        ("Production", 1, 1, 0, 0), ("Sandbox", 4, 4, 2, 0), ("Unclassified", 1, 1, 1, 0)]
    add("Sandbox", True, "EXPIRED", 5)
    add("Sandbox", True, "EXPIRED", 6)
    assert db.execute(query).fetchall()[1] == ("Sandbox", 6, 6, 2, 1)


def test_cutover_receipts_separate_old_tests_and_live(sessions):
    db = sessions.admin
    db.execute("create table public.store_notification_log (store text, processed boolean, "
               "payload jsonb, received_at timestamptz default '2026-12-20 01:46:00Z')")
    db.execute("create table public.emlis_stripe_webhook_events (livemode boolean, processed_at timestamptz)")
    query = (Path(__file__).resolve().parents[1] / "live/cutover_receipts.sql").read_text()
    assert len(db.execute(query).fetchall()) == 5
    db.execute("""insert into public.store_notification_log (store, processed, payload) values
        ('ios',true,'{"outer":{"data":{"environment":"Sandbox"},"version":"2.0","notificationType":"TEST"}}'),
        ('ios',false,'{"outer":{"summary":{"environment":"Production"},"version":"2.0"}}'),
        ('ios',null,'{}'), ('android',true,'{"testNotification":{}}'), ('android',true,'{}');
        insert into public.store_notification_log values ('ios',false,'{}','2026-12-20 10:45:59+09');
        insert into public.emlis_stripe_webhook_events values
          (true,'2026-12-20 10:45:59+09'), (false,'2026-12-20 10:47:00+09'),
          (true,'2026-12-20 10:47:00+09')""")
    assert db.execute(query).fetchall() == [
        ("Apple Production", 1, 0, 1, 0, 1), ("Apple Sandbox", 1, 1, 0, 1, 1),
        ("Apple Unclassified", 1, 0, 1, 0, 0), ("Google Play", 2, 2, 0, 1, 0),
        ("Stripe Live", 1, 1, 0, 0, 0)]
    db.execute("create role authenticated; alter table public.store_notification_log enable row level security; "
               "grant select on public.store_notification_log,public.emlis_stripe_webhook_events to authenticated")
    with db.transaction():
        db.execute("set local role authenticated")
        assert db.execute(query).fetchall() == []
