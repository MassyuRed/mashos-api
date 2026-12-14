from __future__ import annotations

import asyncio

import pytest


def test_subscription_bootstrap_contract_shape(client, monkeypatch):
    import api_subscription as subscription_module

    async def fake_build_subscription_bootstrap(*, client_meta):
        assert client_meta.get("platform") == "ios"
        assert client_meta.get("app_version") == "1.2.3"
        return {
            "sales_enabled": True,
            "client_sales_enabled": True,
            "client_sales_disabled_reason": None,
            "links": {
                "terms_url": "https://example.com/terms",
                "privacy_url": "https://example.com/privacy",
                "support_url": "https://example.com/support",
            },
            "policy": {
                "restore_enabled": True,
                "manage_enabled": True,
                "ios_manage_url": "https://apps.apple.com/account/subscriptions",
                "android_manage_mode": "specific_subscription",
                "android_package_name": "com.example.cocolon",
                "review_notice": None,
            },
            "plans": {
                "plus": {
                    "visible": True,
                    "purchasable": True,
                    "launch_stage": "live",
                    "title": "Plusプラン",
                    "price_label": "月額300円",
                    "subtitle": "レポート閲覧 / ReflectionCreate拡張",
                    "features": ["feature-a"],
                    "note_lines": ["note-a"],
                    "cta_label": "このプランを選ぶ",
                    "recommended": True,
                    "purchase_product_id": {
                        "ios": "cocolon_plus_monthly",
                        "android": "emlis",
                    },
                    "recognized_product_ids": {
                        "ios": ["cocolon_plus_monthly"],
                        "android": ["emlis"],
                    },
                    "purchase_base_plan_id": {
                        "ios": None,
                        "android": "plus",
                    },
                    "recognized_base_plan_ids": {
                        "ios": [],
                        "android": ["plus"],
                    },
                    "emlis_ai": {
                        "history_mode": "extended",
                        "continuity_mode": "basic",
                        "style_mode": "adaptive",
                        "partner_mode": "on_basic",
                        "model_mode": "compact",
                        "interpretation_mode": "memory_aligned",
                        "reply_length_mode": "input_scaled",
                    },
                },
                "premium": {
                    "visible": True,
                    "purchasable": True,
                    "launch_stage": "live",
                    "title": "Premiumプラン",
                    "price_label": "月額980円",
                    "subtitle": "表示期間無制限 / 深いレポート / Reflection生成",
                    "features": ["feature-p"],
                    "note_lines": ["月額980円で自動更新されます。"],
                    "cta_label": "このプランを選ぶ",
                    "recommended": False,
                    "purchase_product_id": {
                        "ios": "cocolon_premium_monthly",
                        "android": "emlis",
                    },
                    "recognized_product_ids": {
                        "ios": ["cocolon_premium_monthly"],
                        "android": ["emlis"],
                    },
                    "purchase_base_plan_id": {
                        "ios": None,
                        "android": "premium",
                    },
                    "recognized_base_plan_ids": {
                        "ios": [],
                        "android": ["premium"],
                    },
                    "emlis_ai": {
                        "history_mode": "full",
                        "continuity_mode": "advanced",
                        "style_mode": "personalized",
                        "partner_mode": "on_advanced",
                        "model_mode": "deep",
                        "interpretation_mode": "precision_aligned",
                        "reply_length_mode": "input_and_history_scaled",
                    },
                },
            },
        }

    monkeypatch.setattr(subscription_module, "build_subscription_bootstrap", fake_build_subscription_bootstrap)
    monkeypatch.setattr(subscription_module, "is_ios_verification_configured", lambda: True)

    response = client.get(
        "/subscription/bootstrap",
        headers={
            "X-App-Version": "1.2.3",
            "X-App-Build": "123",
            "X-Platform": "ios",
        },
    )

    assert response.status_code == 200, response.text
    assert response.headers["X-Cocolon-Contract-Id"] == "subscription.bootstrap.v1"
    body = response.json()
    assert body["sales_enabled"] is True
    assert body["client_sales_enabled"] is True
    assert body["links"]["terms_url"] == "https://example.com/terms"
    assert body["plans"]["plus"]["purchase_product_id"]["ios"] == "cocolon_plus_monthly"
    assert body["plans"]["plus"]["emlis_ai"]["model_mode"] == "compact"
    assert body["plans"]["plus"]["emlis_ai"]["interpretation_mode"] == "memory_aligned"
    assert body["plans"]["premium"]["purchasable"] is True
    assert body["plans"]["premium"]["emlis_ai"]["model_mode"] == "deep"
    assert body["plans"]["premium"]["emlis_ai"]["interpretation_mode"] == "precision_aligned"


