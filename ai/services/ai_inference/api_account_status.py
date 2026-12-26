# -*- coding: utf-8 -*-
"""api_account_status.py

Account Status (public profile stats) API
----------------------------------------

Purpose
  - Provide a single, stable summary payload for the Account screen "ステータス".
  - Values are totals ("トータル").
  - Designed to be viewable by both self and other users.

Endpoint
  - GET /account/status?target_user_id=<uuid>

Auth
  - Requires Authorization: Bearer <supabase_access_token>
  - Authenticated users may read another account's status unless their contact is blocked.

Data source
  - READY account_status_summaries artifact (preferred)
  - Supabase PostgREST RPC (service role): emlis_consent_account_summary and viewer-scoped emlis_piece_account_counts

Notes
  - The API returns numbers only (no units) for i18n friendliness.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field

from api_emotion_submit import (
    _extract_bearer_token,
    _resolve_user_id_from_token,
)
from astor_account_status_store import (
    extract_account_status_totals,
    fetch_latest_ready_account_status_summary,
)
from piece_generated_metrics import get_piece_account_counts
from moderation_store import require_contact_available

# Shared Supabase HTTP client (connection pooled)
from supabase_client import (
    sb_get,
    sb_post_rpc as _sb_post_rpc_shared,
)


logger = logging.getLogger("account_status_api")

# This endpoint must never recalculate totals from an unconsented record.
ACCOUNT_STATUS_RPC = "emlis_consent_account_summary"
VISIBILITY_TABLE = (
    os.getenv("COCOLON_VISIBILITY_SETTINGS_TABLE", "account_visibility_settings")
    or "account_visibility_settings"
).strip() or "account_visibility_settings"
class AccountStatusResponse(BaseModel):
    status: str = Field("ok", description="ok")
    target_user_id: str = Field(..., description="Target user UUID")

    # Totals (numbers only)
    login_days_total: int = 0
    login_streak_max: int = 0
    input_count_total: int = 0
    input_chars_total: int = 0
    piece_generated_total: int = 0
    piece_resonances_total: int = 0
    mymodel_questions_total: int = 0
    mymodel_views_total: int = 0
    mymodel_resonances_total: int = 0
    mymodel_discoveries_total: int = 0

    # Visibility flags (current settings, joined at read time)
    is_private_account: bool = False
    is_share_code_public: bool = True
    is_friend_code_public: bool = True


async def _sb_post_rpc(fn: str, payload: Dict[str, Any]) -> Any:
    return await _sb_post_rpc_shared(fn, payload, timeout=8.0)


async def _require_user_id(authorization: Optional[str]) -> str:
    token = _extract_bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Missing bearer token")
    user_id = await _resolve_user_id_from_token(token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    return str(user_id)


def _to_int(v: Any) -> int:
    try:
        return int(v)
    except Exception:
        return 0


async def _fetch_visibility_flags(target_user_id: str) -> Dict[str, bool]:
    tgt = str(target_user_id or "").strip()
    defaults = {
        "is_private_account": False,
        "is_friend_code_public": True,
    }
    if not tgt:
        return defaults

    try:
        resp = await sb_get(
            f"/rest/v1/{VISIBILITY_TABLE}",
            params={
                "select": "user_id,is_private_account,is_friend_code_public",
                "user_id": f"eq.{tgt}",
                "limit": "1",
            },
            timeout=8.0,
        )
        if resp.status_code not in (200, 206):
            logger.warning(
                "Supabase %s fetch failed: %s %s",
                VISIBILITY_TABLE,
                resp.status_code,
                (resp.text or "")[:800],
            )
            return defaults

        data = resp.json()
        row: Dict[str, Any] = {}
        if isinstance(data, list) and data and isinstance(data[0], dict):
            row = data[0]
        elif isinstance(data, dict):
            row = data

        if not isinstance(row, dict) or not row:
            return defaults

        return {
            "is_private_account": bool(row.get("is_private_account") or False),
            "is_friend_code_public": (
                bool(row.get("is_friend_code_public"))
                if row.get("is_friend_code_public") is not None
                else True
            ),
        }
    except Exception as exc:
        logger.warning("Failed to fetch visibility flags for %s: %s", tgt, exc)
        return defaults


### NOTE
# MyModel Create was previously added here with a Python-side query (limit=1000).
# This caused inevitable drift vs. rankings and could undercount once Create grows.
# v2 moves Create aggregation into SQL (same logic as rankings), so we no longer
# add it here.


def register_account_status_routes(app: FastAPI) -> None:
    """Register /account/status endpoint."""

    @app.get("/account/status", response_model=AccountStatusResponse)
    async def account_status(
        response: Response,
        target_user_id: Optional[str] = Query(default=None),
        user_id: Optional[str] = Query(default=None),
        viewed_user_id: Optional[str] = Query(default=None),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> AccountStatusResponse:
        viewer_user_id = await _require_user_id(authorization)

        tgt = (
            str(target_user_id or "").strip()
            or str(user_id or "").strip()
            or str(viewed_user_id or "").strip()
            or str(viewer_user_id)
        )
        is_self_request = str(tgt) == str(viewer_user_id)
        if not is_self_request:
            await require_contact_available(viewer_user_id, tgt)

        visibility = await _fetch_visibility_flags(tgt)

        # Viewer-specific Piece counts must never share a target-only cache.
        response.headers["Cache-Control"] = "private, no-store"
        payload: Optional[Dict[str, int]] = None

        # Preferred path: latest READY artifact
        try:
            ready_summary = await fetch_latest_ready_account_status_summary(tgt)
            if ready_summary:
                payload = extract_account_status_totals(ready_summary)
        except Exception as exc:
            logger.warning("Failed to fetch READY account_status summary for %s: %s", tgt, exc)

        # Fallback: live RPC
        if payload is None:
            resp = await _sb_post_rpc(ACCOUNT_STATUS_RPC, {"p_target_user_id": tgt})
            if resp.status_code >= 300:
                logger.error(
                    "Supabase rpc %s failed: %s %s",
                    ACCOUNT_STATUS_RPC,
                    resp.status_code,
                    (resp.text or "")[:1500],
                )
                raise HTTPException(status_code=502, detail="Failed to fetch account status")

            data = None
            try:
                data = resp.json()
            except Exception:
                data = None

            row: Dict[str, Any] = {}
            if isinstance(data, list) and data:
                if isinstance(data[0], dict):
                    row = data[0]
            elif isinstance(data, dict):
                row = data

            payload = row

        # Do not expose stale totals from a READY summary or a legacy RPC.
        # Keep the wire aliases for older applications but fill both from the
        # same authorized read, including after a privacy or consent change.
        totals = {key: _to_int(payload.get(key)) for key in (
            "login_days_total", "login_streak_max", "input_count_total", "input_chars_total",
        )}
        try:
            generated, resonances = await get_piece_account_counts(
                viewer_user_id=str(viewer_user_id), owner_user_id=tgt,
            )
        except Exception:
            raise HTTPException(503, "Piece account totals unavailable",
                                headers={"Cache-Control": "private, no-store"}) from None
        totals.update(
            piece_generated_total=generated, mymodel_questions_total=generated,
            piece_resonances_total=resonances, mymodel_resonances_total=resonances,
            mymodel_views_total=0, mymodel_discoveries_total=0,
        )

        return AccountStatusResponse(
            status="ok",
            target_user_id=tgt,
            is_private_account=bool(visibility.get("is_private_account") or False),
            is_share_code_public=bool(visibility.get("is_friend_code_public") if visibility.get("is_friend_code_public") is not None else True),
            is_friend_code_public=bool(visibility.get("is_friend_code_public") if visibility.get("is_friend_code_public") is not None else True),
            **totals,
        )
