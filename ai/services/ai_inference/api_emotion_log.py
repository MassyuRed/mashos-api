# -*- coding: utf-8 -*-
"""Current EmotionLog API entrypoint.

This module now owns the current-vocabulary EmotionLog feed / unread route
definitions. Legacy aggregate entrypoints may still delegate here during the
rename-safe / split-safe phase.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import ConfigDict, Field, StrictInt

from api_follow import (
    FriendUnreadMarkReadBody,
    FriendUnreadMarkReadResponse,
    FriendUnreadStatusResponse,
    _build_friend_feed_response_items,
    _emotion_log_feed_head_created_at_for_viewer,
    _extract_bearer_token,
    _fetch_last_read_at,
    _fetch_live_emotion_log_read_state,
    _has_newer_iso,
    _invalidate_friend_api_caches,
    _parse_iso_utc,
    _resolve_user_id_from_token,
    _upsert_last_read_at,
    get_friend_unread_status_payload_for_user,
)
from emotion_follower_visibility import _query_result, _validate_feed_rows

EmotionLogUnreadStatusResponse = FriendUnreadStatusResponse
EmotionLogFeedMarkReadResponse = FriendUnreadMarkReadResponse
get_emotion_log_unread_status_payload_for_user = get_friend_unread_status_payload_for_user

_PAGE_SIZE = 20
_DISPLAYED_ONLY = "displayed_ids_only"


class EmotionLogFeedMarkReadBody(FriendUnreadMarkReadBody):
    model_config = ConfigDict(extra="forbid", strict=True)
    displayed_ids: Optional[list[StrictInt]] = Field(default=None, min_length=1, max_length=_PAGE_SIZE)


async def _older_page(viewer: str, before_id: str) -> list[dict]:
    if not re.fullmatch(r"[1-9][0-9]{0,18}", before_id) or int(before_id) >= 2**63:
        raise HTTPException(422, "Invalid emotion log cursor")
    cursor = int(before_id)
    try:
        rows = await _query_result("emlis_notice_page", {"p_viewer": viewer, "p_before": cursor})
        if rows is None:
            raise HTTPException(409, "Emotion log cursor no longer available")
        _validate_feed_rows(rows, viewer, _PAGE_SIZE, with_read_state=True)
        ids = [row["id"] for row in rows]
        if (any(type(i) is not int or not 0 < i < 2**63 or i == cursor for i in ids)
                or len(set(ids)) != len(ids)):
            raise RuntimeError("Invalid emotion log page")
    except RuntimeError:
        raise HTTPException(503, "Emotion log unavailable") from None
    return rows


def register_emotion_log_routes(app: FastAPI) -> None:
    """Register current EmotionLog feed / unread routes on the given FastAPI app."""

    @app.get("/emotion-log/feed", response_model=Dict[str, Any])
    async def get_emotion_log_feed(
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
        response: Response = None,
        before_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        me = await _resolve_user_id_from_token(access_token)

        if response is not None:
            response.headers["Cache-Control"] = "private, no-store"
        # A READY projection can predate the author's latest cutoff.
        if before_id is None:
            rows = (await _fetch_live_emotion_log_read_state(me, limit=_PAGE_SIZE))["items"]
        else:
            rows = await _older_page(me, before_id)
        return {"status": "ok", "items": _build_friend_feed_response_items(rows),
                "supports_displayed_ids": True}

    @app.get("/emotion-log/unread-status", response_model=FriendUnreadStatusResponse)
    async def get_friend_unread_status(
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
        response: Response = None,
    ) -> FriendUnreadStatusResponse:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        me = await _resolve_user_id_from_token(access_token)
        if response is not None:
            response.headers["Cache-Control"] = "private, no-store"
        payload = await get_friend_unread_status_payload_for_user(me)
        return FriendUnreadStatusResponse(**payload)

    @app.post("/emotion-log/unread/read-feed", response_model=FriendUnreadMarkReadResponse)
    async def post_emotion_log_feed_mark_read(
        body: Optional[EmotionLogFeedMarkReadBody] = None,
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> FriendUnreadMarkReadResponse:
        access_token = _extract_bearer_token(authorization)
        if not access_token:
            raise HTTPException(status_code=401, detail="Authorization header with Bearer token is required")

        me = await _resolve_user_id_from_token(access_token)
        if body is not None and "displayed_ids" in body.model_fields_set:
            # Older API versions reject this marker instead of advancing the
            # whole timestamp cursor when they encounter an unknown ID list.
            ids = body.displayed_ids
            if (body.last_seen_created_at != _DISPLAYED_ONLY or not ids
                    or len(ids) != len(set(ids)) or any(not 0 < i < 2**63 for i in ids)):
                raise HTTPException(422, "Invalid displayed emotion log entries")
            try:
                saved = await _query_result("emlis_notice_read", {"p_viewer": me, "p_ids": ids})
            except RuntimeError:
                raise HTTPException(503, "Emotion log unavailable") from None
            if saved is False:
                raise HTTPException(409, "Displayed emotion logs no longer available")
            if saved is not True:
                raise HTTPException(503, "Emotion log receipt unavailable")
            await _invalidate_friend_api_caches(me)
            return FriendUnreadMarkReadResponse(last_read_at=await _fetch_last_read_at("friend_feed_reads", me))

        requested_last_read_at = str((body.last_seen_created_at if body else "") or "").strip() or None
        if requested_last_read_at and _parse_iso_utc(requested_last_read_at) is None:
            raise HTTPException(status_code=422, detail="Invalid displayed emotion log timestamp")
        current_last_read_at, latest_feed_created_at = await asyncio.gather(
            _fetch_last_read_at("friend_feed_reads", me),
            _emotion_log_feed_head_created_at_for_viewer(me),
        )
        if requested_last_read_at and _has_newer_iso(requested_last_read_at, latest_feed_created_at):
            raise HTTPException(status_code=409, detail="Displayed emotion log is no longer available")

        candidate_last_read_at = (
            requested_last_read_at
            or latest_feed_created_at
            or datetime.now(timezone.utc).isoformat()
        )
        last_read_at = (
            current_last_read_at
            if _has_newer_iso(current_last_read_at, candidate_last_read_at)
            else candidate_last_read_at
        )
        if last_read_at == current_last_read_at:
            return FriendUnreadMarkReadResponse(last_read_at=last_read_at)

        ok = await _upsert_last_read_at("friend_feed_reads", me, last_read_at)
        if not ok:
            raise HTTPException(status_code=502, detail="Failed to mark friend feed as read")

        await _invalidate_friend_api_caches(me)
        return FriendUnreadMarkReadResponse(last_read_at=last_read_at)


__all__ = [
    "EmotionLogUnreadStatusResponse",
    "EmotionLogFeedMarkReadBody",
    "EmotionLogFeedMarkReadResponse",
    "get_emotion_log_unread_status_payload_for_user",
    "register_emotion_log_routes",
]
