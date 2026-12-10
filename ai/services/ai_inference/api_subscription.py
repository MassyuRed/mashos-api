# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from active_users_store import touch_active_user
from api_stripe_web import register_stripe_web_routes
from api_emotion_submit import _extract_bearer_token, _resolve_user_id_from_token
from client_compat import extract_client_meta
from subscription import SubscriptionTier, normalize_subscription_tier
from subscription_bootstrap_store import (
    build_subscription_bootstrap,
    can_test_plus_during_sale_hold,
    resolve_plan_code_for_purchase,
)
from subscription_config import get_apple_try_sandbox, is_ios_review_checkout_owner, is_test_checkout_owner
from subscription_projection import (
    CanonicalSubscriptionState,
    PurchaseOwnershipConflictError,
    PurchaseReconciliationRetry,
    TestPurchaseNotAllowedError,
    VerifiedPurchase,
    build_subscription_state,
    clean_optional_str,
    find_entitlement_by_store_ref,
    find_purchase_claim,
    normalize_plan_code,
    parse_iso_ts,
    persist_verified_purchase,
    plan_code_from_android_purchase,
    plan_code_from_product_id,
    project_profile_tier,
)
from subscription_store import downgrade_legacy_subscription_to_free
from subscription_verifier_android import (
    AndroidVerificationConfigError,
    AndroidVerificationError,
    AndroidVerificationInactive,
    acknowledge_android_subscription,
    is_android_verification_configured,
    verify_android_subscription,
)
from subscription_verifier_ios import (
    IOSVerificationConfigError,
    IOSVerificationError,
    IOSVerificationInactive,
    is_ios_verification_configured,
    verify_ios_subscription,
)

logger = logging.getLogger("subscription_api")

ENTITLEMENT_STATUS_NONE = "none"


class SubscriptionMeResponse(BaseModel):
    user_id: str = Field(..., description="Supabase user id")
    subscription_tier: str = Field(..., description="free | plus | premium")
    allowed_myprofile_modes: list[str] = Field(..., description="Allowed MyProfile modes for the tier")
    allowed_self_structure_modes: list[str] = Field(..., description="Allowed Self Structure modes for the tier")
    plan_code: Optional[str] = Field(default=None, description="plus | premium | null")
    entitlement_status: str = Field(default=ENTITLEMENT_STATUS_NONE, description="Canonical entitlement status")
    expires_at: Optional[str] = Field(default=None, description="ISO datetime when the entitlement expires")
    auto_renew: bool = Field(default=False, description="Whether auto renew is currently enabled")
    store: Optional[str] = Field(default=None, description="ios | android | null")
    product_id: Optional[str] = Field(default=None, description="Current product id when known")
    can_downgrade_to_free: bool = Field(default=False, description="Whether this tier can be released in the app")


class SubscriptionUpdateRequest(BaseModel):
    platform: Optional[str] = Field(default=None, description="android | ios")
    product_id: Optional[str] = Field(default=None, description="IAP product id")
    base_plan_id: Optional[str] = Field(default=None, description="Android base plan id")
    purchase_token: Optional[str] = Field(default=None, description="Android purchaseToken")
    transaction_receipt: Optional[str] = Field(default=None, description="iOS receipt / Android raw receipt")
    transaction_id: Optional[str] = Field(default=None, description="iOS transaction id")
    subscription_tier: Optional[str] = Field(default=None, description="free | plus | premium")
    test_checkout: bool = False


class SubscriptionUpdateResponse(BaseModel):
    user_id: str = Field(..., description="Supabase user id")
    subscription_tier: str = Field(..., description="free | plus | premium")
    allowed_myprofile_modes: list[str] = Field(..., description="Allowed MyProfile modes for the tier")
    allowed_self_structure_modes: list[str] = Field(..., description="Allowed Self Structure modes for the tier")
    plan_code: Optional[str] = Field(default=None, description="plus | premium | null")
    entitlement_status: str = Field(default=ENTITLEMENT_STATUS_NONE, description="Canonical entitlement status")
    expires_at: Optional[str] = Field(default=None, description="ISO datetime when the entitlement expires")
    auto_renew: bool = Field(default=False, description="Whether auto renew is currently enabled")
    store: Optional[str] = Field(default=None, description="ios | android | null")
    product_id: Optional[str] = Field(default=None, description="Resolved product id when known")
    can_downgrade_to_free: bool = Field(default=False, description="Whether this tier can be released in the app")
    updated: bool = Field(..., description="True if the projection ran successfully")
    verification: str = Field(..., description="verification / sync mode")


