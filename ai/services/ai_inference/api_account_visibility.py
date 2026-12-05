# -*- coding: utf-8 -*-
"""api_account_visibility.py

Account Visibility / Privacy Settings API (Cocolon / MashOS / FastAPI)
--------------------------------------------------------------------

Endpoints
- GET   /account/visibility/me
- PATCH /account/visibility/me
- GET   /account/profile?target_user_id=<uuid>
- GET   /account/id-search?code=<share_id>

Notes
- Requires Authorization: Bearer <supabase_access_token>
- Uses Supabase PostgREST (service role) to read/write:
  - account_visibility_settings
  - profiles

Friend code visibility
- friend_code itself is a friend request flow requiring approval (handled elsewhere).
- This setting controls whether friend_code is *shown* to other users on the account page.
- Self can always view their own friend_code.
"""

from __future__ import annotations

import logging
import os
import re
import unicodedata
from typing import Any, Dict, Optional

import httpx
from fastapi import FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api_emotion_submit import (
    _ensure_supabase_config,
    _extract_bearer_token,
    _resolve_user_id_from_token,
)
from astor_ranking_enqueue import enqueue_ranking_board_refresh_many
from follow_content_visibility import NO_STORE, follower_sharing_enabled
from moderation_store import require_contact_available

logger = logging.getLogger("account_visibility_api")

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")


# ----------------------------
# Models
# ----------------------------


class AccountVisibilityResponse(BaseModel):
    user_id: str
    is_share_code_public: bool = True
    is_friend_code_public: bool = True
    is_recommendation_enabled: bool = True
    is_ranking_visible: bool = True
    is_private_account: bool = False
    requires_follow_approval: bool = False
    updated_at: Optional[str] = None


class AccountVisibilityUpdateBody(BaseModel):
    is_share_code_public: Optional[bool] = None
    is_friend_code_public: Optional[bool] = None
    is_recommendation_enabled: Optional[bool] = None
    is_ranking_visible: Optional[bool] = None
    is_private_account: Optional[bool] = None
    requires_follow_approval: Optional[bool] = None


class FriendCodeVisibilityInfo(BaseModel):
    can_view: bool
    reason: str


class ShareCodeVisibilityInfo(FriendCodeVisibilityInfo):
    pass


class AccountProfileResponse(BaseModel):
    target_user_id: str
    display_name: Optional[str] = None
    connect_code: Optional[str] = None
    myprofile_code: Optional[str] = None
    share_code: Optional[str] = None
    friend_code: Optional[str] = None
    share_code_visibility: ShareCodeVisibilityInfo
    friend_code_visibility: FriendCodeVisibilityInfo


class AccountIdSearchResponse(BaseModel):
    user_id: str
    display_name: Optional[str] = None


# ----------------------------
# Supabase helpers
# ----------------------------


def _sb_headers_json(*, prefer: Optional[str] = None) -> Dict[str, str]:
    _ensure_supabase_config()
    h = {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
    }
    if prefer:
        h["Prefer"] = prefer
    return h


async def _sb_get(path: str, *, params: Optional[Dict[str, str]] = None) -> httpx.Response:
    _ensure_supabase_config()
    url = f"{SUPABASE_URL}{path}"
    async with httpx.AsyncClient(timeout=8.0) as client:
        return await client.get(url, headers=_sb_headers_json(), params=params)


async def _sb_post(path: str, *, json: Any, prefer: Optional[str] = None) -> httpx.Response:
    _ensure_supabase_config()
    url = f"{SUPABASE_URL}{path}"
    async with httpx.AsyncClient(timeout=8.0) as client:
        return await client.post(url, headers=_sb_headers_json(prefer=prefer), json=json)


async def _sb_patch(
    path: str, *, params: Dict[str, str], json: Any, prefer: Optional[str] = None
) -> httpx.Response:
    _ensure_supabase_config()
    url = f"{SUPABASE_URL}{path}"
    async with httpx.AsyncClient(timeout=8.0) as client:
        return await client.patch(url, headers=_sb_headers_json(prefer=prefer), params=params, json=json)


# ----------------------------
# Internal helpers
# ----------------------------


async def _require_user_id(authorization: Optional[str]) -> str:
    token = _extract_bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Missing bearer token")
    return str(await _resolve_user_id_from_token(token))


def _pick_row(resp: httpx.Response) -> Dict[str, Any]:
    try:
        data = resp.json()
    except Exception:
        return {}
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return data[0]
    if isinstance(data, dict):
        return data
    return {}


