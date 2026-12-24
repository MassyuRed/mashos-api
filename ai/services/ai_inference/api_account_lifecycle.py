from __future__ import annotations

import logging
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool

from api_account_visibility import _get_profile_row, _pick_row, _require_user_id
from account_delete_service import execute_account_delete
from api_stripe_web import guard_stripe_account_delete
from supabase_client import sb_auth_headers, sb_get, sb_patch, sb_post

logger = logging.getLogger("account_lifecycle_api")

DISPLAY_NAME_MAX_LENGTH = 15


class AccountProfileMeResponse(BaseModel):
    user_id: str
    display_name: Optional[str] = None
    share_code: Optional[str] = None
    friend_code: Optional[str] = None
    connect_code: Optional[str] = None
    myprofile_code: Optional[str] = None
    push_enabled: bool = True
    tutorial_completed: bool = False
    tutorial_skipped: bool = False
    tutorial_intro_seen: bool = False
    web_onboarding_completed_at: Optional[str] = None


class AccountProfileMePatchBody(BaseModel):
    display_name: Optional[str] = Field(default=None, max_length=DISPLAY_NAME_MAX_LENGTH)
    push_enabled: Optional[bool] = None
    push_platform: Optional[str] = None
    push_token: Optional[str] = None
    push_token_updated_at: Optional[str] = None
    push_deep_insight_supported: StrictBool = False
    tutorial_completed: Optional[bool] = None
    tutorial_skipped: Optional[bool] = None
    tutorial_completed_at: Optional[str] = None
    tutorial_intro_seen: Optional[Literal[True]] = None
    web_onboarding_complete: Optional[StrictBool] = None
    # Never accept a client-selected completion time.
    web_onboarding_completed_at: Optional[str] = None


class AccountDisplayNameAvailabilityResponse(BaseModel):
    candidate: str
    available: bool = False


class AccountDeleteResponse(BaseModel):
    status: str = "ok"
    user_id: str
    deleted_tables: List[str] = Field(default_factory=list)
    failed_tables: List[str] = Field(default_factory=list)
    sign_out_required: bool = True


async def _fetch_profile_me(user_id: str) -> Dict[str, Any]:
    row = await _get_profile_row(user_id)
    return row or {}


def _extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = str(authorization).split()
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1]:
        return parts[1]
    return None


def _coerce_display_name(value: Any) -> Optional[str]:
    if isinstance(value, str):
        s = value.strip()
        if s:
            return s
    return None


def _ensure_display_name_length(display_name: str) -> str:
    if len(display_name) > DISPLAY_NAME_MAX_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"display_name must be {DISPLAY_NAME_MAX_LENGTH} characters or fewer",
        )
    return display_name


def _coerce_account_display_name(value: Any) -> Optional[str]:
    display_name = _coerce_display_name(value)
    if not display_name:
        return None
    return _ensure_display_name_length(display_name)


def _coerce_generated_display_name(value: Any) -> Optional[str]:
    display_name = _coerce_display_name(value)
    if not display_name:
        return None
    return display_name[:DISPLAY_NAME_MAX_LENGTH]


def _coerce_optional_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _looks_like_display_name_conflict(error_like: Any) -> bool:
    if isinstance(error_like, dict):
        raw = " ".join(
            str(error_like.get(key) or "") for key in ("code", "message", "details", "hint")
        )
    else:
        raw = str(error_like or "")
    lower = raw.lower()
    if "profiles_display_name_unique" in lower:
        return True
    return "display_name" in lower and any(
        token in lower for token in ("unique", "duplicate", "already exists", "already")
    )


