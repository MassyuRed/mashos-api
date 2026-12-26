"""Production composition, synthetic Supabase Auth responses, no sockets."""
import asyncio
from collections import OrderedDict
from dataclasses import replace
import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

import app
import api_account_lifecycle
import api_cron_distribution
import api_emotion_submit
import api_stripe_web
import api_subscription
import health_consent_guard
import middleware_active_user_touch
import subscription_release_config
import subscription_webhooks
import supabase_auth_token_cache as auth


OWNER = "b6059b2c-a119-44b2-b44a-e08178246514"
OTHER = "6aa19835-af3e-4479-be3e-904dfb83d208"
WEB = "https://emlis.app"
PREVIEW = "https://preview.invalid"
TOKEN = {"Authorization": "Bearer synthetic-user"}
CONFIG = {"preview_runtime": {"ttl_seconds": 600, "renderer_version": "synthetic.v1"}}


@pytest.fixture
def isolated(monkeypatch):
    def blocked(*args):
        pytest.fail("unexpected network connection")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    for name in ("COCOLON_ENV", "RENDER", "EMLIS_PUBLIC_ACCESS_ENABLED", "EMLIS_WEB_REGISTRATION_ENABLED", "COCOLON_SUBSCRIPTION_ADMIN_BEARER",
                 "INTERNAL_API_TOKEN", "INTERNAL_ROLLOVER_TOKEN", "CRON_INTERNAL_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("K_SERVICE", "emlis-api")
    monkeypatch.setenv("MYMODEL_CORS_ORIGINS", PREVIEW)
    monkeypatch.setenv("ACTIVE_USERS_MIDDLEWARE_ENABLED", "false")
    monkeypatch.setattr(api_emotion_submit, "_ensure_supabase_config", lambda: None)
    monkeypatch.setattr(auth, "_SUPABASE_URL", "https://auth.invalid")
    monkeypatch.setattr(auth, "_SUPABASE_API_KEY", "synthetic")
    monkeypatch.setattr(auth, "_CACHE", OrderedDict())
    monkeypatch.setattr(auth, "_VERIFY_ENABLED", True)
    monkeypatch.setattr(auth, "_CACHE_TTL", 60)
    lookup = AsyncMock(return_value=httpx.Response(200, json={"id": OWNER}))
    monkeypatch.setattr(auth, "get_async_client", AsyncMock(return_value=SimpleNamespace(get=lookup)))
    return lookup


@pytest.fixture
def granted_consent(monkeypatch):
    receipt = {"version": "v1", "revision": 1, "granted": True}
    rpc = AsyncMock(return_value=httpx.Response(200, json=receipt))
    monkeypatch.setattr(health_consent_guard, "sb_post_rpc", rpc)
    return rpc


def client(config=CONFIG):
    application = app.create_application(piece_preview_configuration=config)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=application),
                             base_url="https://api.invalid", trust_env=False)


