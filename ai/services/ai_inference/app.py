# -*- coding: utf-8 -*-
"""Emlis service, API role."""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import types
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Literal, Tuple

import httpx

_CURRENT_DIR = Path(__file__).resolve().parent
if str(_CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(_CURRENT_DIR))

if Path(sys.argv[0]).name == "start_api.py":
    import emlis_cloud_events
    emlis_cloud_events.install("api")


def _install_optional_perf_runtime_stubs() -> None:
    """Keep startup alive even if additive perf helper modules are absent.

    Some deployments may lag behind additive helper files introduced by recent
    API-only optimization patches. In that case we degrade to no-op behavior
    instead of failing the whole web service / cron entrypoint at import time.
    """

    if "request_metrics" not in sys.modules:
        try:
            import request_metrics  # type: ignore  # noqa: F401
        except Exception:
            stub = types.ModuleType("request_metrics")

            def _noop(*args, **kwargs):
                return None

            stub.begin_request_metrics = lambda *args, **kwargs: None  # type: ignore[attr-defined]
            stub.finish_request_metrics = _noop  # type: ignore[attr-defined]
            stub.snapshot_request_metrics = lambda: {}  # type: ignore[attr-defined]
            stub.record_cache_coalesced = _noop  # type: ignore[attr-defined]
            stub.record_cache_hit = _noop  # type: ignore[attr-defined]
            stub.record_cache_miss = _noop  # type: ignore[attr-defined]
            stub.record_supabase_call = _noop  # type: ignore[attr-defined]
            stub.set_metric = _noop  # type: ignore[attr-defined]
            sys.modules["request_metrics"] = stub

    if "response_microcache" not in sys.modules:
        try:
            import response_microcache  # type: ignore  # noqa: F401
        except Exception:
            stub = types.ModuleType("response_microcache")

            async def _get_or_compute(key, ttl_seconds, producer, *, ttl_resolver=None):
                return await producer()

            def _build_cache_key(prefix, payload=None):
                base = str(prefix or "").strip().rstrip(":")
                if not payload:
                    return base
                try:
                    encoded = json.dumps(
                        payload,
                        sort_keys=True,
                        separators=(",", ":"),
                        ensure_ascii=False,
                        default=str,
                    )
                except Exception:
                    encoded = str(payload)
                return f"{base}:{encoded}"

            async def _invalidate_prefix(prefix):
                return 0

            async def _invalidate_exact(key):
                return 0

            stub.get_or_compute = _get_or_compute  # type: ignore[attr-defined]
            stub.build_cache_key = _build_cache_key  # type: ignore[attr-defined]
            stub.invalidate_prefix = _invalidate_prefix  # type: ignore[attr-defined]
            stub.invalidate_exact = _invalidate_exact  # type: ignore[attr-defined]
            sys.modules["response_microcache"] = stub


_install_optional_perf_runtime_stubs()

from fastapi import FastAPI, HTTPException, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
try:
    from middleware_active_user_touch import install_active_user_touch_middleware
except Exception:
    def install_active_user_touch_middleware(app: FastAPI) -> None:
        return None
from middleware_api_contract import install_api_contract_middleware
from emlis_private_access import ProductionAccess, WEB_ORIGIN, production_api, public_access_enabled
try:
    from middleware_request_perf import install_request_perf_middleware
except Exception:
    def install_request_perf_middleware(app: FastAPI) -> None:
        return None
