from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import os
from typing import Any

from appstoreserverlibrary.models.Environment import Environment
from appstoreserverlibrary.signed_data_verifier import (
    SignedDataVerifier,
    VerificationException,
    VerificationStatus,
)
from cattrs.errors import BaseValidationError
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding
from fastapi import HTTPException

from subscription_config import get_apple_bundle_id, get_apple_try_sandbox
from subscription_projection import clean_optional_str
from subscription_verifier_ios import decode_apple_jws_payload


APPLE_NOTIFICATION_APP_ID_ENV = "COCOLON_IAP_APPLE_APP_ID"
APPLE_TRUST_ROOTS_PATH = Path(__file__).with_name("subscription_apple_trust_roots.pem")


def apple_notification_app_id() -> int | None:
    try:
        app_id = int(os.getenv(APPLE_NOTIFICATION_APP_ID_ENV, ""))
    except ValueError:
        return None
    return app_id if app_id > 0 else None


@lru_cache(maxsize=1)
def _apple_trust_roots() -> tuple[bytes, ...]:
    return tuple(
        certificate.public_bytes(Encoding.DER)
        for certificate in x509.load_pem_x509_certificates(APPLE_TRUST_ROOTS_PATH.read_bytes())
    )


@lru_cache(maxsize=4)
def _get_signed_data_verifier(environment: Environment, bundle_id: str, app_id: int | None) -> SignedDataVerifier:
    return SignedDataVerifier(list(_apple_trust_roots()), True, environment, bundle_id, app_id)


def verify_apple_sandbox_transaction_signature(*, signed_tx: str, bundle_id: str) -> None:
    verifier = _get_signed_data_verifier(Environment.SANDBOX, bundle_id, None)
    verifier.verify_and_decode_signed_transaction(signed_tx)


def is_apple_sandbox_notification(outer: dict[str, Any]) -> bool:
    for key in ("data", "summary", "appData"):
        fields = outer.get(key)
        if isinstance(fields, dict):
            return fields.get("environment") == Environment.SANDBOX.value
    fields = outer.get("externalPurchaseToken")
    return isinstance(fields, dict) and str(fields.get("externalPurchaseId") or "").startswith("SANDBOX")


def decode_verified_apple_notification(
    payload: dict[str, Any],
) -> tuple[str, str, dict[str, Any], dict[str, Any], dict[str, Any]]:
    signed_payload = clean_optional_str(payload.get("signedPayload"))
    if not signed_payload:
        raise HTTPException(status_code=401, detail="Unauthorized webhook")
    outer = decode_apple_jws_payload(signed_payload)
    if not isinstance(outer, dict) or not outer:
        raise HTTPException(status_code=401, detail="Unauthorized webhook")

    # The unverified envelope only selects a verifier. Apple checks the
    # environment, bundle and production app ID again on the verified payload.
    sandbox = is_apple_sandbox_notification(outer)
    if sandbox and not get_apple_try_sandbox():
        raise HTTPException(status_code=401, detail="Unauthorized webhook")
    environment = Environment.SANDBOX if sandbox else Environment.PRODUCTION
    app_id = None if sandbox else apple_notification_app_id()
    try:
        if not sandbox and app_id is None:
            raise ValueError("Apple webhook app ID is not configured.")
        verifier = _get_signed_data_verifier(environment, get_apple_bundle_id(), app_id)
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=503, detail="Apple webhook authentication is not configured.") from exc

    tx_payload, renewal_payload = {}, {}
    try:
        notification = verifier.verify_and_decode_notification(signed_payload)
        if notification.data and notification.data.signedTransactionInfo:
            tx = notification.data.signedTransactionInfo
            verifier.verify_and_decode_signed_transaction(tx)
            tx_payload = decode_apple_jws_payload(tx)
        if notification.data and notification.data.signedRenewalInfo:
            renewal = notification.data.signedRenewalInfo
            verifier.verify_and_decode_renewal_info(renewal)
            renewal_payload = decode_apple_jws_payload(renewal)
    except VerificationException as exc:
        if exc.status == VerificationStatus.RETRYABLE_VERIFICATION_FAILURE:
            raise HTTPException(status_code=503, detail="Apple webhook authentication is temporarily unavailable.") from exc
        raise HTTPException(status_code=401, detail="Unauthorized webhook") from exc
    except BaseValidationError as exc:
        raise HTTPException(status_code=401, detail="Unauthorized webhook") from exc

    event_id = clean_optional_str(notification.notificationUUID)
    if not event_id:
        raise HTTPException(status_code=400, detail="Apple notification has no event ID.")
    notification_type = clean_optional_str(notification.rawNotificationType) or "notification"
    subtype = clean_optional_str(notification.rawSubtype)
    event_type = f"{notification_type}.{subtype}" if subtype else notification_type
    return event_id, event_type, outer, tx_payload, renewal_payload
