from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for candidate in (ROOT, ROOT / "services", ROOT / "services" / "ai_inference"):
    path_str = str(candidate)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)

import subscription_live_console_check as console
import subscription_bootstrap_store as runtime_catalog
import subscription_release_config as release_config


@pytest.fixture
def catalog(monkeypatch):
    state = {
        "ios_plus_ids": ["synthetic.plus"],
        "ios_premium_ids": ["synthetic.premium"],
        "apple_products": ["synthetic.plus", "synthetic.premium"],
        "android_plus_ids": ["synthetic.shared"],
        "android_premium_ids": ["synthetic.shared"],
        "android_purchase_ids": ["synthetic.shared"],
        "google_products": {
            "synthetic.shared": {"plus": "ACTIVE", "premium": "ACTIVE"},
        },
        "base_plan_config": {
            "COCOLON_IAP_ANDROID_PLUS_BASE_PLAN_IDS": ["plus"],
            "COCOLON_IAP_ANDROID_PREMIUM_BASE_PLAN_IDS": ["premium"],
        },
    }

    monkeypatch.setattr(console, "get_apple_bundle_id", lambda: "synthetic.app")
    monkeypatch.setattr(console, "get_android_package_name", lambda: "synthetic.app")
    monkeypatch.setattr(console, "_apple_console_credentials_source", lambda: "synthetic-only")
    monkeypatch.setattr(console, "get_ios_plus_product_ids", lambda: state["ios_plus_ids"])
    monkeypatch.setattr(console, "get_ios_premium_product_ids", lambda: state["ios_premium_ids"])
    monkeypatch.setattr(console, "get_android_plus_product_ids", lambda: state["android_plus_ids"])
    monkeypatch.setattr(console, "get_android_premium_product_ids", lambda: state["android_premium_ids"])
    monkeypatch.setattr(console, "_android_shared_product_ids", lambda: state["android_purchase_ids"])
    monkeypatch.setattr(runtime_catalog, "_android_base_plan_ids", lambda tier: state["base_plan_config"].get(
        f"COCOLON_IAP_ANDROID_{tier.upper()}_BASE_PLAN_IDS", []
    ))

    async def apple_list(path, **kwargs):
        if path == "/v1/apps":
            return [{"id": "synthetic-app"}]
        if path.endswith("/subscriptionGroups"):
            return [{"id": "synthetic-group"}]
        return [
            {"id": product_id, "attributes": {"productId": product_id}}
            for product_id in state["apple_products"]
        ]

    async def google_request(path, **kwargs):
        product_id = path.rsplit("/", 1)[-1]
        if product_id not in state["google_products"]:
            raise RuntimeError("synthetic product missing")
        return {
            "basePlans": [
                {"basePlanId": plan_id, "state": plan_state}
                for plan_id, plan_state in state["google_products"][product_id].items()
            ],
        }

    async def no_offers(**kwargs):
        return []

    monkeypatch.setattr(console, "_apple_connect_list", apple_list)
    monkeypatch.setattr(console, "_google_console_request", google_request)
    monkeypatch.setattr(console, "_google_console_list_offers", no_offers)
    return state


