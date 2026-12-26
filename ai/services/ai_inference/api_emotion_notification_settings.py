# -*- coding: utf-8 -*-
"""Current EmotionNotification settings API entrypoint.

This module now owns the current-vocabulary EmotionNotification settings route
definitions. Legacy aggregate entrypoints may still delegate here during the
rename-safe / split-safe phase.
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
from typing import List, Optional
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Response
from pydantic import BaseModel, ConfigDict, model_validator

from supabase_client import sb_post_rpc

from api_emotion_submit import (
    EMOTION_NOTIFICATION_GLOBAL_OWNER_ID,
    EMOTION_NOTIFICATION_GLOBAL_OWNER_IDS,
)
from api_follow import (
    FriendNotificationSettingItem,
    FriendNotificationSettingResponse,
    FriendNotificationSettingsResponse,
    FriendNotificationSettingUpsertBody,
    _extract_bearer_token,
    _invalidate_friend_api_caches,
    _resolve_user_id_from_token,
    _sb_get,
    _sb_post,
    logger,
)

EmotionNotificationSettingUpsertBody = FriendNotificationSettingUpsertBody
EmotionNotificationSettingItem = FriendNotificationSettingItem
EmotionNotificationSettingResponse = FriendNotificationSettingResponse
EmotionNotificationSettingsResponse = FriendNotificationSettingsResponse

# Current bridge view is backend read-only. Keep write/update/insert paths on
# public.friend_notification_settings and use this table only for SELECT-only reads.
EMOTION_NOTIFICATION_SETTINGS_READ_TABLE = (
    os.getenv("COCOLON_EMOTION_NOTIFICATION_SETTINGS_READ_TABLE")
    or os.getenv("COCOLON_FRIEND_NOTIFICATION_SETTINGS_READ_TABLE")
    or "emotion_notification_settings"
).strip() or "emotion_notification_settings"


class PushPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    user_id: str
    all: bool
    emotion: bool
    follow_request: bool
    watashi_map: bool | None
    theme: bool | None


class PushPreferenceChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    all: bool | None = None
    emotion: bool | None = None
    follow_request: bool | None = None
    watashi_map: bool | None = None
    theme: bool | None = None

    @model_validator(mode="after")
    def one_switch(self):
        if len(self.model_fields_set) != 1 or None in self.model_dump(exclude_unset=True).values():
            raise ValueError("Choose one notification preference")
        return self


async def _preference_owner(authorization: Optional[str] = Header(default=None, alias="Authorization")) -> str:
    token = _extract_bearer_token(authorization)
    if not token:
        raise HTTPException(401, "Authorization required")
    return await _resolve_user_id_from_token(token)


async def _preferences(owner: str, change: PushPreferenceChange | None = None, *, legacy=False) -> PushPreferences:
    rpc = "emlis_push_preferences"
    arguments = {"p_user_id": owner}
    if change is not None:
        field, value = next(iter(change.model_dump(exclude_unset=True).items()))
        rpc = "emlis_push_preferences_update"
        arguments.update(p_field=field, p_enabled=value, p_legacy=legacy)
    try:
        result = await sb_post_rpc(rpc, arguments, timeout=6.0)
        data = result.json()
        if result.status_code >= 300:
            if isinstance(data, dict) and data.get("code") == "42501" and data.get("message") in (
                "paid_plan_required", "deep_insight_paid_plan_required",
            ):
                raise HTTPException(403, "paid_plan_required")
            raise HTTPException(503, "push_preferences_unavailable")
        prefs = PushPreferences.model_validate(data)
        if prefs.user_id != owner:
            raise ValueError("Wrong settings owner")
        return prefs
    except (httpx.HTTPError, TimeoutError, TypeError, ValueError, RuntimeError):
        raise HTTPException(503, "push_preferences_unavailable") from None


def register_emotion_notification_settings_routes(app: FastAPI) -> None:
    """Register current EmotionNotification settings routes on the given FastAPI app."""

    @app.get("/account/push-preferences", response_model=PushPreferences)
    async def read_push_preferences(response: Response, owner: str = Depends(_preference_owner)):
        response.headers["Cache-Control"] = "private, no-store"
        return await _preferences(owner)

    @app.patch("/account/push-preferences", response_model=PushPreferences)
    async def update_push_preferences(
        change: PushPreferenceChange, response: Response, owner: str = Depends(_preference_owner),
    ):
        response.headers["Cache-Control"] = "private, no-store"
        return await _preferences(owner, change)

    @app.get("/emotion-notifications/settings", response_model=FriendNotificationSettingsResponse)
    async def list_emotion_notification_settings(
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> FriendNotificationSettingsResponse:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        me = await _resolve_user_id_from_token(access_token)

        resp = await _sb_get(
            f"/rest/v1/{EMOTION_NOTIFICATION_SETTINGS_READ_TABLE}",
            params={
                "select": "owner_user_id,is_enabled",
                "viewer_user_id": f"eq.{me}",
                "order": "owner_user_id.asc",
            },
        )

        if resp.status_code == 404:
            raise HTTPException(status_code=501, detail=f"{EMOTION_NOTIFICATION_SETTINGS_READ_TABLE} table is not configured")

        if resp.status_code >= 300:
            logger.error(
                "Supabase select %s failed: %s %s",
                EMOTION_NOTIFICATION_SETTINGS_READ_TABLE,
                resp.status_code,
                resp.text[:1500],
            )
            raise HTTPException(status_code=502, detail="Failed to query notification settings")

        rows = resp.json()
        settings: List[FriendNotificationSettingItem] = []
        if isinstance(rows, list):
            for r in rows:
                if not isinstance(r, dict):
                    continue
                fid = r.get("owner_user_id")
                enabled = r.get("is_enabled")
                if isinstance(fid, str) and fid:
                    # The viewer's own UUID is reserved for their global choice.
                    if fid == me:
                        continue
                    settings.append(
                        FriendNotificationSettingItem(
                            owner_user_id=fid,
                            friend_user_id=fid,
                            is_enabled=(True if enabled is None else bool(enabled)),
                        )
                    )

        # Previously shipped clients expect the global choice alongside per-author rows.
        prefs = await _preferences(me)
        settings.append(FriendNotificationSettingItem(
            owner_user_id=EMOTION_NOTIFICATION_GLOBAL_OWNER_ID,
            friend_user_id=EMOTION_NOTIFICATION_GLOBAL_OWNER_ID,
            is_enabled=prefs.emotion,
        ))
        return FriendNotificationSettingsResponse(status="ok", settings=settings)

    @app.post("/emotion-notifications/settings/{friend_user_id}", response_model=FriendNotificationSettingResponse)
    async def set_emotion_notification_setting(
        body: FriendNotificationSettingUpsertBody,
        friend_user_id: str = Path(..., min_length=1, max_length=128),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> FriendNotificationSettingResponse:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        me = await _resolve_user_id_from_token(access_token)
        owner_user_id = (friend_user_id or "").strip()
        if not owner_user_id:
            raise HTTPException(status_code=400, detail="friend_user_id is required")
        if owner_user_id in EMOTION_NOTIFICATION_GLOBAL_OWNER_IDS:
            saved = await _preferences(me, PushPreferenceChange(emotion=body.is_enabled), legacy=True)
            return FriendNotificationSettingResponse(
                status="ok", owner_user_id=owner_user_id, friend_user_id=owner_user_id,
                is_enabled=saved.emotion,
            )
        else:
            try:
                stored_owner_user_id = str(UUID(owner_user_id))
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid friend_user_id") from None
            if stored_owner_user_id == me:
                raise HTTPException(status_code=400, detail="You cannot set notification setting for yourself")

        is_enabled = bool(body.is_enabled)
        resp = await _sb_post(
            "/rest/v1/friend_notification_settings?on_conflict=viewer_user_id,owner_user_id",
            json={
                "viewer_user_id": me,
                "owner_user_id": stored_owner_user_id,
                "is_enabled": is_enabled,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            prefer="resolution=merge-duplicates,return=minimal",
        )
        if resp.status_code == 404:
            raise HTTPException(status_code=501, detail="friend_notification_settings table is not configured")
        if resp.status_code not in (200, 201, 204):
            logger.error(
                "Supabase upsert friend_notification_settings failed: %s",
                resp.status_code,
            )
            raise HTTPException(status_code=502, detail="Failed to save notification setting")

        await _invalidate_friend_api_caches(me)
        return FriendNotificationSettingResponse(
            status="ok",
            owner_user_id=owner_user_id,
            friend_user_id=owner_user_id,
            is_enabled=is_enabled,
        )


__all__ = [
    "EmotionNotificationSettingUpsertBody",
    "EmotionNotificationSettingItem",
    "EmotionNotificationSettingResponse",
    "EmotionNotificationSettingsResponse",
    "register_emotion_notification_settings_routes",
]