async def _is_display_name_available(
    candidate: str,
    *,
    exclude_user_id: Optional[str] = None,
) -> bool:
    normalized = _coerce_display_name(candidate)
    if not normalized:
        return False

    params = {
        "select": "id",
        "display_name": f"eq.{normalized}",
        "limit": "1",
    }
    if exclude_user_id:
        params["id"] = f"neq.{exclude_user_id}"

    resp = await sb_get(
        "/rest/v1/profiles",
        params=params,
        timeout=5.0,
    )
    if resp.status_code >= 300:
        logger.error(
            "account/display-name/availability failed: status=%s body=%s",
            resp.status_code,
            resp.text[:1500],
        )
        raise HTTPException(status_code=502, detail="Failed to check display name availability")

    try:
        data = resp.json()
    except Exception:
        data = None

    if isinstance(data, list):
        return len(data) == 0
    if isinstance(data, dict):
        return not bool(data.get("id"))
    return True


def _raise_profile_update_error(resp: Any, *, operation: str, redact_body: bool) -> None:
    try:
        payload = resp.json()
    except Exception:
        payload = None

    if _looks_like_display_name_conflict(payload) or _looks_like_display_name_conflict(getattr(resp, "text", "")):
        raise HTTPException(status_code=409, detail="display_name already exists")

    logger.error(
        "account/profile/me %s failed: status=%s body=%s",
        operation,
        getattr(resp, "status_code", "?"),
        "[redacted]" if redact_body else str(getattr(resp, "text", ""))[:1500],
    )
    raise HTTPException(status_code=502, detail="Failed to update profile")


async def _fetch_auth_user(authorization: Optional[str]) -> Dict[str, Any]:
    token = _extract_bearer_token(authorization)
    if not token:
        return {}

    try:
        resp = await sb_get(
            "/auth/v1/user",
            headers=sb_auth_headers(token),
            timeout=5.0,
        )
    except Exception as exc:
        logger.warning("account/profile/me auth fetch exception: %r", exc)
        return {}

    if resp.status_code != 200:
        logger.warning(
            "account/profile/me auth fetch failed: status=%s body=%s",
            resp.status_code,
            resp.text[:1500],
        )
        return {}

    try:
        data = resp.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


async def _resolve_insert_display_name(
    authorization: Optional[str],
    *,
    requested_display_name: Optional[str] = None,
    existing_row: Optional[Dict[str, Any]] = None,
) -> str:
    requested = _coerce_account_display_name(requested_display_name)
    if requested:
        return requested

    current = _coerce_generated_display_name((existing_row or {}).get("display_name"))
    if current:
        return current

    auth_user = await _fetch_auth_user(authorization)
    meta = auth_user.get("user_metadata") if isinstance(auth_user.get("user_metadata"), dict) else {}
    for key in ("display_name", "displayName", "name", "full_name"):
        value = _coerce_generated_display_name(meta.get(key))
        if value:
            return value

    email = _coerce_display_name(auth_user.get("email"))
    if email and "@" in email:
        local = email.split("@", 1)[0].strip()
        if local:
            return local[:DISPLAY_NAME_MAX_LENGTH]

    return "ユーザー"


_UNSET = object()


