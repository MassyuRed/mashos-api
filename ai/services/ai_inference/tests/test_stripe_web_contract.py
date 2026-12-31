import hashlib
import hmac
import importlib.util
import json
import os
import sys
import time
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI, HTTPException


OWNER = "31000000-1000-4000-8000-000000000001"
OTHER_OWNER = "31000000-1000-4000-8000-000000000002"
CHECKOUT_KEY = "31000000-1000-4000-8000-000000000037"


async def require_fixture_user(authorization):
    if authorization != "Bearer local-fixture":
        raise HTTPException(401)
    return OWNER


def load_route_module():
    dependencies = {
        "api_account_visibility": {"_require_user_id": require_fixture_user},
        "subscription_projection": {
            "_allow_legacy_profile_tier": lambda: False,
            "build_subscription_state": AsyncMock(return_value=SimpleNamespace(subscription_tier="free")),
            "fetch_rows": AsyncMock(return_value=[]),
        },
        "supabase_client": {"get_async_client": AsyncMock(), "sb_post_rpc": AsyncMock()},
    }
    replacements = {}
    for name, attributes in dependencies.items():
        module = ModuleType(name)
        vars(module).update(attributes)
        replacements[name] = module
    source = Path(__file__).resolve().parent.parent / "api_stripe_web.py"
    spec = importlib.util.spec_from_file_location("_stripe_web_contract_test", source)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {**replacements, spec.name: module}):
        spec.loader.exec_module(module)
    return module


billing = load_route_module()


def signature(payload, secret="whsec_fixture", offset=0):
    stamp = str(int(time.time()) + offset)
    digest = hmac.new(secret.encode(), stamp.encode() + b"." + payload, hashlib.sha256).hexdigest()
    return f"t={stamp},v1={digest}"


def stripe_price(price_id, amount, *, livemode=False):
    return {
        "id": price_id, "active": True, "livemode": livemode, "type": "recurring", "currency": "jpy",
        "unit_amount": amount, "recurring": {"usage_type": "licensed", "interval": "month", "interval_count": 1},
    }