class SubscriptionBootstrapLinks(BaseModel):
    terms_url: Optional[str] = None
    privacy_url: Optional[str] = None
    support_url: Optional[str] = None


class SubscriptionBootstrapPolicy(BaseModel):
    restore_enabled: bool = True
    manage_enabled: bool = True
    ios_manage_url: Optional[str] = None
    android_manage_mode: Optional[str] = None
    android_package_name: Optional[str] = None
    review_notice: Optional[str] = None


class SubscriptionBootstrapPlan(BaseModel):
    visible: bool = True
    purchasable: bool = False
    launch_stage: str = "hidden"
    title: str
    price_label: Optional[str] = None
    subtitle: Optional[str] = None
    features: list[str] = Field(default_factory=list)
    note_lines: list[str] = Field(default_factory=list)
    cta_label: Optional[str] = None
    recommended: bool = False
    purchase_product_id: Dict[str, Optional[str]] = Field(default_factory=dict)
    recognized_product_ids: Dict[str, list[str]] = Field(default_factory=dict)
    purchase_base_plan_id: Dict[str, Optional[str]] = Field(default_factory=dict)
    recognized_base_plan_ids: Dict[str, list[str]] = Field(default_factory=dict)
    emlis_ai: Optional[Dict[str, Any]] = None


class SubscriptionBootstrapResponse(BaseModel):
    sales_enabled: bool = True
    client_sales_enabled: bool = True
    client_sales_disabled_reason: Optional[str] = None
    links: SubscriptionBootstrapLinks = Field(default_factory=SubscriptionBootstrapLinks)
    policy: SubscriptionBootstrapPolicy = Field(default_factory=SubscriptionBootstrapPolicy)
    plans: Dict[str, SubscriptionBootstrapPlan] = Field(default_factory=dict)




# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}



def _split_env_list(name: str) -> list[str]:
    raw = os.getenv(name, "")
    if not raw:
        return []
    return [s.strip() for s in raw.split(",") if s.strip()]



def _user_in_unverified_allowlist(user_id: str) -> bool:
    uid = str(user_id or "").strip()
    if not uid:
        return False
    allow = set(_split_env_list("COCOLON_IAP_ALLOW_UNVERIFIED_USER_IDS"))
    return uid in allow



def _normalize_platform(platform: Optional[str]) -> Optional[str]:
    plat = str(platform or "").strip().lower()
    if plat in {"ios", "android"}:
        return plat
    return None



def _store_verification_ready(platform: Optional[str]) -> bool:
    if platform == "ios":
        return is_ios_verification_configured()
    if platform == "android":
        return is_android_verification_configured()
    return is_ios_verification_configured() and is_android_verification_configured()


async def _test_checkout_available(user_id: str, platform: Optional[str]) -> bool:
    if not platform or not is_test_checkout_owner(user_id, platform=platform) or not _store_verification_ready(platform):
        return False
    if platform == "ios" and not get_apple_try_sandbox():
        return False
    return await can_test_plus_during_sale_hold()


def _receipt_fingerprint(receipt: Optional[str]) -> Optional[str]:
    raw = str(receipt or "").strip()
    if not raw:
        return None
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]
    return f"receiptsha256:{digest}"



def _infer_platform_from_request(req: SubscriptionUpdateRequest) -> Optional[str]:
    plat = _normalize_platform(req.platform)
    if plat:
        return plat
    if clean_optional_str(req.purchase_token):
        return "android"
    if clean_optional_str(req.transaction_id) or clean_optional_str(req.transaction_receipt):
        return "ios"
    return None



def _resolve_plan_code_from_request(req: SubscriptionUpdateRequest) -> Optional[str]:
    explicit = normalize_plan_code(req.subscription_tier)
    if explicit:
        return explicit

    platform = _infer_platform_from_request(req)
    if platform == "android":
        plan = plan_code_from_android_purchase(req.product_id, req.base_plan_id)
    else:
        plan = plan_code_from_product_id(platform, req.product_id)
    return normalize_plan_code(plan)


def _resolve_tier_from_request(req: SubscriptionUpdateRequest) -> SubscriptionTier:
    plan = _resolve_plan_code_from_request(req)
    if plan == SubscriptionTier.PLUS.value:
        return SubscriptionTier.PLUS
    if plan == SubscriptionTier.PREMIUM.value:
        return SubscriptionTier.PREMIUM
    return SubscriptionTier.FREE