async def _update_or_create_profile_me(
    user_id: str,
    *,
    authorization: Optional[str],
    display_name: Any = _UNSET,
    push_enabled: Any = _UNSET,
    push_platform: Any = _UNSET,
    push_token: Any = _UNSET,
    push_token_updated_at: Any = _UNSET,
    push_deep_insight_supported: bool = False,
    tutorial_completed: Any = _UNSET,
    tutorial_skipped: Any = _UNSET,
    tutorial_completed_at: Any = _UNSET,
    tutorial_intro_seen: Any = _UNSET,
    web_onboarding_complete: bool = False,
    restrict_initial_name: bool = False,
) -> Dict[str, Any]:
    existing = await _fetch_profile_me(user_id)

    if web_onboarding_complete and existing.get("web_onboarding_completed_at"):
        return existing

    update_fields: Dict[str, Any] = {}
    if display_name is not _UNSET:
        update_fields["display_name"] = await _resolve_insert_display_name(
            authorization,
            requested_display_name=display_name,
            existing_row=existing,
        )
    if push_enabled is not _UNSET:
        update_fields["push_enabled"] = bool(push_enabled)
    if push_platform is not _UNSET:
        update_fields["push_platform"] = _coerce_optional_text(push_platform)
    if push_token is not _UNSET:
        token = _coerce_optional_text(push_token)
        update_fields["push_token"] = token
        update_fields["push_deep_insight_token_sha256"] = (
            sha256(token.encode()).hexdigest() if token and push_deep_insight_supported else None
        )
    if push_token_updated_at is not _UNSET:
        update_fields["push_token_updated_at"] = _coerce_optional_text(push_token_updated_at)
    if tutorial_completed is not _UNSET:
        update_fields["tutorial_completed"] = bool(tutorial_completed)
    if tutorial_skipped is not _UNSET:
        update_fields["tutorial_skipped"] = bool(tutorial_skipped)
    if tutorial_completed_at is not _UNSET:
        update_fields["tutorial_completed_at"] = _coerce_optional_text(tutorial_completed_at)
    if tutorial_intro_seen is True:
        update_fields["tutorial_intro_seen"] = True
    if web_onboarding_complete:
        update_fields["web_onboarding_completed_at"] = datetime.now(timezone.utc).isoformat()

    if not update_fields:
        raise HTTPException(status_code=400, detail="No fields to update")

    if existing:
        resp = await sb_patch(
            "/rest/v1/profiles",
            params={"id": f"eq.{user_id}", **({"or": "(display_name.is.null,display_name.eq.)"} if restrict_initial_name else {})},
            json=update_fields,
            prefer="return=representation",
            timeout=8.0,
        )
        if resp.status_code not in (200, 204):
            _raise_profile_update_error(resp, operation="patch", redact_body=push_token is not _UNSET)
        saved = _pick_row(resp)
        if restrict_initial_name and not saved:
            raise HTTPException(status_code=409, detail="Profile name already initialized")
        return saved or await _fetch_profile_me(user_id)

    insert_payload: Dict[str, Any] = {
        "id": user_id,
        "display_name": await _resolve_insert_display_name(
            authorization,
            requested_display_name=display_name,
            existing_row=existing,
        ),
    }
    insert_payload.update(update_fields)

    resp = await sb_post(
        "/rest/v1/profiles",
        json=insert_payload,
        prefer="return=representation",
        timeout=8.0,
    )
    if resp.status_code not in (200, 201):
        _raise_profile_update_error(resp, operation="insert", redact_body=push_token is not _UNSET)

    return _pick_row(resp) or await _fetch_profile_me(user_id)


def _tutorial_only_patch(payload: Dict[str, Any]) -> bool:
    allowed = {"tutorial_intro_seen", "tutorial_completed", "tutorial_skipped", "tutorial_completed_at", "push_platform", "push_token", "push_token_updated_at"}
    if not payload or not set(payload) <= allowed:
        return False
    for key in ("tutorial_intro_seen", "tutorial_completed", "tutorial_skipped"):
        if key in payload and type(payload[key]) is not bool:
            return False
    if "push_platform" in payload and payload["push_platform"] not in (None, "ios", "android", "web"):
        return False
    # Logout can clear a device token, but an unconsented user cannot register one.
    if "push_token" in payload and payload["push_token"] is not None:
        return False
    if "push_token_updated_at" in payload and ("push_token" not in payload or payload["push_token"] is not None):
        return False
    for date_key in ("tutorial_completed_at", "push_token_updated_at"):
        if date_key not in payload:
            continue
        value = payload[date_key]
        if value is not None:
            if type(value) is not str or len(value) > 32:
                return False
            try:
                if datetime.fromisoformat(value.replace("Z", "+00:00")).utcoffset() is None:
                    return False
            except ValueError:
                return False
    return True