def test_web_onboarding_completion_requires_consent_or_verified_withdrawal(monkeypatch):
    from fastapi import FastAPI
    import health_consent_guard as guard

    application = FastAPI()
    api_account_lifecycle.register_account_lifecycle_routes(application)
    monkeypatch.setattr(api_account_lifecycle, "_require_user_id", AsyncMock(return_value=OWNER))
    monkeypatch.setattr(api_account_lifecycle, "_fetch_profile_me", AsyncMock(return_value={}))
    updated = AsyncMock(return_value={"web_onboarding_completed_at": "2026-12-25T00:00:00+00:00"})
    monkeypatch.setattr(api_account_lifecycle, "_update_or_create_profile_me", updated)
    consent = AsyncMock(side_effect=guard.ConsentRequired())
    withdrawn = AsyncMock(return_value={"withdrawn": False})
    monkeypatch.setattr(guard, "require_consent", consent)
    monkeypatch.setattr(guard, "read_withdrawn_access", withdrawn)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://test") as api:
            path = "/account/profile/me"
            assert (await api.get(path, headers=TOKEN)).json()["web_onboarding_completed_at"] is None
            assert (await api.patch(path, headers=TOKEN, json={"web_onboarding_complete": True})).status_code == 403
            updated.assert_not_awaited()
            withdrawn.return_value = {"withdrawn": True}
            response = await api.patch(path, headers=TOKEN, json={"web_onboarding_complete": True})
            assert response.status_code == 200 and response.json()["web_onboarding_completed_at"]
            assert updated.await_args.args == (OWNER,)
            assert updated.await_args.kwargs["web_onboarding_complete"] is True
            for body in ({"web_onboarding_complete": False},
                         {"web_onboarding_complete": True, "web_onboarding_completed_at": "2000-01-01"},
                         {"web_onboarding_complete": True, "tutorial_completed": True}):
                assert (await api.patch(path, headers=TOKEN, json=body)).status_code == 422
            consent.side_effect = guard.ConsentUnavailable()
            assert (await api.patch(path, headers=TOKEN, json={"web_onboarding_complete": True})).status_code == 503
            assert updated.await_count == 1

    asyncio.run(run())


@pytest.mark.parametrize("config", [None, CONFIG])
def test_authenticated_owner_on_web_and_native_rechecks_every_request(isolated, monkeypatch, config):
    profile = AsyncMock(return_value={})
    plan = AsyncMock(return_value=SimpleNamespace(
        allowed_myprofile_modes=["light"],
        as_dict=lambda: dict(user_id=OWNER, subscription_tier="free", allowed_myprofile_modes=["light"])))
    monkeypatch.setattr(api_account_lifecycle, "_fetch_profile_me", profile)
    monkeypatch.setattr(api_subscription, "_project_subscription_state_for_read", plan)

    async def run():
        async with client(config) as api:
            for origin, path in [(WEB, "/subscription/me"), (None, "/account/profile/me")]:
                r = await api.get(path, headers={**TOKEN, **({"Origin": origin} if origin else {})})
                assert r.status_code == 200 and r.json()["user_id"] == OWNER
                assert r.headers["cache-control"] == "private, no-store"
                assert r.headers.get("access-control-allow-origin") == origin
            assert isolated.await_count == 2
            assert isolated.await_args.args == ("https://auth.invalid/auth/v1/user",)
            assert isolated.await_args.kwargs["headers"]["Authorization"] == TOKEN["Authorization"]
            # Even an immediate retry using a previously successful token goes through Auth.
            for status, body, code in [(503, {}, 503), (401, {}, 401),
                                        (200, {"id": "malformed"}, 503), (200, {}, 503)]:
                isolated.return_value = httpx.Response(status, json=body)
                r = await api.get("/subscription/me", headers={**TOKEN, "Origin": WEB})
                assert r.status_code == code
                assert r.headers["access-control-allow-origin"] == WEB
                assert r.headers["cache-control"] == "private, no-store"
                assert OWNER not in r.text and OTHER not in r.text
            assert isolated.await_count == 6
            profile.assert_awaited_once_with(OWNER)
            plan.assert_awaited_once_with(OWNER)

    asyncio.run(run())


def test_another_verified_existing_user_has_only_their_own_identity(isolated, monkeypatch):
    isolated.return_value = httpx.Response(200, json={"id": OTHER, "user_metadata": {"id": OWNER}})
    profile = AsyncMock(return_value={})
    monkeypatch.setattr(api_account_lifecycle, "_fetch_profile_me", profile)

    async def run():
        async with client() as api:
            response = await api.get("/account/profile/me", headers={**TOKEN, "X-User-Id": OWNER})
            assert response.status_code == 200
            assert response.json()["user_id"] == OTHER
            assert response.headers["cache-control"] == "private, no-store"
            profile.assert_awaited_once_with(OTHER)
    asyncio.run(run())


