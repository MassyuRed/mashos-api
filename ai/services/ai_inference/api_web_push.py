"""Account-scoped browser notification registrations and click resolution."""
from __future__ import annotations

from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Response

from api_account_lifecycle import _fetch_auth_user
from web_push import (
    eligible_notice,
    endpoint_origin,
    subscription_args,
    valid_uuid,
    web_push_config,
    web_push_rpc,
    web_push_user_allowed,
)

_NO_STORE = {"Cache-Control": "private, no-store"}


async def _owner(authorization: str | None) -> str:
    user = await _fetch_auth_user(authorization)
    try:
        return valid_uuid(user.get("id"))
    except ValueError:
        raise HTTPException(401, "Authentication required", headers=_NO_STORE) from None


def register_web_push_routes(app: FastAPI) -> None:
    @app.get("/account/web-push/config")
    async def config(response: Response, authorization: Optional[str] = Header(default=None)):
        user = await _owner(authorization)
        response.headers.update(_NO_STORE)
        settings = web_push_config() if web_push_user_allowed(user) else None
        return {"enabled": settings is not None, "public_key": settings.public_key if settings else None}

    @app.post("/account/web-push/subscriptions/status")
    async def subscription_status(body: dict, response: Response, authorization: Optional[str] = Header(default=None)):
        user = await _owner(authorization)
        settings = web_push_config() if web_push_user_allowed(user) else None
        if not settings:
            raise HTTPException(503, "Web Push is unavailable", headers=_NO_STORE)
        try:
            arguments = subscription_args(body.get("subscription"))
        except (ValueError, OverflowError):
            raise HTTPException(422, "Invalid browser subscription", headers=_NO_STORE) from None
        arguments.pop("p_expires_at")
        try:
            registered = await web_push_rpc("web_push_subscription_status", {
                **arguments, "p_owner": user, "p_key_id": settings.key_id,
            })
        except RuntimeError:
            raise HTTPException(503, "Web Push is unavailable", headers=_NO_STORE) from None
        if type(registered) is not bool:
            raise HTTPException(503, "Web Push is unavailable", headers=_NO_STORE)
        response.headers.update(_NO_STORE)
        return {"registered": registered}

    @app.post("/account/web-push/subscriptions")
    async def register(body: dict, response: Response, authorization: Optional[str] = Header(default=None)):
        user = await _owner(authorization)
        settings = web_push_config() if web_push_user_allowed(user) else None
        if not settings:
            raise HTTPException(503, "Web Push is unavailable", headers=_NO_STORE)
        try:
            arguments = subscription_args(body.get("subscription"))
        except (ValueError, OverflowError):
            raise HTTPException(422, "Invalid browser subscription", headers=_NO_STORE) from None

        try:
            result = await web_push_rpc("web_push_register_subscription", {
                **arguments, "p_owner": user, "p_key_id": settings.key_id,
            })
        except RuntimeError:
            raise HTTPException(503, "Web Push is unavailable", headers=_NO_STORE) from None
        if not isinstance(result, dict) or result.get("registered") is not True:
            raise HTTPException(409, "Browser subscription could not be registered", headers=_NO_STORE)
        response.headers.update(_NO_STORE)
        return {"registered": True}

    @app.delete("/account/web-push/subscriptions")
    async def unregister(body: dict, response: Response, authorization: Optional[str] = Header(default=None)):
        user = await _owner(authorization)
        endpoint = body.get("endpoint")
        try:
            endpoint_origin(endpoint)
        except ValueError:
            raise HTTPException(422, "Invalid browser subscription", headers=_NO_STORE) from None

        try:
            result = await web_push_rpc("web_push_remove_subscription", {"p_owner": user, "p_endpoint": endpoint})
        except RuntimeError:
            raise HTTPException(503, "Web Push is unavailable", headers=_NO_STORE) from None
        if not isinstance(result, dict) or result.get("removed") is not True:
            raise HTTPException(503, "Web Push is unavailable", headers=_NO_STORE)
        response.headers.update(_NO_STORE)
        return {"removed": True}

    @app.get("/account/web-push/notices/{event_id}")
    async def notice(event_id: str, response: Response, authorization: Optional[str] = Header(default=None)):
        user = await _owner(authorization)
        try:
            event_id = valid_uuid(event_id)
        except ValueError:
            raise HTTPException(404, "Notice is unavailable", headers=_NO_STORE) from None
        try:
            event = await eligible_notice(user, event_id)
        except Exception:
            raise HTTPException(503, "Web Push is unavailable", headers=_NO_STORE) from None
        if event is None:
            raise HTTPException(404, "Notice is unavailable", headers=_NO_STORE)
        response.headers.update(_NO_STORE)
        return {"type": event["type"]}