def register_account_lifecycle_routes(app: FastAPI) -> None:
    @app.get("/account/display-name/availability", response_model=AccountDisplayNameAvailabilityResponse)
    async def get_account_display_name_availability(
        candidate: str = Query(..., min_length=1, max_length=DISPLAY_NAME_MAX_LENGTH),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> AccountDisplayNameAvailabilityResponse:
        me = await _require_user_id(authorization)
        normalized = _coerce_account_display_name(candidate)
        if not normalized:
            raise HTTPException(status_code=400, detail="candidate is required")
        available = await _is_display_name_available(normalized, exclude_user_id=me)
        return AccountDisplayNameAvailabilityResponse(candidate=normalized, available=available)

    @app.get("/account/profile/me", response_model=AccountProfileMeResponse)
    async def get_account_profile_me(
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> AccountProfileMeResponse:
        me = await _require_user_id(authorization)
        row = await _fetch_profile_me(me)
        return AccountProfileMeResponse(
            user_id=me,
            display_name=(row.get("display_name") if isinstance(row.get("display_name"), str) else None),
            share_code=(row.get("friend_code") if isinstance(row.get("friend_code"), str) else None),
            friend_code=(row.get("friend_code") if isinstance(row.get("friend_code"), str) else None),
            connect_code=(row.get("myprofile_code") if isinstance(row.get("myprofile_code"), str) else None),
            myprofile_code=(row.get("myprofile_code") if isinstance(row.get("myprofile_code"), str) else None),
            push_enabled=(bool(row.get("push_enabled")) if row.get("push_enabled") is not None else True),
            tutorial_completed=(bool(row.get("tutorial_completed")) if row.get("tutorial_completed") is not None else False),
            tutorial_skipped=(bool(row.get("tutorial_skipped")) if row.get("tutorial_skipped") is not None else False),
            tutorial_intro_seen=row.get("tutorial_intro_seen") is True,
            web_onboarding_completed_at=row.get("web_onboarding_completed_at"),
        )

    @app.patch("/account/profile/me", response_model=AccountProfileMeResponse)
    async def patch_account_profile_me(
        body: AccountProfileMePatchBody,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> AccountProfileMeResponse:
        me = await _require_user_id(authorization)

        try:
            payload = body.model_dump(exclude_unset=True)
        except AttributeError:
            payload = body.dict(exclude_unset=True)

        if "web_onboarding_completed_at" in payload:
            raise HTTPException(422, "web_onboarding_time_is_server_managed")
        if "web_onboarding_complete" in payload:
            if payload != {"web_onboarding_complete": True}:
                raise HTTPException(422, "invalid_web_onboarding_completion")
            from health_consent_guard import require_consent, read_withdrawn_access, ConsentRequired, ConsentUnavailable
            try:
                try:
                    await require_consent(me)
                except ConsentRequired:
                    receipt = await read_withdrawn_access(me)
                    if not receipt["withdrawn"]:
                        raise
            except ConsentRequired:
                raise HTTPException(403, "health_consent_required") from None
            except ConsentUnavailable:
                raise HTTPException(503, "Unavailable") from None
            row = await _update_or_create_profile_me(me, authorization=authorization, web_onboarding_complete=True)
            return AccountProfileMeResponse(
                user_id=me,
                display_name=(row.get("display_name") if isinstance(row.get("display_name"), str) else None),
                share_code=(row.get("friend_code") if isinstance(row.get("friend_code"), str) else None),
                friend_code=(row.get("friend_code") if isinstance(row.get("friend_code"), str) else None),
                connect_code=(row.get("myprofile_code") if isinstance(row.get("myprofile_code"), str) else None),
                myprofile_code=(row.get("myprofile_code") if isinstance(row.get("myprofile_code"), str) else None),
                push_enabled=(bool(row.get("push_enabled")) if row.get("push_enabled") is not None else True),
                tutorial_completed=(bool(row.get("tutorial_completed")) if row.get("tutorial_completed") is not None else False),
                tutorial_skipped=(bool(row.get("tutorial_skipped")) if row.get("tutorial_skipped") is not None else False),
                tutorial_intro_seen=row.get("tutorial_intro_seen") is True,
                web_onboarding_completed_at=row.get("web_onboarding_completed_at"),
            )

        restrict_initial_name = False
        if not _tutorial_only_patch(payload):
            from health_consent_guard import require_consent, ConsentRequired, ConsentUnavailable
            try:
                await require_consent(me)
            except ConsentRequired:
                # Permit the first name only if it matches the verified signup
                # metadata; protect the final write against concurrent changes.
                name = _coerce_account_display_name(payload.get("display_name"))
                remainder = {k: v for k, v in payload.items() if k != "display_name"}
                if name is None or (remainder and not _tutorial_only_patch(remainder)):
                    raise HTTPException(403, "health_consent_required") from None
                auth_user = await _fetch_auth_user(authorization)
                meta = auth_user.get("user_metadata") if isinstance(auth_user.get("user_metadata"), dict) else {}
                existing = await _fetch_profile_me(me)
                signup_name = _coerce_generated_display_name(meta.get("display_name") or meta.get("displayName")) or "ユーザー"
                if (str(auth_user.get("id") or "") != me
                        or signup_name != name
                        or _coerce_display_name(existing.get("display_name"))):
                    raise HTTPException(403, "health_consent_required") from None
                restrict_initial_name = True
            except ConsentUnavailable:
                raise HTTPException(503, "Unavailable") from None

        row = await _update_or_create_profile_me(
            me,
            authorization=authorization,
            display_name=payload.get("display_name", _UNSET),
            push_enabled=payload.get("push_enabled", _UNSET),
            push_platform=payload.get("push_platform", _UNSET),
            push_token=payload.get("push_token", _UNSET),
            push_token_updated_at=payload.get("push_token_updated_at", _UNSET),
            push_deep_insight_supported=body.push_deep_insight_supported,
            tutorial_completed=payload.get("tutorial_completed", _UNSET),
            tutorial_skipped=payload.get("tutorial_skipped", _UNSET),
            tutorial_completed_at=payload.get("tutorial_completed_at", _UNSET),
            tutorial_intro_seen=payload.get("tutorial_intro_seen", _UNSET),
            restrict_initial_name=restrict_initial_name,
        )
        return AccountProfileMeResponse(
            user_id=me,
            display_name=(row.get("display_name") if isinstance(row.get("display_name"), str) else None),
            share_code=(row.get("friend_code") if isinstance(row.get("friend_code"), str) else None),
            friend_code=(row.get("friend_code") if isinstance(row.get("friend_code"), str) else None),
            connect_code=(row.get("myprofile_code") if isinstance(row.get("myprofile_code"), str) else None),
            myprofile_code=(row.get("myprofile_code") if isinstance(row.get("myprofile_code"), str) else None),
            push_enabled=(bool(row.get("push_enabled")) if row.get("push_enabled") is not None else True),
            tutorial_completed=(bool(row.get("tutorial_completed")) if row.get("tutorial_completed") is not None else False),
            tutorial_skipped=(bool(row.get("tutorial_skipped")) if row.get("tutorial_skipped") is not None else False),
            tutorial_intro_seen=row.get("tutorial_intro_seen") is True,
            web_onboarding_completed_at=row.get("web_onboarding_completed_at"),
        )

    @app.post("/account/delete", response_model=AccountDeleteResponse)
    async def post_account_delete(
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> AccountDeleteResponse:
        me = await _require_user_id(authorization)

        try:
            await guard_stripe_account_delete(me)
            result = await execute_account_delete(me)
        except HTTPException:
            raise
        except Exception as exc:
            logger.exception("account/delete failed user_id=%s err=%r", me, exc)
            raise HTTPException(status_code=502, detail="Failed to delete account")

        return AccountDeleteResponse(
            user_id=me,
            deleted_tables=result.deleted_tables,
            failed_tables=[],
            sign_out_required=True,
        )