def test_gate_precedes_body_parsing_public_reads_and_activity(isolated, monkeypatch):
    isolated.return_value = httpx.Response(401, json={})
    monkeypatch.setenv("ACTIVE_USERS_MIDDLEWARE_ENABLED", "true")
    monkeypatch.setenv("ACTIVE_USERS_MIDDLEWARE_TOUCH_ON_SUCCESS_ONLY", "false")
    touch = AsyncMock()
    monkeypatch.setattr(middleware_active_user_touch, "resolve_user_id_verified_cached", touch)

    async def run():
        async with client() as api:
            for method, path in [
                ("GET", "/account/profile/me"), ("GET", "/subscription/web/status"),
                ("GET", "/app/startup"), ("GET", "/public/profile/by-share-code"),
                ("GET", "/openapi.json"), ("GET", "/emotion/piece/history"),
                ("POST", "/emotion/submit"), ("POST", "/emotion/piece/save"),
                ("PATCH", "/account/profile/me"), ("POST", "/subscription/web/webhook/more"),
                ("POST", "/app/bootstrap"), ("GET", "/cron/new"), ("GET", "/future-route"),
            ]:
                assert (await api.request(method, path)).status_code == 401
                result = await api.request(method, path, params={"user_id": OWNER}, content=b"bad-json",
                                           headers={**TOKEN, "X-User-Id": OWNER, "X-Platform": "ios"})
                assert result.status_code == 401
            count = isolated.await_count
            for credentials in [[("Authorization", "Bearer a"), ("Authorization", "Bearer b")],
                                {"Authorization": "Bearer a,b"}, {"Authorization": "Basic abc"}]:
                assert (await api.get("/subscription/me", headers=credentials)).status_code == 401
            assert isolated.await_count == count
            assert (await api.get("/app/bootstrap", headers=TOKEN)).status_code == 200
            touch.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize("flag, expected", [(None, False), ("TRUE", False), ("1", False), ("true", True)])