from pydantic import BaseModel, Field
from api_emotion_submit import (
    register_emotion_submit_routes,
    _extract_bearer_token,
    _resolve_user_id_from_token,
    _ensure_supabase_config,
)
from api_emotion_piece import register_emotion_piece_routes
from api_emlis_thread import register_emlis_thread_routes
from api_emotion_history_search import register_emotion_history_search_routes
from api_emotion_history_manage import register_emotion_history_manage_routes
from api_connect import register_connect_routes
from api_follow import register_follow_routes
from api_follow_graph import register_follow_graph_routes
from api_emotion_log import register_emotion_log_routes
from api_emotion_notification_settings import register_emotion_notification_settings_routes
from api_public_profile import register_public_profile_routes
from api_subscription import register_subscription_routes
from subscription_webhooks import register_subscription_webhook_routes
from subscription_runtime_config import (
    enforce_subscription_env_if_requested,
    format_subscription_env_audit_lines,
)
from subscription_release_config import register_subscription_release_config_routes
from subscription_live_console_check import register_subscription_live_console_routes
from api_activity_login import register_activity_login_routes
from api_account_status import register_account_status_routes
from api_account_visibility import register_account_visibility_routes
from api_moderation import register_moderation_routes
from api_account_lifecycle import register_account_lifecycle_routes
from api_web_push import register_web_push_routes
from api_app_bootstrap import register_app_bootstrap_routes
from api_home_state import register_home_state_routes
from api_notice import register_notice_routes
from api_client_events import register_client_event_routes
from api_input_summary import register_input_summary_routes
from api_report_reads import register_report_reads_routes
from api_analysis_reads import register_analysis_read_routes
from api_self_structure import register_self_structure_routes
from api_self_structure_reports import register_self_structure_report_routes
from api_analysis_if_routes import register_analysis_if_routes
from api_piece_runtime import register_piece_runtime_routes
from api_nexus import register_nexus_routes
from api_nexus_compat import register_nexus_compat_routes
from api_analysis_compat import register_analysis_compat_routes
from api_piece_compat import register_piece_compat_routes
from api_relationship_compat import register_relationship_compat_routes
from api_retired_legacy_compat import register_retired_legacy_compat_routes
from api_deep_insight import register_deep_insight_routes
from supabase_client import aclose_async_client, sb_get as _shared_sb_get, sb_post as _shared_sb_post
APP_NAME = os.getenv("MYMODEL_APP_NAME", "Cocolon MyModel")
PORT = int(os.getenv("MYMODEL_PORT", "8765"))
HOST = os.getenv("MYMODEL_HOST", "0.0.0.0")

def _candidate_origins():
    """Require an explicit list of HTTPS Web origins. Never default to '*'."""
    values = [v.strip() for v in os.getenv("MYMODEL_CORS_ORIGINS", "").split(",")]
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    for value in values:
        match = re.fullmatch(rf"https://{label}(?:[.]{label})*(?::([1-9][0-9]{{0,4}}))?", value)
        if not match or (match[1] and (match[1] == "443" or int(match[1]) > 65535)):
            return []  # An invalid list disables only requests carrying Origin.
    return values


class _CandidateCORS(CORSMiddleware):
    async def __call__(self, scope, receive, send):
        # CORS alone hides a disallowed response but can still invoke the route.
        # Reject unexpected origins before a write, including simple POSTs.
        if scope["type"] == "http":
            from starlette.datastructures import Headers
            from starlette.responses import Response
            origins = Headers(scope=scope).getlist("origin")
            if origins and (len(origins) != 1 or not self.is_allowed_origin(origins[0])):
                response = Response(status_code=403, headers={"Vary": "Origin", "Cache-Control": "no-store"})
                return await response(scope, receive, send)
        return await super().__call__(scope, receive, send)


# Supabase (for MyProfileID access control)
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
SELF_STRUCTURE_REPORTS_READ_TABLE = (
    os.getenv("COCOLON_SELF_STRUCTURE_REPORTS_READ_TABLE")
    or os.getenv("SELF_STRUCTURE_REPORTS_READ_TABLE")
    or os.getenv("COCOLON_MYPROFILE_REPORTS_READ_TABLE")
    or os.getenv("MYPROFILE_REPORTS_READ_TABLE")
    or "self_structure_reports"
).strip() or "self_structure_reports"

# Internal rollover (Cron -> single server entry)
def _configured_internal_rollover_tokens() -> List[str]:
    values = [
        os.getenv("INTERNAL_ROLLOVER_TOKEN", "").strip(),
        os.getenv("CRON_INTERNAL_TOKEN", "").strip(),
        os.getenv("INTERNAL_API_TOKEN", "").strip(),
        os.getenv("MASHOS_CRON_TOKEN", "").strip(),
        os.getenv("MYMODEL_CRON_TOKEN", "").strip(),
        os.getenv("COCOLON_CRON_TOKEN", "").strip(),
    ]
    out: List[str] = []
    for value in values:
        tok = str(value or "").strip()
        if tok and tok not in out:
            out.append(tok)
    return out


INTERNAL_ROLLOVER_TOKENS = _configured_internal_rollover_tokens()
ACTIVE_USERS_TABLE = (os.getenv("ACTIVE_USERS_TABLE") or "active_users").strip() or "active_users"
try:
    ROLLOVER_ACTIVE_USERS_LIMIT = int(os.getenv("ROLLOVER_ACTIVE_USERS_LIMIT", "10000") or "10000")
except Exception:
    ROLLOVER_ACTIVE_USERS_LIMIT = 10000
JST = timezone(timedelta(hours=9))