def test_subscription_bootstrap_respects_disabled_reason_shape(client, monkeypatch):
    import api_subscription as subscription_module

    async def fake_build_subscription_bootstrap(*, client_meta):
        return {
            "sales_enabled": True,
            "client_sales_enabled": False,
            "client_sales_disabled_reason": "このバージョンでは購入できません。",
            "links": {
                "terms_url": "https://example.com/terms",
                "privacy_url": "https://example.com/privacy",
                "support_url": "https://example.com/support",
            },
            "policy": {
                "restore_enabled": True,
                "manage_enabled": True,
                "ios_manage_url": "https://apps.apple.com/account/subscriptions",
                "android_manage_mode": "specific_subscription",
                "android_package_name": "com.example.cocolon",
                "review_notice": "現在、サブスクリプション販売を一時停止しています。",
            },
            "plans": {
                "plus": {
                    "visible": True,
                    "purchasable": False,
                    "launch_stage": "live",
                    "title": "Plusプラン",
                    "price_label": "月額300円",
                    "subtitle": "レポート閲覧 / ReflectionCreate拡張",
                    "features": [],
                    "note_lines": [],
                    "cta_label": "このプランを選ぶ",
                    "recommended": True,
                    "purchase_product_id": {"ios": "cocolon_plus_monthly", "android": "emlis"},
                    "recognized_product_ids": {"ios": ["cocolon_plus_monthly"], "android": ["emlis"]},
                    "purchase_base_plan_id": {"ios": None, "android": "plus"},
                    "recognized_base_plan_ids": {"ios": [], "android": ["plus"]},
                    "emlis_ai": {
                        "history_mode": "extended",
                        "continuity_mode": "basic",
                        "style_mode": "adaptive",
                        "partner_mode": "on_basic",
                        "model_mode": "compact",
                        "interpretation_mode": "memory_aligned",
                        "reply_length_mode": "input_scaled",
                    },
                }
            },
        }

    monkeypatch.setattr(subscription_module, "build_subscription_bootstrap", fake_build_subscription_bootstrap)
    response = client.get("/subscription/bootstrap", headers={"X-Platform": "ios"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["client_sales_enabled"] is False
    assert body["client_sales_disabled_reason"] == "このバージョンでは購入できません。"
    assert body["policy"]["review_notice"] == "現在、サブスクリプション販売を一時停止しています。"
    assert body["plans"]["plus"]["emlis_ai"]["reply_length_mode"] == "input_scaled"


@pytest.mark.parametrize(
    "platform, ios_ready, android_ready, client_sales_enabled",
    [
        ("ios", False, False, False),
        ("android", False, False, False),
        ("ios", True, False, True),
        ("android", False, True, True),
        (None, True, False, False),
        (None, True, True, True),
    ],
)
def test_subscription_bootstrap_requires_store_verification(
    client, monkeypatch, platform, ios_ready, android_ready, client_sales_enabled,
):
    import api_subscription as subscription_module
    import subscription_bootstrap_store as catalog

    async def empty_catalog_rows(table, *, params):
        return []

    monkeypatch.setenv("COCOLON_SUBSCRIPTION_SALES_ENABLED", "true")
    monkeypatch.setattr(catalog, "_fetch_rows", empty_catalog_rows)
    monkeypatch.setattr(subscription_module, "is_ios_verification_configured", lambda: ios_ready)
    monkeypatch.setattr(subscription_module, "is_android_verification_configured", lambda: android_ready)

    response = client.get("/subscription/bootstrap", headers={"X-Platform": platform} if platform else {})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["sales_enabled"] is True
    assert body["client_sales_enabled"] is client_sales_enabled
    assert bool(body["client_sales_disabled_reason"]) is not client_sales_enabled
    assert body["plans"]["plus"]["visible"] is True
    assert body["plans"]["plus"]["purchasable"] is client_sales_enabled
    assert body["plans"]["premium"]["visible"] is False
    assert body["plans"]["premium"]["purchasable"] is False
    assert body["policy"]["restore_enabled"] is True
    assert body["policy"]["manage_enabled"] is True


@pytest.mark.parametrize("platform", ["ios", "android", None])
@pytest.mark.parametrize("settings_row", [None, {"sales_enabled": False}])
def test_subscription_bootstrap_keeps_sales_closed_without_an_active_setting(
    client, monkeypatch, platform, settings_row,
):
    import api_subscription as subscription_module
    import subscription_bootstrap_store as catalog

    async def fetch_rows(table, *, params):
        if table == catalog.SETTINGS_TABLE and settings_row:
            return [settings_row]
        return []

    monkeypatch.delenv("COCOLON_SUBSCRIPTION_SALES_ENABLED", raising=False)
    monkeypatch.setattr(catalog, "_fetch_rows", fetch_rows)
    monkeypatch.setattr(subscription_module, "is_ios_verification_configured", lambda: True)
    monkeypatch.setattr(subscription_module, "is_android_verification_configured", lambda: True)

    response = client.get("/subscription/bootstrap", headers={"X-Platform": platform} if platform else {})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["sales_enabled"] is False
    assert body["client_sales_enabled"] is False
    assert body["plans"]["plus"]["visible"] is True
    assert body["plans"]["plus"]["price_label"] == "月額680円"
    assert body["plans"]["plus"]["purchasable"] is False
    assert body["plans"]["premium"]["visible"] is False
    assert body["policy"]["restore_enabled"] is True
    assert body["policy"]["manage_enabled"] is True


def test_subscription_bootstrap_overlaps_reads_and_refreshes_all_sources(client, monkeypatch):
    import api_subscription as subscription_module
    import subscription_bootstrap_store as catalog

    started = []
    started_counts_at_completion = []

    async def fetch_rows(table, *, params):
        started.append(table)
        # Let all reads start and settings finish last, without timing the test.
        await asyncio.sleep(0)
        if table == catalog.SETTINGS_TABLE:
            await asyncio.sleep(0)
        started_counts_at_completion.append(len(started))
        return rows[table]

    monkeypatch.setattr(catalog, "_fetch_rows", fetch_rows)
    monkeypatch.setattr(subscription_module, "is_ios_verification_configured", lambda: True)

    for enabled, version, price in [(True, "v1", "月額680円"), (False, "v2", "月額700円")]:
        started.clear()
        started_counts_at_completion.clear()
        url = f"https://example.com/support/{version}"
        product = f"plus.{version}"
        rows = {
            catalog.SETTINGS_TABLE: [{"sales_enabled": enabled, "ios_sales_enabled": True, "support_url": url}],
            catalog.PLAN_TABLE: [{"plan_code": "plus", "price_label": price, "purchasable": True}],
            catalog.ALIASES_TABLE: [{
                "plan_code": "plus", "platform": "ios", "store_product_id": product, "is_purchase_default": True,
            }],
        }
        response = client.get("/subscription/bootstrap", headers={"X-Platform": "ios"})

        assert response.status_code == 200, response.text
        assert sorted(started) == sorted(rows)
        assert started_counts_at_completion == [3, 3, 3]
        body = response.json()
        assert body["client_sales_enabled"] is enabled
        assert body["links"]["support_url"] == url
        plus = body["plans"]["plus"]
        assert plus["purchasable"] is enabled
        assert plus["price_label"] == price
        assert plus["purchase_product_id"]["ios"] == product


def test_subscription_bootstrap_official_links_and_per_field_overrides(client, monkeypatch):
    import subscription_bootstrap_store as catalog

    for field in ("TERMS", "PRIVACY", "SUPPORT"):
        for prefix in ("COCOLON_SUBSCRIPTION", "EXPO_PUBLIC"):
            monkeypatch.delenv(f"{prefix}_{field}_URL", raising=False)

    async def no_settings(*args, **kwargs):
        return []

    monkeypatch.setattr(catalog, "_fetch_rows", no_settings)
    response = client.get("/subscription/bootstrap")
    assert response.status_code == 200
    body = response.json()
    assert body["sales_enabled"] is False
    for key in ("terms", "privacy", "support"):
        assert body["links"][f"{key}_url"] == f"https://emlis.app/{key}"

    monkeypatch.setenv("EXPO_PUBLIC_TERMS_URL", "https://example.com/app")
    monkeypatch.setenv("EXPO_PUBLIC_PRIVACY_URL", "https://example.com/app-privacy")
    monkeypatch.setenv("COCOLON_SUBSCRIPTION_PRIVACY_URL", "https://example.com/server")
    merged = catalog._merge_settings({"support_url": " ", "privacy_url": None})
    assert merged["terms_url"] == "https://example.com/app"
    assert merged["privacy_url"] == "https://example.com/server"
    assert merged["support_url"] == "https://emlis.app/support"
    assert catalog._merge_settings({"terms_url": "https://example.com/runtime"})["terms_url"] == "https://example.com/runtime"