def test_public_switch_preserves_registered_web_origins_and_private_routes(isolated, monkeypatch, flag, expected):
    if flag is not None:
        monkeypatch.setenv("EMLIS_PUBLIC_ACCESS_ENABLED", flag)

    async def run():
        async with client() as api:
            boot = await api.get("/app/bootstrap")
            assert boot.json()["feature_flags"]["public_access_enabled"] is expected
            assert boot.json()["feature_flags"]["web_registration_enabled"] is True
            assert boot.headers["cache-control"] == "no-store"
            assert (await api.get("/healthz")).status_code == 200
            assert (await api.get("/subscription/config/release-check/live")).status_code == 403
            assert (await api.get("/mymodel/templates")).status_code == 401
            for route in ["/subscription/web/status", "/subscription/me", "/emotion/piece/history"]:
                assert (await api.get(route)).status_code == 401
            for route in ["/ranking/input_count", "/profile-create/questions", "/mymodel/qna/discoveries/history"]:
                assert (await api.get(route)).status_code == 410
            for origin in [WEB, PREVIEW, WEB + ".invalid", "null"]:
                approved = origin in (WEB, PREVIEW)
                preflight = await api.options("/subscription/me", headers={
                    "Origin": origin, "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "authorization,x-platform"})
                assert preflight.status_code == (200 if approved else 403)
                r = await api.get("/subscription/me", headers={"Origin": origin, **({} if approved else TOKEN)})
                assert r.status_code == (401 if approved else 403)
                assert r.headers.get("access-control-allow-origin") == (origin if approved else None)
            isolated.assert_not_awaited()

    asyncio.run(run())


def test_registration_flag_can_close_without_opening_the_homepage_or_sales(isolated, monkeypatch):
    monkeypatch.setenv("EMLIS_WEB_REGISTRATION_ENABLED", "false")

    async def run():
        async with client() as api:
            flags = (await api.get("/app/bootstrap")).json()["feature_flags"]
            assert flags["public_access_enabled"] is False
            assert flags["web_plus_sales_enabled"] is False
            assert flags["web_registration_enabled"] is False
    asyncio.run(run())


def test_machine_credentials_stay_with_their_existing_validators(isolated, monkeypatch):
    monkeypatch.setattr(app, "INTERNAL_ROLLOVER_TOKENS", ["machine"])
    monkeypatch.setattr(api_cron_distribution, "CRON_TOKEN_VALUES", ["machine"])
    monkeypatch.setattr(api_stripe_web, "settings", lambda: SimpleNamespace(secret="test"))
    monkeypatch.setenv(subscription_webhooks.GOOGLE_RELAY_BEARER_ENV, "machine")
    monkeypatch.delenv(subscription_webhooks.GOOGLE_PUBSUB_AUDIENCE_ENV, raising=False)
    check = AsyncMock(return_value={"ok": True})
    monkeypatch.setattr(subscription_release_config, "build_subscription_release_report", check)

    async def run():
        async with client() as api:
            for path in ["/subscription/webhooks/apple", "/subscription/webhooks/apple/sandbox",
                         "/subscription/webhooks/google"]:
                r = await api.post(path, json={}, headers=TOKEN)
                assert r.status_code == 401 and r.json()["detail"] == "Unauthorized webhook"
            assert (await api.post("/subscription/web/webhook", json={})).status_code == 400
            r = await api.post("/internal/rollover", json={}, headers=TOKEN)
            assert r.status_code == 401 and "token" in r.json()["detail"]
            retired = await api.post("/cron/report-distribution/push", json={}, headers=TOKEN)
            assert retired.status_code == 410 and retired.json()["detail"] == "feature_retired"
            admin = "/subscription/config/release-check"
            assert (await api.get(admin)).status_code == 403
            monkeypatch.setenv("INTERNAL_API_TOKEN", "machine")
            assert (await api.get(admin, headers=TOKEN)).status_code == 401
            assert (await api.get(admin, headers={"Authorization": "Bearer machine"})).json() == {"ok": True}
            check.assert_awaited_once()
            isolated.assert_not_awaited()

    asyncio.run(run())


def test_nonproduction_still_protects_retired_templates(isolated, monkeypatch, granted_consent):
    monkeypatch.setenv("K_SERVICE", "emlis-test")

    async def run():
        async with client() as api:
            assert "public_access_enabled" not in (await api.get("/app/bootstrap")).json()["feature_flags"]
            assert (await api.get("/mymodel/templates")).status_code == 401
            granted_consent.assert_not_awaited()
            retired = await api.get("/mymodel/templates", headers=TOKEN)
            assert retired.status_code == 410 and retired.json()["detail"] == "feature_retired"
            granted_consent.assert_awaited_once_with("emlis_server_health_consent", {"p_user_id": OWNER}, timeout=8.0)
            assert (await api.get("/app/bootstrap", headers={"Origin": WEB})).status_code == 403

    asyncio.run(run())


def test_web_plus_notice_requires_public_access_and_live_checkout_settings(isolated, monkeypatch):
    live = {
        "EMLIS_STRIPE_ENABLED": "true", "EMLIS_STRIPE_MODE": "live",
        "EMLIS_STRIPE_SECRET_KEY": "sk_live_synthetic", "EMLIS_STRIPE_WEBHOOK_SECRET": "whsec_synthetic",
        "EMLIS_STRIPE_PLUS_PRICE_ID": "price_synthetic", "EMLIS_STRIPE_PORTAL_CONFIGURATION_ID": "bpc_synthetic",
        "EMLIS_STRIPE_WEB_ORIGIN": WEB, "EMLIS_STRIPE_ACCOUNT_DELETE_GUARD": "true",
        "EMLIS_STRIPE_CHECKOUT_ENABLED": "true",
    }
    for name, value in live.items():
        monkeypatch.setenv(name, value)

    async def displayed(api):
        r = await api.get("/app/bootstrap", headers={"Origin": WEB})
        assert r.status_code == 200 and "synthetic" not in r.text
        return r.json()["feature_flags"]["web_plus_sales_enabled"]

    async def run():
        async with client() as private:
            assert await displayed(private) is False
        monkeypatch.setenv("EMLIS_PUBLIC_ACCESS_ENABLED", "true")
        async with client() as public:
            assert await displayed(public) is True
            for name in live:
                monkeypatch.delenv(name)
                assert await displayed(public) is False
                monkeypatch.setenv(name, live[name])
            monkeypatch.setenv("EMLIS_STRIPE_WEB_ORIGIN", PREVIEW)
            assert await displayed(public) is False
            monkeypatch.setenv("EMLIS_STRIPE_WEB_ORIGIN", WEB)
            monkeypatch.setenv("EMLIS_STRIPE_MODE", "test")
            monkeypatch.setenv("EMLIS_STRIPE_SECRET_KEY", "sk_test_synthetic")
            assert await displayed(public) is False
            isolated.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize("opened, origin", [(False, WEB), (True, PREVIEW)])
def test_production_checkout_stops_before_stripe_without_disabling_management(isolated, monkeypatch, opened, origin, granted_consent):
    if opened:
        monkeypatch.setenv("EMLIS_PUBLIC_ACCESS_ENABLED", "true")
    stripe = api_stripe_web
    config = stripe.StripeSettings("synthetic", "test", "price_plus", "price_premium",
                                   "bpc_test", origin, True, True, True)
    monkeypatch.setattr(stripe, "settings", lambda: config)
    request = AsyncMock()
    reserve = AsyncMock()
    monkeypatch.setattr(stripe, "stripe_request", request)
    monkeypatch.setattr(stripe, "rpc", reserve)
    monkeypatch.setattr(stripe, "web_account", AsyncMock(return_value=stripe.WebBillingAccount(customer_id="cus_test")))
    monkeypatch.setattr(stripe, "build_subscription_state", AsyncMock(return_value=SimpleNamespace(subscription_tier="free")))
    contract = SimpleNamespace(subscription="sub_test", scheduled=lambda _: True, display=lambda *args: {"scheduled": True})
    monkeypatch.setattr(stripe, "paid_web_contract", AsyncMock(return_value=contract))

    async def run():
        async with client() as api:
            for plan in ("plus", "premium"):
                assert stripe.checkout_price_id(config, plan) is None
                assert config.price_for(plan) == "price_" + plan
                r = await api.post("/subscription/web/checkout", json={"plan_code": plan}, headers=TOKEN)
                assert r.status_code == 503 and r.json()["detail"]["code"] == "billing_checkout_unavailable"
            granted_consent.assert_any_await("emlis_server_health_consent", {"p_user_id": OWNER}, timeout=8.0)
            status = (await api.get("/subscription/web/status", headers=TOKEN)).json()
            assert status["portal_available"] and not status["checkout_available"]
            assert not status["offers"]["premium"]["checkout_available"]
            request.assert_not_awaited()
            reserve.assert_not_awaited()
            assert (await api.post("/subscription/web/webhook", json={})).status_code == 400
            request.return_value = {}
            assert (await api.get("/subscription/web/cancellation", headers=TOKEN)).json() == {"scheduled": True}
            request.side_effect = [
                {"active": True, "livemode": True, "features": {
                    "subscription_cancel": {"enabled": True, "mode": "at_period_end"},
                    "subscription_update": {"enabled": False}}},
                {"customer": "cus_test", "livemode": True, "url": "https://billing.stripe.com/test"},
            ]
            assert (await api.post("/subscription/web/portal", headers=TOKEN)).status_code == 200

    asyncio.run(run())
    monkeypatch.setenv("EMLIS_PUBLIC_ACCESS_ENABLED", "true")
    assert stripe.checkout_price_id(replace(config, origin=WEB), "plus") == "price_plus"