def _visibility_response(row: Dict[str, Any], user_id: str) -> AccountVisibilityResponse:
    is_private = bool(row.get("is_private_account"))
    explicit_approval = row.get("requires_follow_approval")
    return AccountVisibilityResponse(
        user_id=str(row.get("user_id") or user_id),
        is_share_code_public=row.get("is_friend_code_public") is not False,
        is_friend_code_public=row.get("is_friend_code_public") is not False,
        is_recommendation_enabled=row.get("is_recommendation_enabled") is not False,
        is_ranking_visible=row.get("is_ranking_visible") is not False,
        is_private_account=is_private,
        requires_follow_approval=is_private if explicit_approval is None else bool(explicit_approval),
        updated_at=str(row["updated_at"]) if row.get("updated_at") is not None else None,
    )


async def _get_or_create_settings(user_id: str) -> Dict[str, Any]:
    resp = await _sb_get(
        "/rest/v1/account_visibility_settings",
        params={
            "select": "user_id,is_friend_code_public,is_recommendation_enabled,is_ranking_visible,is_private_account,requires_follow_approval,updated_at",
            "user_id": f"eq.{user_id}",
            "limit": "1",
        },
    )
    if resp.status_code >= 300:
        logger.error(
            "Supabase fetch account_visibility_settings failed: %s %s",
            resp.status_code,
            resp.text[:1500],
        )
        raise HTTPException(status_code=502, detail="Failed to load visibility settings")

    row = _pick_row(resp)
    if row:
        return row

    # Should not happen if DB triggers/backfill are in place, but keep it safe.
    ins = await _sb_post(
        "/rest/v1/account_visibility_settings",
        json={"user_id": user_id},
        prefer="return=representation",
    )
    if ins.status_code not in (200, 201):
        logger.error(
            "Supabase insert account_visibility_settings failed: %s %s",
            ins.status_code,
            ins.text[:1500],
        )
        raise HTTPException(status_code=502, detail="Failed to initialize visibility settings")

    return _pick_row(ins)


async def _get_profile_row(user_id: str) -> Optional[Dict[str, Any]]:
    resp = await _sb_get(
        "/rest/v1/profiles",
        params={
            "select": "id,display_name,myprofile_code,friend_code,push_enabled,tutorial_completed,tutorial_skipped,tutorial_intro_seen",
            "id": f"eq.{user_id}",
            "limit": "1",
        },
    )
    if resp.status_code >= 300:
        logger.error(
            "Supabase profiles fetch failed: %s %s",
            resp.status_code,
            resp.text[:1500],
        )
        raise HTTPException(status_code=502, detail="Failed to load profile")

    row = _pick_row(resp)
    return row if row else None


# ----------------------------
# Route registration
# ----------------------------