def _resolve_request_refs(req: SubscriptionUpdateRequest) -> tuple[str, Optional[str], Optional[str], Optional[str], str]:
    platform = _infer_platform_from_request(req)
    if not platform:
        raise HTTPException(status_code=400, detail={"code": "platform_missing", "message": "platform (ios/android) could not be resolved from the purchase payload."})

    purchase_token = clean_optional_str(req.purchase_token)
    transaction_id = clean_optional_str(req.transaction_id)
    original_transaction_id = None

    if platform == "android":
        store_ref = purchase_token
    else:
        store_ref = transaction_id or _receipt_fingerprint(req.transaction_receipt)

    store_ref = clean_optional_str(store_ref)
    if not store_ref:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "store_ref_missing",
                "message": "A stable store reference is required. Send purchase_token for Android, or transaction_id for iOS.",
            },
        )

    return platform, purchase_token, transaction_id, original_transaction_id, store_ref



def _storage_payload(req: SubscriptionUpdateRequest, *, plan_code: Optional[str], store_ref: Optional[str]) -> Dict[str, Any]:
    return {
        "platform": _infer_platform_from_request(req),
        "product_id": clean_optional_str(req.product_id),
        "base_plan_id": clean_optional_str(req.base_plan_id),
        "subscription_tier_hint": clean_optional_str(req.subscription_tier),
        "plan_code": normalize_plan_code(plan_code),
        "purchase_token_present": bool(clean_optional_str(req.purchase_token)),
        "transaction_receipt_present": bool(clean_optional_str(req.transaction_receipt)),
        "transaction_receipt_fingerprint": _receipt_fingerprint(req.transaction_receipt),
        "transaction_id": clean_optional_str(req.transaction_id),
        "store_ref": clean_optional_str(store_ref),
    }



def _verification_mode_for_user(user_id: str) -> tuple[bool, Optional[str]]:
    if _env_flag("COCOLON_IAP_ALLOW_UNVERIFIED", default=False):
        return True, "unverified_dev"
    if _user_in_unverified_allowlist(user_id):
        return True, "unverified_dev_user_allowlist"
    return False, None



def _http_detail(code: str, message: str, **extra: Any) -> Dict[str, Any]:
    payload = {"code": code, "message": message}
    payload.update({k: v for k, v in extra.items() if v is not None})
    return payload



def _snapshot_wire_dict(snapshot: CanonicalSubscriptionState) -> Dict[str, Any]:
    payload = dict(snapshot.as_dict())
    payload["allowed_self_structure_modes"] = list(snapshot.allowed_myprofile_modes)
    return payload


def _response_from_snapshot(snapshot: CanonicalSubscriptionState, *, updated: bool, verification: str) -> SubscriptionUpdateResponse:
    return SubscriptionUpdateResponse(
        **_snapshot_wire_dict(snapshot),
        updated=updated,
        verification=verification,
    )


def _snapshot_needs_store_refresh(snapshot: CanonicalSubscriptionState) -> bool:
    store = _normalize_platform(snapshot.store)
    store_ref = clean_optional_str(getattr(snapshot, "store_ref", None))
    if not store or not store_ref:
        return False

    expires_ts = parse_iso_ts(snapshot.expires_at)
    if expires_ts <= 0:
        return True
    return expires_ts <= datetime.now(timezone.utc).timestamp()


async def _refresh_expired_subscription_from_store(
    user_id: str,
    snapshot: CanonicalSubscriptionState,
) -> CanonicalSubscriptionState:
    if not _snapshot_needs_store_refresh(snapshot):
        return snapshot

    store = _normalize_platform(snapshot.store)
    store_ref = clean_optional_str(getattr(snapshot, "store_ref", None))
    if not store or not store_ref:
        return snapshot

    verified_purchase: Optional[VerifiedPurchase] = None
    try:
        if store == "android":
            if not is_android_verification_configured():
                return snapshot
            try:
                verified_purchase = await verify_android_subscription(
                    purchase_token=store_ref,
                    product_id=clean_optional_str(snapshot.product_id),
                )
            except AndroidVerificationInactive as exc:
                verified_purchase = exc.verified_purchase
        elif store == "ios":
            if not is_ios_verification_configured():
                return snapshot
            try:
                verified_purchase = await verify_ios_subscription(
                    transaction_id=store_ref,
                    product_id=clean_optional_str(snapshot.product_id),
                    sandbox_only=is_ios_review_checkout_owner(user_id),
                )
            except IOSVerificationInactive as exc:
                verified_purchase = exc.verified_purchase
    except Exception as exc:
        logger.warning("Subscription store refresh failed before profile projection: %s", exc)
        return snapshot

    if verified_purchase is None:
        return snapshot

    try:
        return await persist_verified_purchase(user_id=user_id, verified_purchase=verified_purchase)
    except PurchaseOwnershipConflictError as exc:
        logger.warning("Subscription store refresh found an ownership conflict: %s", exc)
    except Exception as exc:
        logger.warning("Subscription store refresh persist failed: %s", exc)
    return snapshot


