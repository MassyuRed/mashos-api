# -*- coding: utf-8 -*-
from __future__ import annotations

import base64
import json
import logging
import os
from secrets import compare_digest
from typing import Any, Dict, NoReturn, Optional

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from google.auth import exceptions as google_auth_exceptions
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token

from subscription_projection import (
    PurchaseOwnershipConflictError,
    TestPurchaseNotAllowedError,
    clean_optional_str,
    log_store_notification,
    mark_store_notification_processed,
    persist_verified_purchase,
    resolve_user_id_for_purchase,
)
from subscription_verifier_android import (
    AndroidVerificationInactive,
    acknowledge_android_subscription,
    is_android_verification_configured,
    verify_android_subscription,
)
from subscription_verifier_ios import (
    IOSVerificationInactive,
    is_ios_verification_configured,
    verify_ios_subscription,
)
from subscription_webhooks_apple import decode_verified_apple_notification, is_apple_sandbox_notification

logger = logging.getLogger("subscription_webhooks")

GOOGLE_PUBSUB_AUDIENCE_ENV = "COCOLON_IAP_GOOGLE_PUBSUB_AUDIENCE"
GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL_ENV = "COCOLON_IAP_GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL"
GOOGLE_RELAY_BEARER_ENV = "COCOLON_IAP_GOOGLE_WEBHOOK_BEARER"
GOOGLE_VOIDED_PRODUCT_TYPE_SUBSCRIPTION = 1


