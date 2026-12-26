"""Shared recommendation and history policy for the current feed.
Keep the old response names for compatibility imports, never query the old store.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from access_policy.viewer_access_policy import (
    piece_viewer_history_retention as _piece_viewer_history_retention_from_policy,
    resolve_viewer_tier_str as _resolve_viewer_tier_str_from_policy,
)
from supabase_client import sb_get as _sb_get_shared

logger = logging.getLogger("piece.recommendations")

def _viewer_history_retention(viewer_tier: Any, *, now_utc: Optional[datetime] = None) -> Tuple[str, Dict[str, Any]]:
    return _piece_viewer_history_retention_from_policy(viewer_tier, now_utc=now_utc)


async def _resolve_subscription_tier_str_for_user(user_id: str) -> str:
    return await _resolve_viewer_tier_str_from_policy(user_id)


async def _resolve_history_retention_for_user(
    user_id: str,
    *,
    now_utc: Optional[datetime] = None,
) -> Tuple[str, Dict[str, Any]]:
    tier_str = await _resolve_subscription_tier_str_for_user(user_id)
    return _viewer_history_retention(tier_str, now_utc=now_utc)


VISIBILITY_TABLE = (os.getenv("COCOLON_VISIBILITY_SETTINGS_TABLE", "account_visibility_settings") or "account_visibility_settings").strip()


# ----------------------------
# Models
# ----------------------------


class QnaListItem(BaseModel):
    title: str
    q_key: str
    q_instance_id: str
    generated_at: Optional[str] = None
    views: int = 0
    resonances: int = 0
    discoveries: int = 0
    is_new: bool = False


class QnaListMeta(BaseModel):
    viewer_user_id: str
    target_user_id: str
    subscription_tier: str
    view_tier: str
    build_tier: str
    effective_tier: str
    total_items: int


class QnaListResponse(BaseModel):
    items: List[QnaListItem]
    meta: QnaListMeta


class QnaDetailResponse(BaseModel):
    title: str
    body: str
    q_key: str
    q_instance_id: str
    views: int = 0
    resonances: int = 0
    discoveries: int = 0
    is_new: bool = False
    is_resonated: bool = False
    my_discovery_latest: Optional[Dict[str, Any]] = None
    my_discovery_latest_loaded: bool = False


class QnaViewRequest(BaseModel):
    q_instance_id: str = Field(..., description="<target_user_id>:<question_id>")
    q_key: Optional[str] = Field(None, description="Optional; derived if omitted")


class QnaViewResponse(BaseModel):
    status: str = "ok"
    q_key: str
    q_instance_id: str
    views: int
    resonances: int
    is_new: bool = False


class QnaResonanceRequest(BaseModel):
    q_instance_id: str = Field(..., description="<target_user_id>:<question_id>")
    q_key: Optional[str] = Field(None, description="Optional; derived if omitted")


class QnaResonanceResponse(BaseModel):
    status: str
    q_key: str
    q_instance_id: str
    resonated: bool
    views: int
    resonances: int


# --- Echoes ---

class QnaEchoesSubmitRequest(BaseModel):
    q_instance_id: str = Field(..., description="<target_user_id>:<question_id>")
    q_key: Optional[str] = Field(None, description="Optional; derived if omitted")
    strength: str = Field(..., description="small | medium | large")
    memo: Optional[str] = Field(None, description="Optional memo text")


class QnaEchoesSubmitResponse(BaseModel):
    status: str = Field("ok", description="ok")
    q_key: str
    q_instance_id: str
    strength: str
    memo: Optional[str] = None
    resonated: bool = True
    views: int = 0
    resonances: int = 0


class QnaEchoesDeleteRequest(BaseModel):
    q_instance_id: str = Field(..., description="<target_user_id>:<question_id>")
    q_key: Optional[str] = Field(None, description="Optional; derived if omitted")


class QnaEchoesDeleteResponse(BaseModel):
    status: str = Field("ok", description="ok")
    q_key: str
    q_instance_id: str
    resonated: bool = False
    views: int = 0
    resonances: int = 0


class QnaEchoesHistoryItem(BaseModel):
    strength: str
    created_at: str


class QnaEchoesHistoryResponse(BaseModel):
    status: str = Field("ok", description="ok")
    q_key: str
    q_instance_id: str
    subscription_tier: str
    total: int = 0
    count_small: int = 0
    count_medium: int = 0
    count_large: int = 0
    my_strength: Optional[str] = None
    my_memo: Optional[str] = None
    limit: int = 0
    offset: int = 0
    has_more: bool = False
    next_offset: Optional[int] = None
    retention_mode: Optional[str] = None
    is_limited: bool = False
    items: List[QnaEchoesHistoryItem] = Field(default_factory=list)


class QnaSavedReflectionItem(BaseModel):
    q_instance_id: str
    q_key: str
    title: str
    owner_user_id: str
    owner_display_name: Optional[str] = None
    saved_at: str
    source_type: Optional[str] = None
    body: Optional[str] = None
    created_at: Optional[str] = None
    views: int = 0
    resonances: int = 0
    is_new: bool = False
    is_resonated: bool = True
    can_resonate: bool = True
    owner: Dict[str, Any] = Field(default_factory=dict)
    question: Dict[str, Any] = Field(default_factory=dict)
    metrics: Dict[str, Any] = Field(default_factory=dict)
    viewer_state: Dict[str, Any] = Field(default_factory=dict)


class QnaSavedReflectionsResponse(BaseModel):
    status: str = Field("ok", description="ok")
    order: str = Field("newest", description="newest | oldest")
    total_items: int = 0
    limit: int = 0
    offset: int = 0
    items: List[QnaSavedReflectionItem] = Field(default_factory=list)


class QnaUnreadResponse(BaseModel):
    status: str = Field("ok", description="ok")
    viewer_user_id: str
    target_user_id: str
    total_items: int = 0
    unread_count: int = 0
    has_unread: bool = False


class QnaUnreadStatusResponse(BaseModel):
    status: str = Field("ok", description="ok")
    viewer_user_id: str
    scope: str = Field("accessible", description="accessible")
    accessible_target_count: int = 0
    self_has_unread: bool = False
    following_has_unread: bool = False
    has_unread: bool = False


class QnaHolderUser(BaseModel):
    id: str
    display_name: Optional[str] = None
    friend_code: Optional[str] = None
    myprofile_code: Optional[str] = None
    is_following: bool = False


class QnaRecommendUsersResponse(BaseModel):
    status: str = Field("ok", description="ok")
    days: int = Field(7, description="Activity window in days")
    total_items: int
    users: List[QnaHolderUser]

# ----------------------------
# Supabase helpers
# ----------------------------


async def _sb_get(path: str, *, params: Optional[Dict[str, str]] = None) -> httpx.Response:
    return await _sb_get_shared(path, params=params, timeout=8.0)



async def _filter_recommendation_enabled(user_ids: List[str]) -> List[str]:
    """Filter out users who have is_recommendation_enabled = false.

    Missing settings rows in a valid, successful read use the public default.
    A failed or malformed read cannot establish a user's recommendation choice.
    """
    ids = [str(x).strip() for x in (user_ids or []) if str(x).strip()]
    if not ids:
        return []

    enabled_set: Set[str] = set()

    # Chunk to avoid huge query strings.
    chunk_size = 200
    for i in range(0, len(ids), chunk_size):
        chunk = ids[i : i + chunk_size]
        in_list = ",".join(chunk)
        try:
            resp = await _sb_get(
                f"/rest/v1/{VISIBILITY_TABLE}",
                params={
                    "select": "user_id,is_recommendation_enabled",
                    "user_id": f"in.({in_list})",
                },
            )
            if resp.status_code >= 300:
                logger.warning(
                    "Supabase visibility settings fetch failed (recommendation filter): %s",
                    resp.status_code,
                )
                continue
            rows = resp.json()
        except Exception:
            logger.warning("Supabase visibility settings unavailable (recommendation filter)")
            continue
        if (not isinstance(rows, list)
                or any(not isinstance(r, dict)
                       or not isinstance(r.get("user_id"), str)
                       or r["user_id"] not in chunk
                       or type(r.get("is_recommendation_enabled")) is not bool
                       for r in rows)
                or len({r["user_id"] for r in rows}) != len(rows)):
            logger.warning(
                "Supabase visibility settings malformed (recommendation filter)"
            )
            continue
        enabled_set.update(chunk)
        for r in rows:
            if r["is_recommendation_enabled"] is False:
                enabled_set.discard(r["user_id"])

    # Preserve original order.
    return [uid for uid in ids if uid in enabled_set]


def _quoted_in(values: Set[str]) -> str:
    """Build PostgREST `in.(...)` value with quotes.

    Example: in.("a","b")
    """

    vals = [str(v) for v in values if str(v).strip()]
    vals_sorted = sorted(vals)
    inner = ",".join([f'"{v}"' for v in vals_sorted])
    return f"in.({inner})"


async def _fetch_profiles_by_ids(user_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """Bulk fetch profiles by ids (service_role)."""
    ids = [str(x).strip() for x in (user_ids or []) if str(x).strip()]
    if not ids:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    chunk_size = 200
    for i in range(0, len(ids), chunk_size):
        chunk = ids[i : i + chunk_size]
        resp = await _sb_get(
            "/rest/v1/profiles",
            params={
                "select": "id,display_name,friend_code,myprofile_code",
                "id": _quoted_in(set(chunk)),
                "limit": str(len(chunk)),
            },
        )
        if resp.status_code >= 300:
            logger.error("Supabase profiles select failed: %s %s", resp.status_code, resp.text[:1500])
            raise HTTPException(status_code=502, detail="Failed to load profiles")
        rows = resp.json()
        if isinstance(rows, list):
            for r in rows:
                if isinstance(r, dict) and r.get("id") is not None:
                    out[str(r.get("id"))] = r
    return out


async def _fetch_followed_owner_ids(*, viewer_user_id: str, limit: int = 5000) -> Set[str]:
    """Fetch all owner_user_id that viewer is following (best-effort).

    This avoids very long `in.(...)` filters when candidate lists are large.
    """
    if not viewer_user_id:
        return set()
    resp = await _sb_get(
        "/rest/v1/myprofile_links",
        params={
            "select": "owner_user_id",
            "viewer_user_id": f"eq.{viewer_user_id}",
            "limit": str(int(limit)),
        },
    )
    if resp.status_code >= 300:
        logger.error("Supabase myprofile_links select failed: %s %s", resp.status_code, resp.text[:1500])
        return set()
    rows = resp.json()
    out: Set[str] = set()
    if isinstance(rows, list):
        for r in rows:
            oid = str((r or {}).get("owner_user_id") or "").strip()
            if oid:
                out.add(oid)
    return out


async def _fetch_active_user_ids(*, since_iso: str, scan_limit: int) -> Set[str]:
    """Only current activity contributes to recommendations."""
    out: Set[str] = set()
    # 1) emotions
    try:
        resp1 = await _sb_get(
            "/rest/v1/emotions",
            params={
                "select": "user_id,created_at",
                "created_at": f"gte.{since_iso}",
                "order": "created_at.desc",
                "limit": str(int(scan_limit)),
            },
        )
        if resp1.status_code < 300:
            rows1 = resp1.json()
            if isinstance(rows1, list):
                for r in rows1:
                    uid = str((r or {}).get("user_id") or "").strip()
                    if uid:
                        out.add(uid)
        else:
            logger.error("Supabase emotions select failed: %s %s", resp1.status_code, resp1.text[:800])
    except Exception as exc:
        logger.warning("active users: emotions fetch failed: %s", exc)
    return out


PieceLibraryResponse = QnaListResponse
PieceDetailResponse = QnaDetailResponse
PieceViewResponse = QnaViewResponse
PieceResonanceResponse = QnaResonanceResponse
PieceResonanceSubmitResponse = QnaEchoesSubmitResponse
PieceResonanceDeleteResponse = QnaEchoesDeleteResponse
PieceResonanceHistoryResponse = QnaEchoesHistoryResponse
PieceResonancePiecesResponse = QnaSavedReflectionsResponse
PieceUnreadResponse = QnaUnreadResponse
PieceUnreadStatusResponse = QnaUnreadStatusResponse
PieceRecommendUsersResponse = QnaRecommendUsersResponse
PieceViewRequest = QnaViewRequest
PieceResonanceRequest = QnaResonanceRequest
PieceResonanceSubmitRequest = QnaEchoesSubmitRequest
PieceResonanceDeleteRequest = QnaEchoesDeleteRequest


def register_piece_runtime_routes(app: FastAPI) -> None:
    async def retired_piece_operation():
        raise HTTPException(410, "This legacy Piece operation has ended")

    for method, path, name in (
        ('GET', '/piece/library', 'qna_list'),
        ('GET', '/piece/unread', 'qna_unread'),
        ('GET', '/piece/unread-status', 'qna_unread_status'),
        ('GET', '/piece/detail', 'qna_detail'),
        ('POST', '/piece/view', 'qna_view'),
        ('POST', '/piece/resonance', 'qna_resonance'),
        ('GET', '/piece/resonances/pieces', 'qna_echoes_reflections'),
        ('POST', '/piece/resonances/submit', 'qna_echoes_submit'),
        ('POST', '/piece/resonances/delete', 'qna_echoes_delete'),
        ('GET', '/piece/resonances/history', 'qna_echoes_history'),
    ):
        app.add_api_route(path, retired_piece_operation, methods=[method], name=name, include_in_schema=False)


__all__ = [
    "PieceLibraryResponse",
    "PieceDetailResponse",
    "PieceViewResponse",
    "PieceResonanceResponse",
    "PieceResonanceSubmitResponse",
    "PieceResonanceDeleteResponse",
    "PieceResonanceHistoryResponse",
    "PieceResonancePiecesResponse",
    "PieceUnreadResponse",
    "PieceUnreadStatusResponse",
    "PieceRecommendUsersResponse",
    "PieceViewRequest",
    "PieceResonanceRequest",
    "PieceResonanceSubmitRequest",
    "PieceResonanceDeleteRequest",
    "QnaListResponse",
    "QnaDetailResponse",
    "QnaViewResponse",
    "QnaResonanceResponse",
    "QnaEchoesSubmitResponse",
    "QnaEchoesDeleteResponse",
    "QnaEchoesHistoryResponse",
    "QnaSavedReflectionsResponse",
    "QnaUnreadResponse",
    "QnaUnreadStatusResponse",
    "QnaRecommendUsersResponse",
    "QnaViewRequest",
    "QnaResonanceRequest",
    "QnaEchoesSubmitRequest",
    "QnaEchoesDeleteRequest",
    "register_piece_runtime_routes",
]