def register_account_visibility_routes(app: FastAPI) -> None:
    """Register /account/visibility/* and /account/profile endpoints."""

    @app.get("/account/id-search", response_model=AccountIdSearchResponse)
    async def search_account_by_id(
        response: Response,
        code: str = Query(..., min_length=1, max_length=64),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> AccountIdSearchResponse:
        viewer = await _require_user_id(authorization)
        share_code = unicodedata.normalize("NFKC", code).strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{10}", share_code):
            raise HTTPException(status_code=404, detail="User not found", headers=NO_STORE)

        # Signed-in ID search covers all profiles. The public URL's visibility
        # and the fields exposed by a profile read are independent of search.
        result = await _sb_get(
            "/rest/v1/profiles",
            params={"select": "id,display_name", "friend_code": f"eq.{share_code}", "limit": "1"},
        )
        if result.status_code >= 300:
            logger.error("Supabase account ID search failed: %s", result.status_code)
            raise HTTPException(status_code=502, detail="Failed to search by account ID", headers=NO_STORE)
        try:
            rows = result.json()
        except ValueError as error:
            raise HTTPException(status_code=502, detail="Invalid account search response", headers=NO_STORE) from error
        if rows == []:
            raise HTTPException(status_code=404, detail="User not found", headers=NO_STORE)
        if not isinstance(rows, list) or not isinstance(rows[0], dict) or not rows[0].get("id"):
            raise HTTPException(status_code=502, detail="Invalid account search response", headers=NO_STORE)

        await require_contact_available(viewer, rows[0]["id"])
        response.headers.update(NO_STORE)
        return AccountIdSearchResponse(user_id=rows[0]["id"], display_name=rows[0].get("display_name"))

    @app.get("/account/visibility/me", response_model=AccountVisibilityResponse)
    async def get_my_visibility(
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> AccountVisibilityResponse:
        me = await _require_user_id(authorization)
        row = await _get_or_create_settings(me)

        return _visibility_response(row, me)

    @app.patch("/account/visibility/me", response_model=AccountVisibilityResponse)
    async def patch_my_visibility(
        body: AccountVisibilityUpdateBody,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> Any:
        me = await _require_user_id(authorization)

        if body.requires_follow_approval is not None:
            if body.model_fields_set != {"requires_follow_approval"}:
                raise HTTPException(status_code=400, detail="フォロー申請の設定を単独で指定してください。")
            resp = await _sb_post(
                "/rest/v1/account_visibility_settings",
                json={"user_id": me, "requires_follow_approval": body.requires_follow_approval},
                prefer="resolution=merge-duplicates,return=representation",
            )
            if resp.status_code >= 300:
                logger.error("Supabase update follow approval failed: %s", resp.status_code)
                raise HTTPException(status_code=502, detail="フォロー申請の設定を保存できませんでした。")
            row = _pick_row(resp)
            if row.get("requires_follow_approval") is not body.requires_follow_approval:
                raise HTTPException(status_code=502, detail="フォロー申請の設定を確認できませんでした。")
            return _visibility_response(row, me)

        if follower_sharing_enabled():
            return JSONResponse(status_code=410, headers=NO_STORE,
                                content={"code": "ACCOUNT_VISIBILITY_RETIRED", "detail": "公開範囲はフォロワーごとに設定できます。"})

        payload: Dict[str, Any] = {}
        if body.is_share_code_public is not None:
            payload["is_friend_code_public"] = bool(body.is_share_code_public)
        elif body.is_friend_code_public is not None:
            payload["is_friend_code_public"] = bool(body.is_friend_code_public)
        if body.is_recommendation_enabled is not None:
            payload["is_recommendation_enabled"] = bool(body.is_recommendation_enabled)
        if body.is_ranking_visible is not None:
            payload["is_ranking_visible"] = bool(body.is_ranking_visible)
        if body.is_private_account is not None:
            payload["is_private_account"] = bool(body.is_private_account)

        ranking_visibility_touched = (
            "is_ranking_visible" in payload or "is_private_account" in payload
        )

        if not payload:
            return JSONResponse(
                status_code=400,
                content={"detail": "更新項目がありません", "code": "no_fields"},
            )

        resp = await _sb_patch(
            "/rest/v1/account_visibility_settings",
            params={"user_id": f"eq.{me}"},
            json=payload,
            prefer="return=representation",
        )
        if resp.status_code >= 300:
            logger.error(
                "Supabase update account_visibility_settings failed: %s %s",
                resp.status_code,
                resp.text[:1500],
            )
            raise HTTPException(status_code=502, detail="Failed to update visibility settings")

        row = _pick_row(resp)
        if not row:
            # Defensive: read again / create
            row = await _get_or_create_settings(me)

        if ranking_visibility_touched:
            try:
                await enqueue_ranking_board_refresh_many(
                    metric_keys=[
                        "input_count",
                        "input_length",
                        "login_streak",
                        "mymodel_views",
                        "mymodel_resonances",
                    ],
                    user_id=me,
                    trigger="account_visibility_patch",
                    requested_at=(
                        str(row.get("updated_at"))
                        if row.get("updated_at") is not None
                        else None
                    ),
                    debounce=True,
                )
            except Exception as exc:
                logger.warning(
                    "ranking refresh enqueue skipped after visibility patch (user_id=%s): %s",
                    me,
                    exc,
                )

        return _visibility_response(row, me)

    @app.get("/account/profile", response_model=AccountProfileResponse)
    async def get_account_profile(
        target_user_id: str = Query(..., description="Target user UUID"),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> AccountProfileResponse:
        viewer = await _require_user_id(authorization)

        tgt = str(target_user_id or "").strip()
        if not tgt:
            return JSONResponse(
                status_code=400,
                content={"detail": "target_user_id が不正です", "code": "invalid_target_user_id"},
            )

        await require_contact_available(viewer, tgt)
        prof = await _get_profile_row(tgt)
        if not prof:
            raise HTTPException(status_code=404, detail="User not found")

        # Determine friend_code visibility
        if str(viewer) == str(tgt):
            can_view = True
            reason = "self"
        else:
            srow = await _get_or_create_settings(tgt)
            is_public = bool(
                srow.get("is_friend_code_public") if srow.get("is_friend_code_public") is not None else True
            )
            can_view = bool(is_public)
            reason = "public" if can_view else "hidden_by_user_setting"

        friend_code: Optional[str] = None
        raw_fc = prof.get("friend_code")
        if can_view and isinstance(raw_fc, str) and raw_fc.strip():
            friend_code = raw_fc.strip()

        return AccountProfileResponse(
            target_user_id=str(tgt),
            display_name=(prof.get("display_name") if isinstance(prof.get("display_name"), str) else None),
            connect_code=(prof.get("myprofile_code") if isinstance(prof.get("myprofile_code"), str) else None),
            myprofile_code=(prof.get("myprofile_code") if isinstance(prof.get("myprofile_code"), str) else None),
            share_code=friend_code,
            friend_code=friend_code,
            share_code_visibility=ShareCodeVisibilityInfo(can_view=can_view, reason=reason),
            friend_code_visibility=FriendCodeVisibilityInfo(can_view=can_view, reason=reason),
        )
