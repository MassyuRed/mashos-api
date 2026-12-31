from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional

from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from api_emotion_submit import _extract_bearer_token, _resolve_user_id_from_token
from client_compat import extract_client_meta
from emlis_thread_config import read_enabled
from follow_content_visibility import follower_sharing_enabled
from piece_v2_runtime_control import (
    PIECE_PUBLICATION_FEATURES, PIECE_PUBLICATION_HEADER, piece_feature_flags_for_app,
    wants_piece_publication,
)

logger = logging.getLogger("api_app_bootstrap")


class AppBootstrapResponse(BaseModel):
    minimum_supported_version: Optional[str] = None
    recommended_version: Optional[str] = None
    maintenance_message: Optional[str] = None
    feature_flags: Dict[str, bool] = Field(default_factory=dict)
    client_meta: Dict[str, Optional[str]] = Field(default_factory=dict)


class AppStartupResponse(AppBootstrapResponse):
    timezone_name: Optional[str] = None
    startup: Dict[str, Any] = Field(default_factory=dict)


def _web_access_flags(app: Optional[FastAPI]) -> Dict[str, bool]:
    public_access = getattr(getattr(app, "state", None), "public_access_enabled", None)
    if public_access is None:
        return {}
    # Site announcement only. Account eligibility and current Stripe price
    # still require authenticated billing status and checkout validation.
    plus_sales = False
    registration = os.getenv("EMLIS_WEB_REGISTRATION_ENABLED", "true") == "true"
    if public_access is True or (public_access is False and registration
                                 and os.getenv("EMLIS_STRIPE_EARLY_PLUS_ENABLED") == "true"):
        from api_stripe_web import checkout_price_id, settings
        from emlis_private_access import WEB_ORIGIN

        config = settings()
        plus_sales = bool(config and config.livemode and config.origin == WEB_ORIGIN
                          and checkout_price_id(config, "plus"))
    # Capability marker for the operator's preflight, not an offer or entitlement.
    return {"public_access_enabled": public_access, "web_plus_sales_enabled": plus_sales,
            "web_registration_enabled": registration, "web_plus_early_supported": True}


def _feature_flags(app: Optional[FastAPI] = None, *, piece_publication: bool = False) -> Dict[str, bool]:
    piece_flags = piece_feature_flags_for_app(app)
    # Even an old browser with a publication header must not offer a post.
    piece_flags.update(dict.fromkeys(PIECE_PUBLICATION_FEATURES, False))
    piece_flags['piece_v2_image_source_enabled'] = piece_flags['piece_v2_preview_enabled']
    piece_flags['piece_v2_save_enabled'] = False
    piece_flags['piece_v2_preview_enabled'] = False
    return {
        **piece_flags,
        **_web_access_flags(app),
        "account_delete_enabled": True,
        "follower_sharing_enabled": follower_sharing_enabled(),
        "emlis_threads_enabled": read_enabled(),
        "myweb_mock_enabled": False,
        "subscription_sales_enabled": (os.getenv("EMLIS_NATIVE_SALES_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"} and (os.getenv("COCOLON_SUBSCRIPTION_SALES_ENABLED") or "true").strip().lower() in {"1", "true", "yes", "on"}),
    }


def _bootstrap_payload(*, client_meta: Optional[Mapping[str, Optional[str]]] = None,
                       app: Optional[FastAPI] = None,
                       piece_publication: bool = False) -> Dict[str, Any]:
    return {
        "minimum_supported_version": (os.getenv("APP_MINIMUM_SUPPORTED_VERSION") or "").strip() or None,
        "recommended_version": (os.getenv("APP_RECOMMENDED_VERSION") or "").strip() or None,
        "maintenance_message": (os.getenv("APP_MAINTENANCE_MESSAGE") or "").strip() or None,
        "feature_flags": _feature_flags(app, piece_publication=piece_publication),
        "client_meta": dict(client_meta or {}),
    }