async def _project_subscription_state_for_read(user_id: str) -> CanonicalSubscriptionState:
    snapshot = await build_subscription_state(user_id)
    snapshot = await _refresh_expired_subscription_from_store(user_id, snapshot)
    try:
        return await project_profile_tier(user_id)
    except Exception as exc:
        logger.warning("Subscription read projection failed: %s", exc)
        return await build_subscription_state(user_id)


async def _verify_purchase_or_raise(
    req: SubscriptionUpdateRequest, *, store: str, ios_sandbox_only: bool,
) -> VerifiedPurchase:
    if store == "android":
        if not clean_optional_str(req.purchase_token):
            raise HTTPException(status_code=400, detail=_http_detail("purchase_token_missing", "purchase_token is required for Android verification."))
        try:
            return await verify_android_subscription(
                purchase_token=str(req.purchase_token),
                product_id=clean_optional_str(req.product_id),
            )
        except AndroidVerificationConfigError as exc:
            raise HTTPException(status_code=503, detail=_http_detail("verification_unavailable", str(exc))) from exc
        except AndroidVerificationError as exc:
            raise HTTPException(status_code=503, detail=_http_detail("verification_failed", str(exc))) from exc

    if not clean_optional_str(req.transaction_id):
        raise HTTPException(
            status_code=400,
            detail=_http_detail(
                "transaction_id_missing",
                "transaction_id is required for iOS verification. Update the client to send transactionId from StoreKit.",
            ),
        )
    try:
        return await verify_ios_subscription(
            transaction_id=str(req.transaction_id),
            product_id=clean_optional_str(req.product_id),
            sandbox_only=ios_sandbox_only,
        )
    except IOSVerificationConfigError as exc:
        raise HTTPException(status_code=503, detail=_http_detail("verification_unavailable", str(exc))) from exc
    except IOSVerificationError as exc:
        raise HTTPException(status_code=503, detail=_http_detail("verification_failed", str(exc))) from exc


async def _persist_or_conflict(user_id: str, verified_purchase: VerifiedPurchase) -> CanonicalSubscriptionState:
    try:
        return await persist_verified_purchase(user_id=user_id, verified_purchase=verified_purchase)
    except TestPurchaseNotAllowedError as exc:
        raise HTTPException(
            status_code=403,
            detail=_http_detail("test_purchase_not_allowed", str(exc)),
        ) from exc
    except PurchaseOwnershipConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail=_http_detail("purchase_already_claimed", str(exc)),
        ) from exc
    except PurchaseReconciliationRetry as exc:
        raise HTTPException(
            status_code=503,
            detail=_http_detail("subscription_verification_retry", "The subscription changed during verification. Please retry."),
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Subscription reconciliation failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail=_http_detail(
                "runtime_persist_failed",
                "Unable to save the subscription state at this time.",
            ),
        ) from exc


# ---------------------------------------------------------------------------
# Route registration
# ---------------------------------------------------------------------------


