"""Temporary, server-side access policy shared by both API compositions."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from uuid import UUID

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from supabase_auth_token_cache import resolve_user_id_verified_fresh


# SHA-256 of the canonical account UUID. Authenticate with Supabase first.
_OWNER_SHA256 = "7791268981fef6eba9124066880f96029c93322fca466fae796c51d3776c1614"
WEB_ORIGIN = "https://emlis.app"


def production_api() -> bool:
    return (
        os.getenv("K_SERVICE") == "emlis-api"
        or os.getenv("COCOLON_ENV", "").strip().lower() in {"production", "prod"}
        or os.getenv("RENDER") == "true"
    )


def public_access_enabled() -> bool:
    return os.getenv("EMLIS_PUBLIC_ACCESS_ENABLED") == "true"


# These checks are performed without a user token during deployment. The last
# three are retired endpoints whose only response is the static 410 notice.
_PROBES = {
    ("GET", "/healthz"),
    ("GET", "/app/bootstrap"),
    ("GET", "/ranking/input_count"),
    ("GET", "/profile-create/questions"),
    ("GET", "/mymodel/qna/discoveries/history"),
}
# Keep each existing signature, service token and notification check in place.
# Never send machine credentials to Supabase as if they were a user session.
_SERVICE_ROUTES = {
    ("POST", "/subscription/web/webhook"),
    ("POST", "/subscription/webhooks/apple"),
    ("POST", "/subscription/webhooks/apple/sandbox"),
    ("POST", "/subscription/webhooks/google"),
    ("POST", "/internal/rollover"),
    ("POST", "/cron/myweb/daily"),
    ("POST", "/cron/myweb/weekly"),
    ("POST", "/cron/myweb/monthly"),
    ("POST", "/cron/myprofile/monthly"),
    ("POST", "/cron/report-distribution/push"),
}
_ADMIN_ROUTES = {
    ("GET", "/subscription/config/release-check"),
    ("GET", "/subscription/config/release-check/live"),
    ("POST", "/subscription/config/release-check/compare-public"),
}


def _denied(status: int) -> JSONResponse:
    return JSONResponse(
        {"detail": {401: "Unauthorized", 403: "Forbidden", 503: "Unavailable"}[status]},
        status_code=status,
        headers={"Cache-Control": "private, no-store", "Vary": "Authorization"},
    )


class ProductionAccess:
    def __init__(self, app: ASGIApp, *, public_access_enabled: bool):
        self.app = app
        self.public_access_enabled = public_access_enabled

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket" and not self.public_access_enabled:
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        route = scope["method"], scope["path"]
        if route in _ADMIN_ROUTES:
            from subscription_release_config import _internal_admin_tokens
            # Legacy release diagnostics allow anonymous reads without a token.
            if not _internal_admin_tokens():
                return await _denied(403)(scope, receive, send)
        if route in _PROBES or route in _SERVICE_ROUTES or route in _ADMIN_ROUTES:
            scope["emlis.skip_active_touch"] = True
            return await self.app(scope, receive, send)
        if self.public_access_enabled:
            return await self.app(scope, receive, send)

        credentials = Headers(scope=scope).getlist("authorization")
        bearer = (re.fullmatch(r"(?i:Bearer) +([A-Za-z0-9._~+/-]+=*)", credentials[0])
                  if len(credentials) == 1 else None)
        if not bearer:
            return await _denied(401)(scope, receive, send)
        try:
            uid = await resolve_user_id_verified_fresh(bearer[1])
            digest = hashlib.sha256(str(UUID(uid)).encode("ascii")).hexdigest() if uid else None
        except Exception:
            # No cached success or token decoding fallback on Auth outages.
            return await _denied(503)(scope, receive, send)
        if digest is None:
            return await _denied(401)(scope, receive, send)
        if not hmac.compare_digest(digest, _OWNER_SHA256):
            return await _denied(403)(scope, receive, send)

        async def private_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "private, no-store"
                headers.add_vary_header("Authorization")
            await send(message)

        await self.app(scope, receive, private_send)