def test_apple_both_expected_products_present(catalog):
    snapshot = asyncio.run(console._fetch_apple_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is True
    assert snapshot["blocking_issues"] == []


@pytest.mark.parametrize("tier", ["plus", "premium"])
def test_apple_missing_product_blocks_readiness(tier, catalog):
    catalog["apple_products"].remove(f"synthetic.{tier}")
    snapshot = asyncio.run(console._fetch_apple_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is False
    assert snapshot[f"missing_{tier}_product_ids"] == [f"synthetic.{tier}"]
    assert snapshot["blocking_issues"]


@pytest.mark.parametrize("tier", ["plus", "premium"])
def test_apple_missing_expected_configuration_is_not_ready(tier, catalog):
    catalog[f"ios_{tier}_ids"] = []
    snapshot = asyncio.run(console._fetch_apple_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is False
    assert snapshot["blocking_issues"]


def test_google_shared_product_has_each_tier_active(catalog):
    snapshot = asyncio.run(console._fetch_google_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is True
    assert snapshot["plus_active_base_plan_present_for_all_expected_products"] is True
    assert snapshot["blocking_issues"] == []


@pytest.mark.parametrize("missing_tier", ["plus", "premium"])
def test_google_other_active_tier_does_not_satisfy_missing_base_plan(missing_tier, catalog):
    del catalog["google_products"]["synthetic.shared"][missing_tier]
    snapshot = asyncio.run(console._fetch_google_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is False
    assert snapshot["plus_active_base_plan_present_for_all_expected_products"] is (missing_tier != "plus")
    assert any(missing_tier in issue.lower() for issue in snapshot["blocking_issues"])


@pytest.mark.parametrize("tier", ["plus", "premium"])
@pytest.mark.parametrize("inactive_state", ["DRAFT", "INACTIVE"])
def test_google_expected_base_plan_must_itself_be_active(tier, inactive_state, catalog):
    catalog["google_products"]["synthetic.shared"][tier] = inactive_state
    snapshot = asyncio.run(console._fetch_google_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is False
    assert any(tier in issue.lower() for issue in snapshot["blocking_issues"])


def test_google_unrelated_active_base_plan_is_not_paid_tier(catalog):
    catalog["google_products"]["synthetic.shared"] = {"unrelated": "ACTIVE"}
    snapshot = asyncio.run(console._fetch_google_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is False
    assert snapshot["plus_active_base_plan_present_for_all_expected_products"] is False


@pytest.mark.parametrize("legacy_state", [None, "INACTIVE"])
def test_google_checks_purchase_default_and_allows_inactive_or_absent_legacy_base_plan(legacy_state, catalog):
    catalog["base_plan_config"] = {
        "COCOLON_IAP_ANDROID_PLUS_BASE_PLAN_IDS": ["alpha", "alpha-old"],
        "COCOLON_IAP_ANDROID_PREMIUM_BASE_PLAN_IDS": ["beta"],
    }
    catalog["google_products"]["synthetic.shared"] = {
        "alpha": "ACTIVE", "beta": "ACTIVE",
    }
    if legacy_state:
        catalog["google_products"]["synthetic.shared"]["alpha-old"] = legacy_state
    snapshot = asyncio.run(console._fetch_google_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is True


def test_google_active_recognized_alias_cannot_replace_inactive_purchase_default(catalog):
    catalog["base_plan_config"]["COCOLON_IAP_ANDROID_PLUS_BASE_PLAN_IDS"] = ["alpha", "alpha-old"]
    catalog["google_products"]["synthetic.shared"] = {
        "alpha": "INACTIVE", "alpha-old": "ACTIVE", "premium": "ACTIVE",
    }
    snapshot = asyncio.run(console._fetch_google_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is False
    assert snapshot["plus_active_base_plan_present_for_all_expected_products"] is False


def test_google_inactive_recognized_legacy_product_does_not_block_purchase_product(catalog):
    catalog["android_plus_ids"].append("synthetic.legacy")
    catalog["android_premium_ids"].append("synthetic.legacy")
    catalog["android_purchase_ids"].append("synthetic.legacy")
    catalog["google_products"]["synthetic.legacy"] = {"legacy": "INACTIVE"}
    snapshot = asyncio.run(console._fetch_google_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is True


def test_google_active_plans_in_other_product_cannot_replace_purchase_product(catalog):
    catalog["android_plus_ids"].append("synthetic.legacy")
    catalog["android_premium_ids"].append("synthetic.legacy")
    catalog["google_products"]["synthetic.legacy"] = {"plus": "ACTIVE", "premium": "ACTIVE"}
    catalog["google_products"]["synthetic.shared"] = {"plus": "INACTIVE", "premium": "INACTIVE"}
    snapshot = asyncio.run(console._fetch_google_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is False


@pytest.mark.parametrize("tier", ["plus", "premium"])
def test_google_missing_expected_product_configuration_is_not_ready(tier, catalog):
    catalog[f"android_{tier}_ids"] = []
    snapshot = asyncio.run(console._fetch_google_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is False
    assert snapshot["blocking_issues"]


def test_google_missing_separate_premium_product_blocks_readiness(catalog):
    catalog["android_premium_ids"] = ["synthetic.premium"]
    snapshot = asyncio.run(console._fetch_google_live_snapshot(premium_purchasable=True))
    assert snapshot["ready"] is False
    assert snapshot["missing_premium_product_ids"] == ["synthetic.premium"]
    assert snapshot["blocking_issues"]


@pytest.mark.parametrize("catalog_rows", [[], [{
    "plan_code": "premium", "visible": False, "purchasable": False, "launch_stage": "hidden",
}]])
def test_first_release_does_not_require_premium_store_skus(catalog, monkeypatch, catalog_rows):
    catalog["apple_products"].remove("synthetic.premium")
    catalog["android_premium_ids"] = ["synthetic.premium"]
    del catalog["google_products"]["synthetic.shared"]["premium"]

    async def fetch_plan_rows():
        return catalog_rows

    async def google_access():
        return "fixture-only"

    monkeypatch.setattr(runtime_catalog, "_fetch_plan_catalog_rows", fetch_plan_rows)
    monkeypatch.setattr(console, "_apple_connect_ready", lambda: True)
    monkeypatch.setattr(console, "_get_google_access_token", google_access)

    report = asyncio.run(console.build_subscription_live_console_report())
    assert report["ready"] is True
    assert report["blocking_issues"] == []
    assert report["providers"]["apple"]["expected_premium_product_ids"] == []
    assert report["providers"]["google"]["expected_premium_product_ids"] == []

    catalog["apple_products"].remove("synthetic.plus")
    catalog["google_products"]["synthetic.shared"]["plus"] = "INACTIVE"
    report = asyncio.run(console.build_subscription_live_console_report())
    assert report["ready"] is False
    assert len(report["blocking_issues"]) == 2
    assert all("Plus" in issue for issue in report["blocking_issues"])


@pytest.mark.parametrize(
    "premium_live, ios_ready, android_ready",
    [(False, True, True), (True, True, True), (False, False, True), (False, True, False)],
)
def test_release_config_requires_verification_and_identifiers_for_on_sale_plans(
    monkeypatch, premium_live, ios_ready, android_ready,
):
    config = {
        "COCOLON_IAP_PUBLIC_API_BASE_URL": "https://synthetic.invalid",
        "COCOLON_IAP_APPLE_BUNDLE_ID": "synthetic.app",
        "COCOLON_IAP_APPLE_APP_ID": "1234567890",
        "COCOLON_IAP_APPLE_ISSUER_ID": "fixture-only",
        "COCOLON_IAP_APPLE_KEY_ID": "fixture-only",
        "COCOLON_IAP_APPLE_PRIVATE_KEY_FILE": "fixture-only",
        "COCOLON_IAP_IOS_PLUS_PRODUCT_IDS": "synthetic.plus",
        "COCOLON_IAP_ANDROID_PACKAGE_NAME": "synthetic.app",
        "COCOLON_IAP_GOOGLE_SERVICE_ACCOUNT_JSON_FILE": "fixture-only",
        "COCOLON_IAP_ANDROID_PLUS_PRODUCT_IDS": "synthetic.shared",
        "COCOLON_IAP_ANDROID_PLUS_BASE_PLAN_IDS": "plus",
        "COCOLON_IAP_GOOGLE_PUBSUB_AUDIENCE": "https://synthetic.invalid/subscription/webhooks/google",
        "COCOLON_IAP_GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL": "fixture@synthetic.iam.gserviceaccount.com",
        "COCOLON_IAP_ALLOW_UNVERIFIED": "false",
    }
    for env_key, value in config.items():
        monkeypatch.setenv(env_key, value)
    for env_key in ("COCOLON_IAP_IOS_PREMIUM_PRODUCT_IDS", "COCOLON_IAP_ANDROID_PREMIUM_PRODUCT_IDS",
                    "COCOLON_IAP_ANDROID_PREMIUM_BASE_PLAN_IDS"):
        monkeypatch.delenv(env_key, raising=False)

    async def audit_catalog():
        return {"ready": True, "resolved": {"premium_purchasable": premium_live}}

    monkeypatch.setattr(release_config, "audit_subscription_bootstrap_runtime", audit_catalog)
    monkeypatch.setattr(release_config, "_is_ios_verification_ready", lambda: ios_ready)
    monkeypatch.setattr(release_config, "_is_android_verification_ready", lambda: android_ready)
    report = asyncio.run(release_config.build_subscription_release_report(public_snapshot={
        "plus_sku_ios": "synthetic.plus", "android_plus_base_plan_id": "plus",
        "android_premium_base_plan_id": "unmatched-premium",
    }))
    assert report["ready"] is (ios_ready and android_ready and not premium_live)
    assert report["backend"]["resolved"]["apple_verification_ready"] is ios_ready
    assert report["backend"]["resolved"]["google_verification_ready"] is android_ready
    assert report["backend"]["resolved"]["google_pubsub_oidc_configured"] is True
    assert report["backend"]["resolved"]["apple_notifications"]["app_id_configured"] is True
    assert bool(report["backend"]["missing_required"]) is premium_live
    assert bool(report["comparison"]["mismatches"]) is premium_live
    required_public = report["public_env_reference"]["required"]
    assert ("EXPO_PUBLIC_IAP_PREMIUM_SKU_IOS" in required_public) is premium_live
    assert "EXPO_PUBLIC_IAP_PLUS_SKU_IOS" in required_public


@pytest.mark.parametrize("premium_live", [False, True])
def test_subscription_bootstrap_only_offers_premium_from_explicit_catalog_row(monkeypatch, premium_live):
    async def fetch_rows(table, *, params):
        if table == runtime_catalog.PLAN_TABLE and premium_live:
            return [{"plan_code": "premium", "visible": True, "purchasable": True, "launch_stage": "live"}]
        return []

    monkeypatch.setattr(runtime_catalog, "_fetch_rows", fetch_rows)
    monkeypatch.setattr(runtime_catalog, "_default_runtime_settings", lambda: {"sales_enabled": True})
    bootstrap = asyncio.run(runtime_catalog.build_subscription_bootstrap())
    plus, premium = (bootstrap["plans"][plan] for plan in ("plus", "premium"))
    assert (plus["visible"], plus["purchasable"], plus["launch_stage"]) == (True, True, "live")
    assert (premium["visible"], premium["purchasable"], premium["launch_stage"]) == (
        premium_live, premium_live, "live" if premium_live else "hidden",
    )