class StripeWebContract(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env = patch.dict(os.environ, {
            "EMLIS_STRIPE_ENABLED": "true", "EMLIS_STRIPE_CHECKOUT_ENABLED": "true",
            "EMLIS_STRIPE_MODE": "test", "EMLIS_STRIPE_SECRET_KEY": "sk_test_fixture",
            "EMLIS_STRIPE_WEBHOOK_SECRET": "whsec_fixture", "EMLIS_STRIPE_PLUS_PRICE_ID": "price_fixture",
            "EMLIS_STRIPE_PORTAL_CONFIGURATION_ID": "bpc_fixture", "EMLIS_STRIPE_WEB_ORIGIN": "https://emlis.app",
            "EMLIS_STRIPE_ACCOUNT_DELETE_GUARD": "false",
            "EMLIS_STRIPE_TEST_ACCOUNT_IDS": OWNER,
            "EMLIS_STRIPE_PREMIUM_PRICE_ID": "price_premium_fixture", "EMLIS_STRIPE_PREMIUM_CHECKOUT_ENABLED": "false",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        app = FastAPI()
        billing.register_stripe_web_routes(app)
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://fixture.local",
        ))
        self.headers = {"Authorization": "Bearer local-fixture"}

    async def test_requires_authentication_and_live_mode_requires_delete_guard(self):
        for method, component in [("GET", "status"), ("POST", "checkout"), ("POST", "portal")]:
            response = await self.client.request(method, f"/subscription/web/{component}")
            self.assertEqual(response.status_code, 401)
        with patch.dict(os.environ, {"EMLIS_STRIPE_MODE": "live", "EMLIS_STRIPE_SECRET_KEY": "sk_live_fixture"}):
            response = await self.client.get("/subscription/web/status", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json()["checkout_available"])

    async def test_checkout_ignores_client_supplied_owner_price_and_return_url(self):
        provider = AsyncMock(side_effect=[
            {"has_more": False, "data": []},
            {"mode": "subscription", "status": "open", "customer": "cus_owner", "livemode": False,
             "url": "https://checkout.stripe.com/c/pay/fixture"},
        ])
        reserve = AsyncMock(return_value={"status": "ok", "customer_id": "cus_owner", "key": CHECKOUT_KEY, "expires_at": 2000000000})
        with patch.object(billing, "available_price", new=AsyncMock()), patch.object(billing, "rpc", new=reserve), \
                patch.object(billing, "stripe_request", new=provider):
            response = await self.client.post("/subscription/web/checkout", headers=self.headers, json={
                "owner": OTHER_OWNER, "price": "price_different", "return_url": "https://other.invalid",
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(reserve.call_args.args[1]["p_user_id"], OWNER)
        self.assertEqual(reserve.call_args.args[1]["p_plan_code"], "plus")
        self.assertEqual(provider.call_args.kwargs["idempotency_key"], f"emlis-checkout-{CHECKOUT_KEY}")
        request = provider.call_args.kwargs["data"]
        self.assertEqual(request["customer"], "cus_owner")
        self.assertEqual(request["managed_payments[enabled]"], "false")
        self.assertEqual(request["allowed_payment_method_types[0]"], "card")
        self.assertFalse(any(key.startswith("payment_method_types") for key in request))
        self.assertEqual(request["line_items[0][price]"], "price_fixture")
        self.assertEqual(request["subscription_data[metadata][emlis_owner]"], OWNER)
        self.assertEqual(request["subscription_data[metadata][emlis_product]"], "plus")
        self.assertEqual(request["subscription_data[metadata][emlis_checkout_key]"], CHECKOUT_KEY)
        self.assertEqual(request["success_url"], "https://emlis.app/app/settings?billing=success")

    async def test_premium_checkout_uses_bound_price_and_plan(self):
        provider = AsyncMock(side_effect=[
            stripe_price("price_premium_fixture", 1480),
            {"has_more": False, "data": []},
            {"mode": "subscription", "status": "open", "customer": "cus_owner", "livemode": False,
             "url": "https://checkout.stripe.com/c/pay/fixture"},
        ])
        reserve = AsyncMock(return_value={"status": "ok", "customer_id": "cus_owner", "key": CHECKOUT_KEY,
                                          "expires_at": 2000000000})
        with patch.dict(os.environ, {"EMLIS_STRIPE_PREMIUM_CHECKOUT_ENABLED": "true"}), \
                patch.object(billing, "rpc", new=reserve), patch.object(billing, "stripe_request", new=provider):
            response = await self.client.post("/subscription/web/checkout", headers=self.headers, json={
                "plan_code": "premium", "price": "price_fixture",
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(provider.await_args_list[0].args[1:], ("GET", "prices/price_premium_fixture"))
        self.assertEqual(reserve.await_args.args[1]["p_price_id"], "price_premium_fixture")
        self.assertEqual(reserve.await_args.args[1]["p_plan_code"], "premium")
        request = provider.await_args.kwargs["data"]
        self.assertEqual(request["line_items[0][price]"], "price_premium_fixture")
        self.assertEqual(request["subscription_data[metadata][emlis_product]"], "premium")
        self.assertEqual(request["subscription_data[metadata][emlis_price_id]"], "price_premium_fixture")
        self.assertEqual(request["subscription_data[metadata][emlis_checkout_key]"], CHECKOUT_KEY)

    async def test_legacy_plus_reservation_reuses_its_original_stripe_request(self):
        provider = AsyncMock(side_effect=[
            stripe_price("price_fixture", 680),
            {"has_more": False, "data": []},
            {"mode": "subscription", "status": "open", "customer": "cus_owner", "livemode": False,
             "url": "https://checkout.stripe.com/c/pay/fixture"},
        ])
        reserve = AsyncMock(return_value={"status": "ok", "customer_id": "cus_owner", "key": CHECKOUT_KEY,
                                          "expires_at": 2000000000, "include_checkout_key": False})
        with patch.object(billing, "rpc", new=reserve), patch.object(billing, "stripe_request", new=provider):
            response = await self.client.post("/subscription/web/checkout", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(provider.await_args.kwargs["idempotency_key"], f"emlis-checkout-{CHECKOUT_KEY}")
        self.assertNotIn("subscription_data[metadata][emlis_checkout_key]", provider.await_args.kwargs["data"])

    async def test_master_and_premium_checkout_gates_and_distinct_price_ids(self):
        provider = AsyncMock()
        with patch.object(billing, "stripe_request", new=provider):
            for env in ({}, {"EMLIS_STRIPE_PREMIUM_CHECKOUT_ENABLED": "true", "EMLIS_STRIPE_CHECKOUT_ENABLED": "false"},
                        {"EMLIS_STRIPE_PREMIUM_CHECKOUT_ENABLED": "true", "EMLIS_STRIPE_PREMIUM_PRICE_ID": "price_fixture"}):
                with self.subTest(env=env), patch.dict(os.environ, env):
                    response = await self.client.post("/subscription/web/checkout", headers=self.headers,
                                                      json={"plan_code": "premium"})
                    self.assertEqual(response.status_code, 503)
            response = await self.client.post("/subscription/web/checkout", headers=self.headers,
                                              json={"plan_code": "other"})
            self.assertEqual(response.status_code, 422)
        provider.assert_not_awaited()

    async def test_early_plus_only_requires_both_sales_switches_and_official_live_billing(self):
        live = {"K_SERVICE": "emlis-api", "EMLIS_PUBLIC_ACCESS_ENABLED": "false",
                "EMLIS_WEB_REGISTRATION_ENABLED": "true", "EMLIS_STRIPE_EARLY_PLUS_ENABLED": "true",
                "EMLIS_STRIPE_ACCOUNT_DELETE_GUARD": "true", "EMLIS_STRIPE_MODE": "live",
                "EMLIS_STRIPE_SECRET_KEY": "sk_live_fixture"}
        with patch.dict(os.environ, live):
            for overrides in ({"EMLIS_STRIPE_EARLY_PLUS_ENABLED": "false"},
                              {"EMLIS_STRIPE_CHECKOUT_ENABLED": "false"},
                              {"EMLIS_STRIPE_PREMIUM_CHECKOUT_ENABLED": "true"},
                              {"EMLIS_WEB_REGISTRATION_ENABLED": "false"},
                              {"EMLIS_PUBLIC_ACCESS_ENABLED": "unexpected"},
                              {"EMLIS_STRIPE_WEB_ORIGIN": "https://other.invalid"},
                              {"EMLIS_STRIPE_SECRET_KEY": "sk_test_fixture", "EMLIS_STRIPE_MODE": "test"}):
                with self.subTest(overrides=overrides), patch.dict(os.environ, overrides), \
                        patch.object(billing, "stripe_request", new=AsyncMock()) as provider, \
                        patch.object(billing, "rpc", new=AsyncMock()) as reserve:
                    for plan in ("plus", "premium"):
                        response = await self.client.post("/subscription/web/checkout", headers=self.headers,
                                                          json={"plan_code": plan})
                        self.assertEqual(response.status_code, 503)
                    provider.assert_not_awaited()
                    reserve.assert_not_awaited()
            self.assertFalse(billing.public_access_enabled())
            reserve = AsyncMock(return_value={"status": "ok", "customer_id": "cus_owner",
                                              "key": CHECKOUT_KEY, "expires_at": 2000000000})
            price = stripe_price("price_fixture", 680, livemode=True)
            provider = AsyncMock(side_effect=[price, price, {"has_more": False, "data": []},
                {"mode": "subscription", "status": "open", "customer": "cus_owner",
                 "livemode": True, "url": "https://checkout.stripe.com/c/pay/fixture"}])
            with patch.object(billing, "rpc", new=reserve), patch.object(billing, "stripe_request", new=provider):
                status = await self.client.get("/subscription/web/status", headers=self.headers)
                self.assertEqual(status.status_code, 200)
                offers = status.json()["offers"]
                self.assertTrue(offers["plus"]["checkout_available"])
                self.assertEqual(offers["plus"]["price"]["amount"], 680)
                self.assertFalse(offers["premium"]["checkout_available"])
                denied = await self.client.post("/subscription/web/checkout", headers=self.headers,
                                                json={"plan_code": "premium"})
                self.assertEqual(denied.status_code, 503)
                response = await self.client.post("/subscription/web/checkout", headers=self.headers,
                                                  json={"plan_code": "plus"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(reserve.await_count, 1)
                self.assertEqual(reserve.await_args.args[1]["p_user_id"], OWNER)
                self.assertEqual(provider.await_args.kwargs["data"]["line_items[0][price]"], "price_fixture")
                self.assertFalse(billing.public_access_enabled())

    async def test_prices_are_verified_independently_before_offering_or_reserving(self):
        plus = stripe_price("price_fixture", 680)
        premium = stripe_price("price_premium_fixture", 1480)
        for incorrect in ({"unit_amount": 680}, {"livemode": True},
                          {"recurring": {**premium["recurring"], "interval": "year"}},
                          {"recurring": {**premium["recurring"], "interval_count": 2}}):
            with self.subTest(incorrect=incorrect), patch.dict(os.environ, {"EMLIS_STRIPE_PREMIUM_CHECKOUT_ENABLED": "true"}):
                async def fetch_price(_config, _method, path):
                    return plus if path == "prices/price_fixture" else {**premium, **incorrect}

                with patch.object(billing, "stripe_request", new=fetch_price), patch.object(billing, "rpc", new=AsyncMock()) as reserve:
                    status = await self.client.get("/subscription/web/status", headers=self.headers)
                    self.assertEqual(status.status_code, 200)
                    body = status.json()
                    self.assertEqual(body["offers"]["plus"]["price"], body["price"])
                    self.assertEqual(body["price"]["amount"], 680)
                    self.assertEqual(body["offers"]["premium"], {"checkout_available": False, "price": None})
                    checkout = await self.client.post("/subscription/web/checkout", headers=self.headers,
                                                      json={"plan_code": "premium"})
                    self.assertEqual(checkout.status_code, 503)
                    reserve.assert_not_awaited()

    async def test_pending_checkout_keeps_only_its_offer_after_previous_plan_ends(self):
        expires_at = billing.timestamp(int(time.time()) + 3600)
        customer = [{"customer_id": "cus_owner", "checkout_expires_at": expires_at, "checkout_price_id": "price_premium_fixture"}]
        subscriptions = [{"stripe_status": "canceled"}]
        with patch.dict(os.environ, {"EMLIS_STRIPE_PREMIUM_CHECKOUT_ENABLED": "true"}), \
                patch.object(billing, "fetch_rows", new=AsyncMock(side_effect=[customer, subscriptions])), \
                patch.object(billing, "stripe_request", new=AsyncMock(return_value=stripe_price("price_premium_fixture", 1480))) as provider:
            response = await self.client.get("/subscription/web/status", headers=self.headers)
        body = response.json()
        self.assertTrue(body["checkout_pending"])
        self.assertFalse(body["checkout_available"])
        self.assertTrue(body["offers"]["premium"]["checkout_available"])
        self.assertEqual(body["offers"]["premium"]["price"]["amount"], 1480)
        provider.assert_awaited_once()

    async def test_test_checkout_and_portal_are_hidden_for_unlisted_owners(self):
        with patch.dict(os.environ, {"EMLIS_STRIPE_TEST_ACCOUNT_IDS": OTHER_OWNER}), \
                patch.object(billing, "stripe_request", new=AsyncMock()) as provider, \
                patch.object(billing, "rpc", new=AsyncMock()) as store:
            response = await self.client.get("/subscription/web/status", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json()["checkout_available"])
            self.assertIsNone(response.json()["billing_mode"])
            for component in ("checkout", "portal"):
                response = await self.client.post(f"/subscription/web/{component}", headers=self.headers)
                self.assertEqual(response.status_code, 503)
        provider.assert_not_awaited()
        store.assert_not_awaited()

    async def test_test_webhook_remains_available_after_testing_owner_removed(self):
        body = json.dumps({
            "id": "evt_fixture", "livemode": False, "type": "customer.subscription.updated",
            "data": {"object": {"id": "sub_fixture"}},
        }).encode()
        with patch.dict(os.environ, {"EMLIS_STRIPE_TEST_ACCOUNT_IDS": ""}), \
                patch.object(billing, "reconcile_event", new=AsyncMock(return_value="ok")) as reconcile:
            response = await self.client.post(
                "/subscription/web/webhook", content=body, headers={"Stripe-Signature": signature(body)},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(reconcile.await_args.args[1:], ("evt_fixture", "sub_fixture"))

    async def test_native_plus_owner_can_open_test_checkout_but_cannot_open_live_checkout(self):
        price = AsyncMock(return_value={"amount": 680})
        canonical = AsyncMock(return_value=SimpleNamespace(subscription_tier="plus"))
        with patch.object(billing, "web_account", new=AsyncMock(return_value=billing.WebBillingAccount())), \
                patch.object(billing, "build_subscription_state", new=canonical), \
                patch.object(billing, "available_price", new=price):
            response = await self.client.get("/subscription/web/status", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()["checkout_available"])
            self.assertEqual(response.json()["billing_mode"], "test")
            with patch.dict(os.environ, {
                "EMLIS_STRIPE_MODE": "live", "EMLIS_STRIPE_SECRET_KEY": "sk_live_fixture",
                "EMLIS_STRIPE_ACCOUNT_DELETE_GUARD": "true",
            }):
                response = await self.client.get("/subscription/web/status", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.json()["checkout_available"])
            self.assertEqual(response.json()["billing_mode"], "live")
        price.assert_awaited_once()

    async def test_payment_status_uses_bound_sandbox_data_even_if_canonical_tier_is_free(self):
        customer = [{"customer_id": "cus_owner", "checkout_expires_at": billing.timestamp(int(time.time()) + 3600)}]
        paid_through = billing.timestamp(int(time.time()) + 86400)
        for status, subscriptions, pending, confirmed in (
            ("no record", [], True, False),
            ("incomplete", [{"stripe_status": "incomplete", "paid_through": paid_through}], True, False),
            ("unpaid", [{"stripe_status": "active", "paid_through": None}], False, False),
            ("paid", [{"stripe_status": "active", "paid_through": paid_through}], False, True),
            ("expired", [{"stripe_status": "active", "paid_through": "2020-01-01T00:00:00Z"}], False, False),
        ):
            with self.subTest(status=status), \
                    patch.object(billing, "fetch_rows", new=AsyncMock(side_effect=[customer, subscriptions])) as read, \
                    patch.object(billing, "available_price", new=AsyncMock(return_value={"amount": 680})):
                response = await self.client.get("/subscription/web/status", headers=self.headers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["billing_mode"], "test")
                self.assertIs(response.json()["checkout_pending"], pending)
                self.assertIs(response.json()["payment_confirmed"], confirmed)
                for call in read.await_args_list:
                    self.assertEqual(call.kwargs["params"]["user_id"], f"eq.{OWNER}")
                    self.assertEqual(call.kwargs["params"]["livemode"], "eq.false")

    async def test_existing_stripe_subscription_blocks_checkout_before_mutation(self):
        provider = AsyncMock(return_value={"has_more": False, "data": [{"status": "active"}]})
        reserve = AsyncMock(return_value={"status": "ok", "customer_id": "cus_owner", "key": CHECKOUT_KEY, "expires_at": 2000000000})
        with patch.object(billing, "available_price", new=AsyncMock()), patch.object(billing, "rpc", new=reserve), \
                patch.object(billing, "stripe_request", new=provider):
            response = await self.client.post("/subscription/web/checkout", headers=self.headers)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(provider.await_count, 1)

    async def test_portal_never_accepts_customer_or_return_url_from_client(self):
        provider = AsyncMock(side_effect=[
            {"active": True, "livemode": False, "features": {"subscription_cancel": {"enabled": True, "mode": "at_period_end"},
                                                             "subscription_update": {"enabled": False}}},
            {"customer": "cus_owner", "livemode": False, "url": "https://billing.stripe.com/p/session?secret=fixture"},
        ])
        with patch.object(billing, "web_account", new=AsyncMock(return_value=billing.WebBillingAccount("cus_owner", "active"))), \
                patch.object(billing, "stripe_request", new=provider):
            response = await self.client.post("/subscription/web/portal", headers=self.headers, json={"customer": "cus_wrong"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(provider.call_args.kwargs["data"]["customer"], "cus_owner")
        self.assertEqual(provider.call_args.kwargs["data"]["return_url"], "https://emlis.app/app/settings?billing=portal")

    async def test_bad_signature_old_signature_and_wrong_mode_do_not_process(self):
        event = {"id": "evt_fixture", "livemode": False, "type": "customer.subscription.updated", "data": {"object": {"id": "sub_fixture"}}}
        body = json.dumps(event).encode()
        wrong_mode = json.dumps({**event, "livemode": True}).encode()
        reconcile = AsyncMock()
        with patch.object(billing, "reconcile_event", new=reconcile):
            for content, signed in [(body + b" ", signature(body)), (body, signature(body, offset=-301)),
                                    (wrong_mode, signature(wrong_mode))]:
                response = await self.client.post("/subscription/web/webhook", content=content, headers={"Stripe-Signature": signed})
                self.assertEqual(response.status_code, 400)
        reconcile.assert_not_awaited()

    async def test_out_of_order_and_duplicate_use_verified_current_subscription(self):
        event = {"id": "evt_fixture", "livemode": False, "type": "customer.subscription.updated",
                 "data": {"object": {"id": "sub_fixture", "status": "active", "customer": "cus_untrusted"}}}
        body = json.dumps(event).encode()
        purchase = {"id": "sub_fixture", "livemode": False, "status": "canceled", "customer": "cus_owner",
                    "collection_method": "charge_automatically",
                    "metadata": {"emlis_product": "plus", "emlis_owner": OWNER, "emlis_price_id": "price_older"},
                    "items": {"data": [{"price": {"id": "price_older"}, "quantity": 1}]}}
        provider = AsyncMock(return_value=purchase)
        db = AsyncMock(side_effect=["2026-12-10T00:00:00Z", {"status": "retry"},
                                   "2026-12-10T00:00:01Z", {"status": "duplicate"}])
        with patch.object(billing, "stripe_request", new=provider), patch.object(billing, "rpc", new=db):
            response = await self.client.post("/subscription/web/webhook", content=body, headers={"Stripe-Signature": signature(body)})
        self.assertEqual(response.json(), {"status": "duplicate"})
        self.assertEqual(provider.await_count, 2)
        for call in (db.call_args_list[1], db.call_args_list[3]):
            payload = call.args[1]
            self.assertEqual(payload["p_customer_id"], "cus_owner")
            self.assertEqual(payload["p_status"], "canceled")
            self.assertEqual(payload["p_price_id"], "price_older")
            self.assertEqual(payload["p_plan_code"], "plus")
            self.assertIs(payload["p_require_checkout_match"], True)
            self.assertIsNone(payload["p_checkout_key"])
            self.assertIsNone(payload["p_paid_through"])

    async def test_webhook_verifies_configured_plan_and_item_before_recording_payment(self):
        premium_price = "price_premium_fixture"
        item = {"id": "si_item", "price": {"id": premium_price}, "quantity": 1, "current_period_end": 2000000000}
        line = {"parent": {"subscription_item_details": {"subscription_item": "si_item", "proration": False}},
                "pricing": {"price_details": {"price": premium_price}}, "period": {"end": 1900000000}}
        invoice = {"status": "paid", "currency": "jpy", "amount_paid": 1480, "customer": "cus_owner", "lines": {"data": [line]}}
        purchase = {"id": "sub_fixture", "livemode": False, "status": "active", "customer": "cus_owner",
                    "collection_method": "charge_automatically", "latest_invoice": invoice,
                    "metadata": {"emlis_product": "premium", "emlis_owner": OWNER, "emlis_price_id": premium_price,
                                 "emlis_checkout_key": CHECKOUT_KEY},
                    "items": {"data": [item]}}
        timestamp = "2026-12-10T00:00:00Z"
        db = AsyncMock(side_effect=[timestamp, {"status": "ok"}, timestamp, {"status": "ok"}, timestamp])
        provider = AsyncMock(return_value=purchase)
        event = {"id": "evt_correct", "livemode": False, "type": "invoice.paid",
                 "data": {"object": {"parent": {"subscription_details": {"subscription": "sub_fixture"}}}}}
        body = json.dumps(event).encode()
        with patch.object(billing, "stripe_request", new=provider), patch.object(billing, "rpc", new=db):
            response = await self.client.post("/subscription/web/webhook", content=body,
                                              headers={"Stripe-Signature": signature(body)})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"status": "ok"})
            payload = db.await_args.args[1]
            self.assertEqual(payload["p_plan_code"], "premium")
            self.assertIs(payload["p_livemode"], False)
            self.assertIs(payload["p_require_checkout_match"], False)
            self.assertEqual(payload["p_checkout_key"], CHECKOUT_KEY)
            self.assertEqual(payload["p_paid_through"], billing.timestamp(1900000000))

            item["price"]["id"] = "price_fixture"
            self.assertEqual(await billing.reconcile_event(billing.settings(), "evt_wrong_item", "sub_fixture"), "ok")
            payload = db.await_args.args[1]
            self.assertEqual(payload["p_status"], "unknown")
            self.assertIsNone(payload["p_paid_through"])

            purchase["metadata"]["emlis_price_id"] = "price_fixture"
            with self.assertRaises(HTTPException) as context:
                await billing.reconcile_event(billing.settings(), "evt_wrong_plan", "sub_fixture")
            self.assertEqual(context.exception.status_code, 409)
            self.assertEqual(db.await_args.args[0], "subscription_verification_started_at")

    async def test_webhook_refuses_malformed_checkout_reservation_metadata(self):
        purchase = {"id": "sub_fixture", "livemode": False, "status": "active", "customer": "cus_owner",
                    "metadata": {"emlis_product": "premium", "emlis_owner": OWNER,
                                 "emlis_price_id": "price_premium_fixture", "emlis_checkout_key": "invalid"}}
        db = AsyncMock(return_value="2026-12-10T00:00:00Z")
        with patch.object(billing, "stripe_request", new=AsyncMock(return_value=purchase)), \
                patch.object(billing, "rpc", new=db):
            with self.assertRaises(HTTPException) as context:
                await billing.reconcile_event(billing.settings(), "evt_wrong_key", "sub_fixture")
        self.assertEqual(context.exception.status_code, 409)
        self.assertEqual(db.await_count, 1)

    async def test_paid_period_uses_matching_positive_paid_invoice_line_and_earlier_end(self):
        item = {"id": "si_item", "current_period_end": 2000000000}
        line = {"parent": {"subscription_item_details": {"subscription_item": "si_item", "proration": False}},
                "pricing": {"price_details": {"price": "price_fixture"}}, "period": {"end": 1900000000}}
        invoice = {"status": "paid", "currency": "jpy", "amount_paid": 700, "customer": "cus_owner", "lines": {"data": [line]}}
        purchase = {"customer": "cus_owner", "latest_invoice": invoice}
        self.assertEqual(await billing.paid_period_end(billing.settings(), purchase, item, "price_fixture"), billing.timestamp(1900000000))
        invoice["amount_paid"] = 0
        self.assertIsNone(await billing.paid_period_end(billing.settings(), purchase, item, "price_fixture"))

    async def test_stripe_owner_mismatch_cannot_succeed(self):
        provider = AsyncMock(return_value={"id": "sub_fixture", "customer": "cus_owner", "livemode": False,
                                          "status": "canceled", "metadata": {"emlis_owner": OTHER_OWNER,
                                          "emlis_price_id": "price_fixture", "emlis_product": "plus"}})
        db = AsyncMock(side_effect=["2026-12-10T00:00:00Z", {"status": "ownership_conflict"}])
        with patch.object(billing, "stripe_request", new=provider), patch.object(billing, "rpc", new=db):
            with self.assertRaises(HTTPException) as context:
                await billing.reconcile_event(billing.settings(), "evt_fixture", "sub_fixture")
        self.assertEqual(context.exception.status_code, 409)

    async def test_deletion_guard_stops_paid_customer_and_leaves_unbound_account_usable(self):
        with patch.dict(os.environ, {"EMLIS_STRIPE_ACCOUNT_DELETE_GUARD": "true", "EMLIS_STRIPE_MODE": "live",
                                     "EMLIS_STRIPE_SECRET_KEY": "sk_live_fixture"}):
            provider = AsyncMock(return_value={"has_more": False, "data": [{"status": "active"}]})
            db = AsyncMock(side_effect=[{"status": "ok", "customer_id": "cus_owner", "deletion_key": "guard"}, {"status": "ok"}])
            with patch.object(billing, "stripe_request", new=provider), patch.object(billing, "rpc", new=db):
                with self.assertRaises(HTTPException) as context:
                    await billing.guard_stripe_account_delete(OWNER)
            self.assertEqual(context.exception.detail["code"], "billing_active")
            self.assertEqual(db.call_args.args[0], "emlis_stripe_release_account_delete")
            provider = AsyncMock()
            db = AsyncMock(return_value={"status": "ok", "customer_id": None, "deletion_key": "guard"})
            with patch.object(billing, "stripe_request", new=provider), patch.object(billing, "rpc", new=db):
                await billing.guard_stripe_account_delete(OTHER_OWNER)
            provider.assert_not_awaited()

    def cancellation_fixture(self, plan="plus", *, legacy=False):
        # No real network or database calls. Cancellation stays available with sales closed.
        self.enterContext(patch.dict(os.environ, {
            "EMLIS_STRIPE_MODE": "live", "EMLIS_STRIPE_SECRET_KEY": "rk_live_fixture",
            "EMLIS_STRIPE_ACCOUNT_DELETE_GUARD": "true", "EMLIS_STRIPE_CHECKOUT_ENABLED": "false",
        }))
        self.url = "/subscription/web/cancellation"
        price = "price_fixture" if plan == "plus" else "price_premium_fixture"
        self.end = int(time.time()) + 86400
        self.until = billing.timestamp(self.end)
        self.sub = {
            "user_id": OWNER, "livemode": True, "subscription_id": "sub_fixture", "customer_id": "cus_owner",
            "price_id": price, "stripe_status": "active", "plan_code": plan, "paid_through": self.until,
            "reconciled_at": billing.timestamp(self.end - 172800), "checkout_key": None if legacy else CHECKOUT_KEY,
        }
        self.entitlement = {
            "user_id": OWNER, "store": "stripe", "store_ref": "sub_fixture", "product_id": price,
            "status": "active", "expires_at": self.until, "plan_code": plan, "auto_renew": True,
        }
        self.rows = {
            "emlis_stripe_subscriptions": [self.sub],
            "subscription_entitlements": [self.entitlement],
        }
        self.item = {"id": "si_item", "price": {"id": price}, "quantity": 1, "current_period_end": self.end}
        self.purchase = {
            "id": "sub_fixture", "livemode": True, "customer": "cus_owner", "status": "active",
            "collection_method": "charge_automatically", "cancel_at_period_end": False, "cancel_at": None,
            "metadata": {"emlis_owner": OWNER, "emlis_product": plan, "emlis_price_id": price},
            "items": {"data": [self.item], "has_more": False},
        }
        if not legacy:
            self.purchase["metadata"]["emlis_checkout_key"] = CHECKOUT_KEY

        async def read(table, *, params):
            self.assertEqual(params["user_id"], "eq." + self.sub["user_id"])
            if table == "emlis_stripe_subscriptions":
                self.assertEqual(params["livemode"], "eq.true")
            return self.rows[table]

        self.writes = []

        async def stripe(config, method, path, **kwargs):
            self.assertTrue(config.livemode)
            self.assertEqual(path, "subscriptions/" + self.sub["subscription_id"])
            if method == "POST":
                self.writes.append(kwargs)
                self.purchase.update(cancel_at_period_end=True, cancel_at=self.end)
            else:
                self.assertEqual(method, "GET")
            return self.purchase.copy()

        self.enterContext(patch.object(billing, "fetch_rows", new=read))
        self.provider = self.enterContext(patch.object(billing, "stripe_request", new=AsyncMock(side_effect=stripe)))
        self.db = self.enterContext(patch.object(billing, "rpc", new=AsyncMock()))

    async def cancellation_preview(self, scheduled=False):
        response = await self.client.get(self.url, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("no-store", response.headers["cache-control"])
        data = response.json()
        token = data.pop("confirmation_token")
        self.assertEqual(data, {"plan_code": self.sub["plan_code"], "paid_through": self.until,
                                "scheduled": scheduled, "billing_mode": "live"})
        if scheduled:
            self.assertIsNone(token)
        else:
            self.assertRegex(token, r"^[0-9]+\.[0-9a-f]{64}$")
        return token

    async def confirm_cancellation(self, token, **extra):
        return await self.client.post(self.url, headers=self.headers, json={"confirmation_token": token, **extra})

    async def test_free_selection_only_reads_then_schedules_once_even_for_legacy_plus(self):
        self.cancellation_fixture(legacy=True)
        token = await self.cancellation_preview()
        self.assertFalse(self.writes)
        response = await self.confirm_cancellation(token)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("no-store", response.headers["cache-control"])
        self.assertEqual(response.json(), {"plan_code": "plus", "paid_through": self.until, "scheduled": True,
                                           "confirmation_token": None, "billing_mode": "live"})
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.writes[0]["data"], {"cancel_at_period_end": "true"})
        self.assertTrue(self.writes[0]["idempotency_key"])
        self.assertNotIn(token, self.writes[0]["idempotency_key"])
        self.assertEqual(self.provider.await_args.args[1], "GET")
        await self.cancellation_preview(scheduled=True)
        repeated = await self.confirm_cancellation(token)
        self.assertEqual(repeated.json(), response.json())
        self.assertEqual(len(self.writes), 1)
        self.db.assert_not_awaited()

    async def test_premium_cancellation_keeps_paid_period_and_reconciles_via_signed_webhook(self):
        self.cancellation_fixture("premium")
        response = await self.confirm_cancellation(await self.cancellation_preview())
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["paid_through"], self.until)
        self.assertTrue(response.json()["scheduled"])
        self.db.assert_not_awaited()
        line = {"parent": {"subscription_item_details": {"subscription_item": "si_item", "proration": False}},
                "pricing": {"price_details": {"price": "price_premium_fixture"}}, "period": {"end": self.end}}
        self.purchase["latest_invoice"] = {"status": "paid", "currency": "jpy", "amount_paid": 1480,
                                           "customer": "cus_owner", "lines": {"data": [line]}}
        body = json.dumps({"id": "evt_stop", "livemode": True, "type": "customer.subscription.updated",
                           "data": {"object": {"id": "sub_fixture"}}}).encode()
        self.db.side_effect = [billing.timestamp(int(time.time())), {"status": "ok"}]
        response = await self.client.post("/subscription/web/webhook", content=body,
                                          headers={"Stripe-Signature": signature(body)})
        self.assertEqual(response.json(), {"status": "ok"})
        params = self.db.await_args.args[1]
        self.assertEqual(params["p_plan_code"], "premium")
        self.assertEqual(params["p_paid_through"], self.until)
        self.assertEqual(params["p_cancel_at"], self.until)
        self.assertIs(params["p_auto_renew"], False)
        self.assertEqual(params["p_status"], "active")

    async def test_cancellation_authentication_and_mode_required(self):
        self.cancellation_fixture()
        token = "1234567890." + "a" * 64
        for method in ("GET", "POST"):
            response = await self.client.request(method, self.url, json={"confirmation_token": token})
            self.assertEqual(response.status_code, 401)
        for change in ({"EMLIS_STRIPE_ENABLED": "false"}, {"EMLIS_STRIPE_ACCOUNT_DELETE_GUARD": "false"},
                       {"EMLIS_STRIPE_MODE": "test", "EMLIS_STRIPE_SECRET_KEY": "sk_test_fixture"}):
            with self.subTest(change=change), patch.dict(os.environ, change):
                for response in (await self.client.get(self.url, headers=self.headers), await self.confirm_cancellation(token)):
                    self.assertIn(response.status_code, (403, 409, 503))
        self.provider.assert_not_awaited()

    async def test_cancellation_rechecks_current_contract_and_rejects_ambiguous_or_ineligible_records(self):
        self.cancellation_fixture()
        token = await self.cancellation_preview()
        for table in self.rows:
            for count in (0, 2):
                with self.subTest(table=table, count=count), patch.dict(self.rows, {table: self.rows[table] * count}):
                    self.assertEqual((await self.confirm_cancellation(token)).status_code, 409)
        for target, changes in (
            (self.entitlement, {"store": "ios"}), (self.entitlement, {"store": "android"}),
            (self.entitlement, {"user_id": OTHER_OWNER}), (self.entitlement, {"status": "grace_period"}),
            (self.entitlement, {"store_ref": "sub_other"}), (self.entitlement, {"expires_at": None}),
            (self.entitlement, {"product_id": "price_other"}), (self.sub, {"stripe_status": "past_due"}),
            (self.purchase, {"cancel_at": self.end - 60}), (self.purchase, {"pending_update": {"id": "other"}}),
            (self.purchase, {"livemode": False}), (self.purchase, {"customer": "cus_other"}),
            (self.purchase, {"status": "canceled"}), (self.purchase, {"schedule": "sub_sched_1"}),
            (self.purchase["metadata"], {"emlis_owner": OTHER_OWNER}),
            (self.purchase["metadata"], {"emlis_checkout_key": OTHER_OWNER}),
            (self.purchase["metadata"], {"emlis_product": "premium"}),
            (self.item, {"price": {"id": "price_other"}}), (self.item, {"quantity": 2}),
            (self.item, {"current_period_end": self.end + 60}),
        ):
            with self.subTest(changes=changes), patch.dict(target, changes):
                self.assertEqual((await self.confirm_cancellation(token)).status_code, 409)
        self.assertFalse(self.writes)

    async def test_confirmation_cannot_be_forged_or_reused_for_another_owner_or_period(self):
        self.cancellation_fixture()
        token = await self.cancellation_preview()
        forged = await self.confirm_cancellation(token, subscription_id="sub_other", user_id=OTHER_OWNER)
        self.assertEqual(forged.status_code, 422)
        with patch.dict(self.sub, reconciled_at=billing.timestamp(int(time.time()))):
            self.assertEqual((await self.confirm_cancellation(token)).status_code, 409)
        tampered = token[:-1] + ("1" if token[-1] == "0" else "0")
        self.assertEqual((await self.confirm_cancellation(tampered)).status_code, 409)
        with patch.object(billing.time, "time", return_value=time.time() + 3600):
            self.assertEqual((await self.confirm_cancellation(token)).status_code, 409)
        with patch.object(billing, "_require_user_id", new=AsyncMock(return_value=OTHER_OWNER)), \
                patch.dict(self.sub, user_id=OTHER_OWNER), patch.dict(self.entitlement, user_id=OTHER_OWNER), \
                patch.dict(self.purchase["metadata"], emlis_owner=OTHER_OWNER):
            self.assertEqual((await self.confirm_cancellation(token)).status_code, 409)
        later = billing.timestamp(self.end + 86400)
        with patch.dict(self.sub, paid_through=later), patch.dict(self.entitlement, expires_at=later), \
                patch.dict(self.item, current_period_end=self.end + 86400):
            self.assertEqual((await self.confirm_cancellation(token)).status_code, 409)
        self.assertFalse(self.writes)

    async def test_cancellation_lost_reply_is_recoverable_without_repeating_the_write(self):
        self.cancellation_fixture()
        token = await self.cancellation_preview()
        stripe = self.provider.side_effect

        async def lose_reply(config, method, path, **kwargs):
            result = await stripe(config, method, path, **kwargs)
            if method == "POST":
                raise billing.fail(503, "stripe_unavailable")
            return result

        self.provider.side_effect = lose_reply
        response = await self.confirm_cancellation(token)
        self.assertIn(response.status_code, (200, 503))
        await self.cancellation_preview(scheduled=True)
        self.assertEqual(len(self.writes), 1)

    async def test_replayed_stripe_reply_does_not_claim_success_after_reactivation(self):
        self.cancellation_fixture()
        token = await self.cancellation_preview()
        # A cached POST can say "scheduled" even though the latest GET says otherwise.
        stale = dict(self.purchase, cancel_at_period_end=True, cancel_at=self.end)
        self.provider.side_effect = [self.purchase, stale, self.purchase]
        response = await self.confirm_cancellation(token)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"]["code"], "billing_cancellation_unconfirmed")
        self.db.assert_not_awaited()