# ---------- App composition ----------
@asynccontextmanager
async def _shared_lifespan(app: FastAPI):
    try:
        yield
    finally:
        await _close_shared_supabase_client()


def create_application(*, piece_preview_configuration: Optional[Dict[str, Any]] = None) -> FastAPI:
    """Compose current endpoints while keeping explicit preview configuration."""
    preview_candidate = piece_preview_configuration is not None
    if preview_candidate:
        from piece_v2_runtime_control import create_piece_preview_application
        configuration = dict(piece_preview_configuration)
        # The Cloud Run environment may retain publication settings during rollout.
        # No configuration or legacy client header can restore those routes.
        for feature in ("public_read", "public_write", "visibility_toggle"):
            configuration[f"{feature}_requested"] = False
            configuration[f"{feature}_ready"] = False
        app = create_piece_preview_application(lifespan=_shared_lifespan, **configuration)
        app.title = APP_NAME
        app.version = "1.0.0"
    else:
        app = FastAPI(title=APP_NAME, version="1.0.0", lifespan=_shared_lifespan)

    app.add_middleware(
        GZipMiddleware,
        minimum_size=max(512, int(os.getenv("API_GZIP_MINIMUM_SIZE", "1024") or "1024")),
    )

    # Phase8++: global active_users touch middleware (best-effort)
    install_active_user_touch_middleware(app)
    origins = _candidate_origins()
    if production_api():
        if WEB_ORIGIN not in origins:
            origins.append(WEB_ORIGIN)
        app.state.public_access_enabled = public_access_enabled()
        app.add_middleware(ProductionAccess, public_access_enabled=app.state.public_access_enabled)
    # CORS remains outside the consent gate so its 403/503 responses can be
    # read by the trusted browser and OPTIONS remains a pure preflight.
    from health_consent_middleware import HealthConsentMiddleware
    app.add_middleware(HealthConsentMiddleware)
    # Handle preflights and reject foreign Origins before any user lookup.
    app.add_middleware(
        _CandidateCORS,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_api_contract_middleware(app, piece_preview=preview_candidate)
    install_request_perf_middleware(app)


    register_emotion_submit_routes(app)
    register_emlis_thread_routes(app)
    register_emotion_piece_routes(app, include_preview=not preview_candidate,
                                 include_quota=not preview_candidate)
    register_emotion_history_search_routes(app)
    register_emotion_history_manage_routes(app)
    register_connect_routes(app)
    register_follow_routes(app)
    register_follow_graph_routes(app)
    register_emotion_log_routes(app)
    register_emotion_notification_settings_routes(app)
    register_public_profile_routes(app)
    register_subscription_routes(app)
    register_subscription_webhook_routes(app)
    register_subscription_release_config_routes(app)
    register_subscription_live_console_routes(app)
    register_activity_login_routes(app)
    register_account_status_routes(app)
    register_account_visibility_routes(app)
    register_moderation_routes(app)
    register_account_lifecycle_routes(app)
    register_web_push_routes(app)
    if not preview_candidate:
        register_app_bootstrap_routes(app)
    register_home_state_routes(app)
    register_notice_routes(app)
    register_client_event_routes(app)
    register_input_summary_routes(app)
    register_report_reads_routes(app)
    register_analysis_read_routes(app)
    register_self_structure_routes(app)
    register_self_structure_report_routes(app)
    register_analysis_if_routes(app)
    register_piece_runtime_routes(app)
    register_nexus_routes(app)
    register_nexus_compat_routes(app)
    register_deep_insight_routes(app)
    register_analysis_compat_routes(app)
    register_piece_compat_routes(app, include_preview=not preview_candidate,
                                include_quota=not preview_candidate)
    register_relationship_compat_routes(app)
    register_retired_legacy_compat_routes(app)

    app.get("/healthz")(healthz)
    app.post("/internal/rollover")(internal_rollover)
    if preview_candidate:
        # Retire only these legacy draft writes in the explicit v2 candidate.
        # The compatibility module also owns unrelated Nexus/Q&A routes;
        # preserve those route objects and the default legacy composition.
        retired_piece_write_paths = {
            '/emotion/piece/publish', '/emotion/piece/cancel',
            '/emotion/reflection/publish', '/emotion/reflection/cancel',
        }
        app.router.routes[:] = [
            route for route in app.router.routes
            if not (getattr(route, 'path', None) in retired_piece_write_paths
                    and getattr(route, 'methods', None) == {'POST'})
        ]
        # The factory's generic ID read must follow shared static routes such
        # as /emotion/piece/quota. Preserve the original route
        # object/handler and both UUID and piece:<UUID> owner identifiers.
        detail_route = next(route for route in app.router.routes
                            if getattr(route, 'path', None) == '/emotion/piece/{piece_id}'
                            and getattr(route, 'methods', None) == {'GET'})
        app.router.routes.remove(detail_route)
        app.router.routes.append(detail_route)
    # Older clients can still hold drafts. Never dispatch an old create/save
    # or visibility request to SQL, even when a client has cached feature flags.
    retired = {
        "/emotion/piece/preview", "/emotion/piece/save", "/emotion/piece/preview/{preview_id}",
        "/emotion/piece/{piece_id}/visibility", "/emotion/piece/publish", "/emotion/piece/cancel",
        "/emotion/reflection/preview", "/emotion/reflection/publish", "/emotion/reflection/cancel",
    }
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", None) not in retired]

    async def retired_piece_write():
        from fastapi.responses import JSONResponse
        return JSONResponse({"code": "PIECE_PUBLICATION_RETIRED"}, status_code=410,
                            headers={"Cache-Control": "no-store"})

    for path in ("/emotion/piece/preview", "/emotion/piece/save"):
        app.add_api_route(path, retired_piece_write, methods=["POST"], include_in_schema=False)
    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("mymodel")

try:
    _subscription_audit = enforce_subscription_env_if_requested()
    for _level, _message in format_subscription_env_audit_lines(_subscription_audit):
        getattr(logger, _level, logger.info)(_message)
except Exception as exc:
    logger.error("[subscription.phase3] startup config enforcement failed: %s", exc)
    raise

def _extract_internal_rollover_token_from_request(request: Request) -> Optional[str]:
    try:
        x_cron_token = str(request.headers.get("x-cron-token") or "").strip()
    except Exception:
        x_cron_token = ""
    if x_cron_token:
        return x_cron_token

    try:
        x_internal_token = str(request.headers.get("x-internal-token") or "").strip()
    except Exception:
        x_internal_token = ""
    if x_internal_token:
        return x_internal_token

    authorization = request.headers.get("authorization")
    actual = _extract_bearer_token(authorization) if authorization else None
    actual_token = str(actual or "").strip()
    return actual_token or None


def _require_internal_rollover_auth(request: Request) -> None:
    expected = list(INTERNAL_ROLLOVER_TOKENS or [])
    if not expected:
        raise HTTPException(status_code=500, detail="Internal rollover token is not configured")

    actual = _extract_internal_rollover_token_from_request(request)
    if not actual or actual not in expected:
        raise HTTPException(status_code=401, detail="Invalid internal rollover token")


async def _trigger_self_structure_monthly_rollover():
    from analysis_cumulative_service import capture_due_monthly_maps
    try:
        captured = await capture_due_monthly_maps()
    except HTTPException:
        return {"due": True, "status": "failed", "reason": "analysis_monthly_unavailable"}
    return {"due": True, "status": "ok", "captured": captured}


async def _run_rollover_once():
    now = datetime.now(timezone.utc)
    day = now.astimezone(JST).date()
    due = day.day == 1
    maps = (await _trigger_self_structure_monthly_rollover() if due
            else {"due": False, "status": "not_due"})
    # Cloud Run's pinned adapter requires a nonempty date key and derives
    # the archive calendar from monthly_scope. No period job is eligible.
    return {"status": "ok", "requested_at": now.isoformat(),
            "rollover": {"distribution_key": day.isoformat(),
                         "daily_scope": day.isoformat(), "weekly_scope": None,
                         "monthly_scope": day.strftime("%Y-%m") if due else None,
                         "self_structure_monthly_due": due},
            "active_users": 0, "enqueued": dict(daily=0, weekly=0, monthly=0),
            "self_structure_monthly": maps, "errors": []}



async def internal_rollover(request: Request) -> Dict[str, Any]:
    _require_internal_rollover_auth(request)
    return await _run_rollover_once()


def healthz() -> Dict[str, Any]:
    return {"status": "ok", "app": APP_NAME}


async def _close_shared_supabase_client() -> None:
    try:
        await aclose_async_client()
    except Exception as exc:
        logger.warning("shared supabase client shutdown failed: %s", exc)


# The existing deployment target keeps the legacy composition and default OFF.
app = create_application()


# ---------- Entrypoint ----------
if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1:
        raise SystemExit("Use the dedicated schedule entry point.")

    import uvicorn
    uvicorn.run("app:app", host=HOST, port=PORT, log_level="info")