def register_subscription_routes(app: FastAPI) -> None:
    register_stripe_web_routes(app)

    @app.get("/subscription/bootstrap", response_model=SubscriptionBootstrapResponse)
    async def subscription_bootstrap(request: Request) -> SubscriptionBootstrapResponse:
        client_meta = extract_client_meta(request.headers)
        bundle = await build_subscription_bootstrap(client_meta=client_meta)
        platform = _normalize_platform(client_meta.get("platform"))
        if bundle["client_sales_enabled"] and not _store_verification_ready(platform):
            bundle["client_sales_enabled"] = False
            bundle["client_sales_disabled_reason"] = "現在、サブスクリプションのお申し込みを受け付けていません。"
            for plan in bundle["plans"].values():
                plan["purchasable"] = False
        return SubscriptionBootstrapResponse(**bundle)

    @app.get("/subscription/test-checkout")
    async def subscription_test_checkout(
        request: Request,
        response: Response,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> Dict[str, bool]:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vary"] = "Authorization, X-Platform"
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            return {"enabled": False}
        user_id = await _resolve_user_id_from_token(access_token)
        platform = _normalize_platform(extract_client_meta(request.headers).get("platform"))
        return {"enabled": await _test_checkout_available(user_id, platform)}

    @app.get("/subscription/me", response_model=SubscriptionMeResponse)
    async def subscription_me(
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> SubscriptionMeResponse:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        user_id = await _resolve_user_id_from_token(access_token)
        try:
            snapshot = await _project_subscription_state_for_read(user_id)
        except Exception as exc:
            logger.warning("Subscription status read failed: %s", type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail=_http_detail("subscription_status_unavailable", "Unable to read the subscription state at this time."),
            ) from exc
        return SubscriptionMeResponse(**_snapshot_wire_dict(snapshot))

    @app.post("/subscription/downgrade-to-free", response_model=SubscriptionMeResponse)
    async def subscription_downgrade_to_free(
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> SubscriptionMeResponse:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        user_id = await _resolve_user_id_from_token(access_token)
        try:
            result = await downgrade_legacy_subscription_to_free(user_id)
        except Exception as exc:
            logger.warning("Subscription downgrade failed: %s", type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail=_http_detail("subscription_change_unavailable", "Unable to change plans at this time."),
            ) from exc

        if result == "profile_missing":
            raise HTTPException(status_code=404, detail=_http_detail("profile_missing", "Profile was not found."))

        if result == "store_managed":
            raise HTTPException(
                status_code=409,
                detail=_http_detail("subscription_store_managed", "Manage this subscription on its original store."),
            )

        # A store purchase verified concurrently takes precedence over the app-managed plan.
        snapshot = await build_subscription_state(user_id)
        if snapshot.subscription_tier != SubscriptionTier.FREE.value:
            raise HTTPException(
                status_code=409,
                detail=_http_detail("subscription_store_managed", "Manage this subscription on its original store."),
            )
        await touch_active_user(
            user_id, activity="subscription/downgrade-to-free", subscription_tier=SubscriptionTier.FREE.value, force=True,
        )
        return SubscriptionMeResponse(**_snapshot_wire_dict(snapshot))

    @app.post("/subscription/update", response_model=SubscriptionUpdateResponse)
    async def subscription_update(
        req: SubscriptionUpdateRequest,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> SubscriptionUpdateResponse:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        user_id = await _resolve_user_id_from_token(access_token)

        if not (req.purchase_token or req.transaction_receipt or req.transaction_id):
            raise HTTPException(
                status_code=400,
                detail=_http_detail(
                    "purchase_proof_missing",
                    "purchase_token (Android), transaction_id (iOS), or transaction_receipt is required",
                ),
            )

        store, purchase_token, transaction_id, original_transaction_id, store_ref = _resolve_request_refs(req)
        if req.test_checkout and not await _test_checkout_available(user_id, store):
            raise HTTPException(
                status_code=403,
                detail=_http_detail("test_purchase_not_allowed", "Store test checkout is unavailable."),
            )

        desired_tier = _resolve_tier_from_request(req)
        desired_plan_code = normalize_plan_code(
            desired_tier.value if desired_tier in (SubscriptionTier.PLUS, SubscriptionTier.PREMIUM) else None
        )
        if desired_tier not in (SubscriptionTier.PLUS, SubscriptionTier.PREMIUM) or not desired_plan_code:
            runtime_plan_code = await resolve_plan_code_for_purchase(
                store,
                req.product_id,
                req.base_plan_id,
            )
            runtime_plan_code = normalize_plan_code(runtime_plan_code)
            if runtime_plan_code == SubscriptionTier.PLUS.value:
                desired_tier = SubscriptionTier.PLUS
                desired_plan_code = runtime_plan_code
            elif runtime_plan_code == SubscriptionTier.PREMIUM.value:
                desired_tier = SubscriptionTier.PREMIUM
                desired_plan_code = runtime_plan_code

        raw_payload = _storage_payload(req, plan_code=desired_plan_code, store_ref=store_ref)
        verification_mode = ""

        verifier_available = _store_verification_ready(store)

        if verifier_available:
            try:
                verified_purchase = await _verify_purchase_or_raise(
                    req, store=store,
                    ios_sandbox_only=store == "ios" and (req.test_checkout or is_ios_review_checkout_owner(user_id)),
                )
            except (AndroidVerificationInactive, IOSVerificationInactive) as exc:
                purchase = exc.verified_purchase
                if req.test_checkout and not purchase.is_test_purchase:
                    raise HTTPException(
                        status_code=422,
                        detail=_http_detail("test_purchase_required", "The store did not verify a test purchase."),
                    ) from exc
                await _persist_or_conflict(user_id, purchase)
                raise HTTPException(
                    status_code=422,
                    detail=_http_detail(
                        exc.code,
                        exc.message,
                        entitlement_status=purchase.status,
                        plan_code=purchase.plan_code,
                        product_id=purchase.product_id,
                        expires_at=purchase.expires_at,
                    ),
                ) from exc

            if req.test_checkout and not verified_purchase.is_test_purchase:
                raise HTTPException(
                    status_code=422,
                    detail=_http_detail("test_purchase_required", "The store did not verify a test purchase."),
                )
            snapshot = await _persist_or_conflict(user_id, verified_purchase)
            verification_mode = f"{store}_store_verification"

            if store == "android" and verified_purchase.needs_acknowledge and verified_purchase.purchase_token and verified_purchase.product_id:
                try:
                    await acknowledge_android_subscription(
                        purchase_token=verified_purchase.purchase_token,
                        product_id=verified_purchase.product_id,
                    )
                except Exception as exc:
                    logger.warning("Android acknowledge failed: %s", exc)

        else:
            try:
                existing_claim = await find_purchase_claim(
                    store=store,
                    purchase_token=purchase_token,
                    transaction_id=transaction_id,
                    original_transaction_id=original_transaction_id,
                )
            except Exception as exc:
                logger.warning("Failed to query purchase claims: %s", exc)
                existing_claim = None

            existing_entitlement = None
            try:
                existing_entitlement = await find_entitlement_by_store_ref(store, store_ref)
            except Exception as exc:
                logger.warning("Failed to query entitlements by store_ref: %s", exc)

            if existing_claim and clean_optional_str(existing_claim.get("user_id")) not in {None, user_id}:
                raise HTTPException(status_code=409, detail=_http_detail("purchase_already_claimed", "This purchase is already linked to another Cocolon account."))
            if existing_entitlement and clean_optional_str(existing_entitlement.get("user_id")) not in {None, user_id}:
                raise HTTPException(status_code=409, detail=_http_detail("purchase_already_claimed", "This purchase entitlement is already linked to another Cocolon account."))

            if existing_claim or existing_entitlement:
                snapshot = await project_profile_tier(user_id)
                verification_mode = "existing_entitlement_projection"
            else:
                if desired_tier not in (SubscriptionTier.PLUS, SubscriptionTier.PREMIUM) or not desired_plan_code:
                    raise HTTPException(
                        status_code=422,
                        detail=_http_detail(
                            "tier_resolution_failed",
                            "Could not resolve a paid subscription tier from the purchase payload.",
                        ),
                    )

                allow_unverified, dev_mode = _verification_mode_for_user(user_id)
                if not allow_unverified:
                    raise HTTPException(
                        status_code=503,
                        detail=_http_detail(
                            "verification_unavailable",
                            "IAP verification is not configured. Finish the store-verification phase for production, or enable the explicit dev allowlist for local sync.",
                        ),
                    )

                verified_purchase = VerifiedPurchase(
                    store=store,
                    product_id=clean_optional_str(req.product_id) or clean_optional_str(desired_plan_code) or "",
                    plan_code=desired_plan_code,
                    status="active",
                    verification_status="verified",
                    store_ref=store_ref,
                    base_plan_id=clean_optional_str(req.base_plan_id) if store == "android" else None,
                    purchase_token=purchase_token,
                    transaction_id=transaction_id,
                    original_transaction_id=original_transaction_id,
                    starts_at=datetime.now(timezone.utc).isoformat(),
                    expires_at=None,
                    auto_renew=False,
                    source=f"subscription_update_{dev_mode or 'unverified_dev'}",
                    raw_payload=raw_payload,
                    app_user_id_hint=user_id,
                    needs_acknowledge=False,
                )
                snapshot = await _persist_or_conflict(user_id, verified_purchase)
                verification_mode = dev_mode or "unverified_dev"

        try:
            await touch_active_user(
                user_id,
                activity="subscription/update",
                subscription_tier=snapshot.subscription_tier,
                force=True,
            )
        except Exception:
            pass

        return _response_from_snapshot(snapshot, updated=True, verification=verification_mode or "unknown")