async def _read_json_body(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
        return body if isinstance(body, dict) else {}
    except Exception:
        return {}



async def _retry_notification(notification_id: Any, reason: str) -> NoReturn:
    await mark_store_notification_processed(notification_id, processed=False, error_message=reason)
    raise HTTPException(status_code=503, detail="Store notification processing is temporarily unavailable.")


async def _authenticate_google_webhook(header_value: Optional[str]) -> None:
    relay_token = clean_optional_str(os.getenv(GOOGLE_RELAY_BEARER_ENV))
    audience = clean_optional_str(os.getenv(GOOGLE_PUBSUB_AUDIENCE_ENV))
    email = clean_optional_str(os.getenv(GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL_ENV))
    if not relay_token and not (audience and email):
        raise HTTPException(status_code=503, detail="Google webhook authentication is not configured.")

    scheme, _, token = (header_value or "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="Unauthorized webhook")
    if relay_token and compare_digest(token.encode("utf-8"), relay_token.encode("utf-8")):
        return
    if not (audience and email):
        raise HTTPException(status_code=401, detail="Unauthorized webhook")

    try:
        claims = await run_in_threadpool(id_token.verify_oauth2_token, token, GoogleAuthRequest(), audience)
    except google_auth_exceptions.TransportError as exc:
        raise HTTPException(status_code=503, detail="Google webhook authentication is temporarily unavailable.") from exc
    except (google_auth_exceptions.GoogleAuthError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Unauthorized webhook") from exc
    if claims.get("email") != email or claims.get("email_verified") is not True:
        raise HTTPException(status_code=401, detail="Unauthorized webhook")


def _decode_google_pubsub_message(payload: Dict[str, Any]) -> tuple[str, str, Dict[str, Any]]:
    message = payload.get("message") if isinstance(payload.get("message"), dict) else {}
    message_id = clean_optional_str(message.get("messageId")) or clean_optional_str(payload.get("messageId")) or "google-webhook"
    raw_data = clean_optional_str(message.get("data"))
    decoded: Dict[str, Any] = {}
    if raw_data:
        try:
            padded = raw_data + ("=" * (-len(raw_data) % 4))
            decoded = json.loads(base64.b64decode(padded).decode("utf-8"))
            if not isinstance(decoded, dict):
                decoded = {}
        except Exception:
            decoded = {}
    elif isinstance(payload.get("developerNotification"), dict):
        decoded = payload
    subscription_notification = decoded.get("subscriptionNotification") if isinstance(decoded.get("subscriptionNotification"), dict) else {}
    if isinstance(decoded.get("voidedPurchaseNotification"), dict):
        event_type = "voidedPurchaseNotification"
    else:
        event_type = clean_optional_str(subscription_notification.get("notificationType")) or "subscriptionNotification"
    return message_id, event_type, decoded



def register_subscription_webhook_routes(app: FastAPI) -> None:
    @app.post("/subscription/webhooks/google")
    async def google_subscription_webhook(
        request: Request,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> Dict[str, Any]:
        await _authenticate_google_webhook(authorization)
        payload = await _read_json_body(request)
        event_id, event_type, decoded = _decode_google_pubsub_message(payload)
        notification = await log_store_notification(
            store="android",
            event_id=event_id,
            event_type=event_type,
            payload=decoded or payload,
        )

        if bool(notification.get("processed")):
            return {"ok": True, "duplicate": True}

        try:
            sub_n = decoded.get("subscriptionNotification") if isinstance(decoded.get("subscriptionNotification"), dict) else {}
            purchase_token = clean_optional_str(sub_n.get("purchaseToken"))
            product_id = clean_optional_str(sub_n.get("subscriptionId"))
            voided = decoded.get("voidedPurchaseNotification")
            if not purchase_token and isinstance(voided, dict) and voided.get("productType") == GOOGLE_VOIDED_PRODUCT_TYPE_SUBSCRIPTION:
                # A refunded renewal can belong to an older order on the same token.
                # Always re-read Play's current state before updating entitlement.
                purchase_token = clean_optional_str(voided.get("purchaseToken"))
            if not purchase_token:
                await mark_store_notification_processed(notification.get("id"), processed=True, error_message="no_purchase_token")
                return {"ok": True, "logged_only": True}

            if not is_android_verification_configured():
                await _retry_notification(notification.get("id"), "google_verification_not_configured")

            try:
                verified = await verify_android_subscription(purchase_token=purchase_token, product_id=product_id)
            except AndroidVerificationInactive as exc:
                verified = exc.verified_purchase
            user_id = await resolve_user_id_for_purchase(
                store="android",
                purchase_token=verified.purchase_token,
                transaction_id=verified.transaction_id,
                original_transaction_id=verified.original_transaction_id,
                app_user_id_hint=verified.app_user_id_hint,
            )
            if not user_id:
                await mark_store_notification_processed(notification.get("id"), processed=True, error_message="no_user_mapping")
                return {"ok": True, "logged_only": True}

            await persist_verified_purchase(user_id=user_id, verified_purchase=verified)
            if verified.needs_acknowledge and verified.purchase_token and verified.product_id:
                await acknowledge_android_subscription(
                    purchase_token=verified.purchase_token,
                    product_id=verified.product_id,
                )

            await mark_store_notification_processed(notification.get("id"), processed=True)
            return {"ok": True, "processed": True}
        except PurchaseOwnershipConflictError as exc:
            await mark_store_notification_processed(notification.get("id"), processed=False, error_message=str(exc))
            return {"ok": True, "conflict": True}
        except TestPurchaseNotAllowedError:
            await mark_store_notification_processed(notification.get("id"), processed=True, error_message="test_purchase_not_allowed")
            return {"ok": True, "logged_only": True}
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Google webhook processing failed: %s", type(exc).__name__)
            await _retry_notification(notification.get("id"), "processing_failed")

    async def process_apple_subscription_webhook(request: Request, *, sandbox_only: bool) -> Dict[str, Any]:
        payload = await _read_json_body(request)
        event_id, event_type, outer, tx_payload, renewal_payload = await run_in_threadpool(
            decode_verified_apple_notification, payload,
        )
        sandbox_notification = is_apple_sandbox_notification(outer)
        if sandbox_only and not sandbox_notification:
            raise HTTPException(status_code=401, detail="Apple sandbox notification required.")
        notification = await log_store_notification(
            store="ios",
            event_id=event_id,
            event_type=event_type,
            payload={
                "outer": outer,
                "transaction_info": tx_payload,
                "renewal_info": renewal_payload,
            },
        )

        if bool(notification.get("processed")):
            return {"ok": True, "duplicate": True}

        try:
            transaction_id = clean_optional_str(tx_payload.get("originalTransactionId")) or clean_optional_str(tx_payload.get("transactionId"))
            product_id = clean_optional_str(tx_payload.get("productId"))
            if not transaction_id:
                await mark_store_notification_processed(notification.get("id"), processed=True, error_message="no_transaction_id")
                return {"ok": True, "logged_only": True}

            if not is_ios_verification_configured():
                await _retry_notification(notification.get("id"), "ios_verification_not_configured")

            try:
                verified = await verify_ios_subscription(
                    transaction_id=transaction_id, product_id=product_id, sandbox_only=sandbox_notification,
                )
            except IOSVerificationInactive as exc:
                verified = exc.verified_purchase
            if sandbox_notification and not verified.is_test_purchase:
                raise TestPurchaseNotAllowedError("The Apple sandbox receipt did not match the notification.")

            user_id = await resolve_user_id_for_purchase(
                store="ios",
                purchase_token=None,
                transaction_id=verified.transaction_id,
                original_transaction_id=verified.original_transaction_id,
                app_user_id_hint=verified.app_user_id_hint,
            )
            if not user_id:
                await mark_store_notification_processed(notification.get("id"), processed=True, error_message="no_user_mapping")
                return {"ok": True, "logged_only": True}

            await persist_verified_purchase(user_id=user_id, verified_purchase=verified)
            await mark_store_notification_processed(notification.get("id"), processed=True)
            return {"ok": True, "processed": True}
        except PurchaseOwnershipConflictError as exc:
            await mark_store_notification_processed(notification.get("id"), processed=False, error_message=str(exc))
            return {"ok": True, "conflict": True}
        except TestPurchaseNotAllowedError:
            await mark_store_notification_processed(notification.get("id"), processed=True, error_message="test_purchase_not_allowed")
            return {"ok": True, "logged_only": True}
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Apple webhook processing failed: %s", type(exc).__name__)
            await _retry_notification(notification.get("id"), "processing_failed")

    @app.post("/subscription/webhooks/apple")
    async def apple_subscription_webhook(request: Request) -> Dict[str, Any]:
        return await process_apple_subscription_webhook(request, sandbox_only=False)

    @app.post("/subscription/webhooks/apple/sandbox")
    async def apple_sandbox_subscription_webhook(request: Request) -> Dict[str, Any]:
        return await process_apple_subscription_webhook(request, sandbox_only=True)