def _iso_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _extract_timezone_name(request: Request, explicit: Optional[str] = None) -> Optional[str]:
    for candidate in (explicit, request.headers.get("X-Timezone-Name"), request.headers.get("X-Timezone"), request.headers.get("Time-Zone")):
        value = str(candidate or "").strip()
        if value:
            return value
    return None


async def _require_user_id(authorization: Optional[str]) -> str:
    access_token = _extract_bearer_token(authorization)
    if not access_token:
        raise HTTPException(status_code=401, detail="Authorization bearer token is required")
    return await _resolve_user_id_from_token(access_token)


def _startup_fallback_payload(
    *,
    user_id: str,
    client_meta: Optional[Mapping[str, Optional[str]]] = None,
    timezone_name: Optional[str] = None,
    detail: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "schema_version": "startup_snapshot.v1",
        "user_id": str(user_id or "").strip(),
        "client_meta": dict(client_meta or {}),
        "generated_at": _iso_utc(),
        "source_versions": {"schema": "startup_snapshot.v1"},
        "flags": {
            "has_any_emotion_log_unread": False,
            # Backward-compatible legacy alias for older clients.
            "has_any_friends_unread": False,
            "has_any_myweb_unread": False,
            "has_popup_notice": False,
        },
        "sections": {},
        "errors": {"startup": str(detail or "unavailable")},
        "timezone_name": timezone_name,
    }


def _normalize_startup_payload(payload: Optional[Mapping[str, Any]], *, timezone_name: Optional[str]) -> Dict[str, Any]:
    normalized = dict(payload or {})
    if timezone_name and not normalized.get("timezone_name"):
        normalized["timezone_name"] = timezone_name
    return normalized


async def _build_startup_response(
    request: Request,
    *,
    authorization: Optional[str],
    force_refresh: bool = False,
    timezone_name: Optional[str] = None,
) -> AppStartupResponse:
    client_meta = extract_client_meta(request.headers)
    resolved_timezone_name = _extract_timezone_name(request, timezone_name)
    user_id = await _require_user_id(authorization)

    try:
        from startup_snapshot_store import get_startup_snapshot

        startup_payload = await get_startup_snapshot(
            user_id,
            client_meta=client_meta,
            timezone_name=resolved_timezone_name,
            force_refresh=bool(force_refresh),
        )
    except Exception as exc:
        logger.exception("app startup snapshot build failed: user_id=%s err=%r", user_id, exc)
        startup_payload = _startup_fallback_payload(
            user_id=user_id,
            client_meta=client_meta,
            timezone_name=resolved_timezone_name,
            detail="snapshot_unavailable",
        )

    return AppStartupResponse(
        **_bootstrap_payload(client_meta=client_meta, app=request.app,
                             piece_publication=wants_piece_publication(request)),
        timezone_name=resolved_timezone_name,
        startup=_normalize_startup_payload(startup_payload, timezone_name=resolved_timezone_name),
    )


def register_app_bootstrap_routes(app: FastAPI) -> None:
    @app.get("/app/bootstrap", response_model=AppBootstrapResponse)
    async def get_app_bootstrap(request: Request, response: Response) -> AppBootstrapResponse:
        response.headers["Vary"] = PIECE_PUBLICATION_HEADER
        response.headers["Cache-Control"] = "no-store"
        client_meta = extract_client_meta(request.headers)
        return AppBootstrapResponse(**_bootstrap_payload(
            client_meta=client_meta, app=request.app, piece_publication=wants_piece_publication(request)))

    @app.get("/app/startup", response_model=AppStartupResponse)
    async def get_app_startup(
        request: Request,
        response: Response,
        authorization: Optional[str] = Header(default=None),
        force_refresh: bool = Query(default=False, description="If true, bypass the cached startup snapshot for this request."),
        timezone_name: Optional[str] = Query(default=None, description="Optional IANA timezone name or offset."),
    ) -> AppStartupResponse:
        response.headers["Vary"] = PIECE_PUBLICATION_HEADER
        return await _build_startup_response(
            request,
            authorization=authorization,
            force_refresh=force_refresh,
            timezone_name=timezone_name,
        )
