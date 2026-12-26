from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set
from uuid import UUID

from fastapi import HTTPException

from follow_content_visibility import filter_piece_visible_owner_ids

from supabase_client import (
    sb_get as _sb_get_shared,
    sb_post_rpc as _sb_post_rpc_shared,
)

logger = logging.getLogger("piece.public_read.store")

# Import compatibility for the archived generated-piece module only.
MYMODEL_REFLECTIONS_READ_TABLE = (
    os.getenv("COCOLON_MYMODEL_REFLECTIONS_READ_TABLE")
    or os.getenv("MYMODEL_REFLECTIONS_READ_TABLE")
    or "mymodel_reflections_read"
).strip() or "mymodel_reflections_read"


def quoted_in(values: Set[str]) -> str:
    vals = [str(v) for v in values if str(v).strip()]
    vals_sorted = sorted(vals)
    inner = ",".join([f'"{v}"' for v in vals_sorted])
    return f"in.({inner})"


async def sb_get(path: str, *, params: Optional[Dict[str, str]] = None):
    return await _sb_get_shared(path, params=params, timeout=8.0)


async def sb_get_json(path: str, *, params: Dict[str, str]) -> List[Dict[str, Any]]:
    resp = await sb_get(path, params=params)
    if resp.status_code >= 300:
        logger.error("Supabase GET failed: %s %s", resp.status_code, (resp.text or "")[:1200])
        raise HTTPException(status_code=502, detail="ピースの読み込みに失敗しました")
    try:
        data = resp.json()
    except Exception:
        return []
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    return []


async def has_myprofile_link(*, viewer_user_id: str, owner_user_id: str) -> bool:
    return bool(await filter_piece_visible_owner_ids(viewer_user_id, {owner_user_id}))


async def fetch_native_public_piece_posts(*, viewer_user_id: str, target_user_id: Optional[str],
                                         following_only: bool, sort: str, limit: int,
                                         include_resonance: bool = False) -> list[dict]:
    """The service RPC projects only pieces visible in the current follower feed."""
    try:
        viewer_id = str(UUID(viewer_user_id))
    except (ValueError, AttributeError):
        raise HTTPException(status_code=401, detail="Invalid token") from None
    try:
        target_id = str(UUID(target_user_id)) if target_user_id else None
    except (ValueError, AttributeError):
        raise HTTPException(status_code=422, detail="Invalid Piece author") from None

    try:
        function = "piece_read_resonance_feed_v2" if include_resonance else "piece_read_public_feed_v2"
        response = await _sb_post_rpc_shared(function, {
            "p_viewer_user_id": viewer_id,
            "p_target_owner_user_id": target_id,
            "p_following_only": following_only,
            "p_sort": sort,
            "p_limit": limit,
        }, timeout=8.0)
        if response.status_code != 200:
            raise ValueError
        rows = response.json()
        return _validate_native_posts(rows, viewer_id, limit, target_id=target_id,
                                     following_only=following_only, include_resonance=include_resonance)
    except Exception:
        # Do not pass raw Supabase errors, diagnostics or unverified rows to the client.
        raise HTTPException(status_code=503, detail="Piece publication unavailable",
                            headers={"Cache-Control": "private, no-store"}) from None


def _native_piece_uuid(public_id: str) -> str:
    if type(public_id) is not str or not public_id.startswith("piece:"):
        raise ValueError
    piece_id = str(UUID(public_id[6:]))
    if public_id != "piece:" + piece_id:
        raise ValueError
    return piece_id


async def fetch_native_piece_unread_state(
    viewer_user_id: str, public_ids: Optional[Set[str]] = None, *, limit: int = 21,
) -> dict:
    """Read the latest feed candidates or just the state of the supplied page."""
    headers = {"Cache-Control": "private, no-store"}
    try:
        piece_ids = None if public_ids is None else sorted(_native_piece_uuid(iid) for iid in public_ids)
        response = await _sb_post_rpc_shared("piece_read_public_unread_v2", {
            "p_viewer_user_id": str(UUID(viewer_user_id)),
            "p_piece_ids": piece_ids,
            "p_feed_limit": limit,
        }, timeout=8.0)
        body = response.json()
        if response.status_code != 200 or type(body) is not dict:
            raise ValueError
        if public_ids is not None:
            eligible = body.get("eligible_ids")
            unread = body.get("unread_ids")
            if (type(eligible) is not list or type(unread) is not list
                    or any(type(iid) is not str for iid in eligible + unread)
                    or not set(unread) <= set(eligible) <= public_ids):
                raise ValueError
        else:
            rows = body.get("items")
            if type(rows) is not list or len(rows) > limit:
                raise ValueError
            for row in rows:
                _native_piece_uuid(row["public_id"])
                owner = str(UUID(row["owner_user_id"]))
                published = datetime.fromisoformat(row["published_at"])
                if (published.utcoffset() is None or type(row["is_new"]) is not bool
                        or (owner == viewer_user_id and row["is_new"])):
                    raise ValueError
                row["published_at"] = published.astimezone(timezone.utc).isoformat()
        return body
    except Exception:
        raise HTTPException(503, "Piece unread state unavailable", headers=headers) from None


async def mark_native_piece_read(viewer_user_id: str, public_id: str) -> None:
    headers = {"Cache-Control": "private, no-store"}
    try:
        piece_id = _native_piece_uuid(public_id)
    except ValueError:
        raise HTTPException(404, "Piece not found", headers=headers) from None
    try:
        response = await _sb_post_rpc_shared("piece_mark_public_read_v2", {
            "p_viewer_user_id": str(UUID(viewer_user_id)), "p_piece_id": piece_id,
        }, timeout=8.0)
        body = response.json()
        if response.status_code == 400 and isinstance(body, dict) and body.get("message") == "PIECE_NOT_FOUND":
            raise HTTPException(404, "Piece not found", headers=headers)
        if response.status_code != 200 or body != public_id:
            raise ValueError
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Piece read marker unavailable", headers=headers) from None


def _validate_native_posts(rows, viewer_id, limit, *, target_id=None, following_only=False,
                           include_resonance=False, history=False):
    if type(rows) is not list or len(rows) > limit:
        raise ValueError
    keys = {"public_id", "owner_user_id", "body", "published_at"}
    if include_resonance:
        keys.update({"resonances", "is_resonated", "can_resonate"})
    if history:
        keys.add("saved_at")
    result, seen = [], set()
    for row in rows:
        if type(row) is not dict or set(row) != keys:
            raise ValueError
        piece_id = _native_piece_uuid(row["public_id"])
        owner_id = str(UUID(row["owner_user_id"]))
        published = datetime.fromisoformat(row["published_at"])
        if (piece_id in seen or (target_id is not None and owner_id != target_id)
                or (target_id is None and following_only and owner_id == viewer_id)
                or type(row["body"]) is not str or not row["body"].strip()
                or published.utcoffset() is None):
            raise ValueError
        seen.add(piece_id)
        clean = {**row, "owner_user_id": owner_id, "published_at": published.astimezone(timezone.utc).isoformat()}
        if include_resonance and (type(row["resonances"]) is not int or row["resonances"] < 0
                or type(row["is_resonated"]) is not bool or type(row["can_resonate"]) is not bool
                or row["can_resonate"] != (owner_id != viewer_id)
                or (row["is_resonated"] and (not row["can_resonate"] or row["resonances"] == 0))):
            raise ValueError
        if history:
            saved = datetime.fromisoformat(row["saved_at"])
            if not row["is_resonated"] or saved.utcoffset() is None:
                raise ValueError
            clean["saved_at"] = saved.astimezone(timezone.utc).isoformat()
        result.append(clean)
    return result


async def set_native_piece_resonance(viewer_user_id: str, public_id: str, resonated: bool) -> dict:
    headers = {"Cache-Control": "private, no-store"}
    try:
        piece_id = _native_piece_uuid(public_id)
    except ValueError:
        raise HTTPException(404, "Piece not found", headers=headers) from None
    try:
        response = await _sb_post_rpc_shared("piece_set_resonance_v2", {
            "p_viewer_user_id": str(UUID(viewer_user_id)), "p_piece_id": piece_id,
            "p_resonated": resonated,
        }, timeout=8.0)
        row = response.json()
        if response.status_code == 400 and isinstance(row, dict) and row.get("message") == "PIECE_NOT_FOUND":
            raise HTTPException(404, "Piece not found", headers=headers)
        if (response.status_code != 200 or type(row) is not dict
                or set(row) != {"public_id", "resonated", "resonances"}
                or row["public_id"] != public_id or row["resonated"] is not resonated
                or type(row["resonances"]) is not int or row["resonances"] < int(resonated)):
            raise ValueError
        return {"q_instance_id": public_id, "resonated": resonated, "resonances": row["resonances"]}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Piece resonance unavailable", headers=headers) from None


async def fetch_native_resonance_history(*, viewer_user_id: str, order: str, limit: int, offset: int,
                                         retention: dict) -> tuple[list[dict], int]:
    try:
        viewer_id = str(UUID(viewer_user_id))
        response = await _sb_post_rpc_shared("piece_read_resonance_history_v2", {
            "p_viewer_user_id": viewer_id, "p_order": order, "p_limit": limit, "p_offset": offset,
            "p_since": retention.get("gte_iso"), "p_until": retention.get("lt_iso"),
        }, timeout=8.0)
        body = response.json()
        if (response.status_code != 200 or type(body) is not dict or set(body) != {"total_items", "items"}
                or type(body["total_items"]) is not int or body["total_items"] < 0):
            raise ValueError
        rows = _validate_native_posts(body["items"], viewer_id, limit, include_resonance=True, history=True)
        if len(rows) != min(limit, max(0, body["total_items"] - offset)):
            raise ValueError
        return rows, body["total_items"]
    except Exception:
        raise HTTPException(503, "Piece resonance history unavailable",
                            headers={"Cache-Control": "private, no-store"}) from None


async def fetch_profiles_by_ids(user_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    ids = [str(x).strip() for x in (user_ids or []) if str(x).strip()]
    if not ids:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    chunk_size = 200
    for i in range(0, len(ids), chunk_size):
        chunk = ids[i : i + chunk_size]
        rows = await sb_get_json(
            "/rest/v1/profiles",
            params={
                "select": "id,display_name,friend_code,myprofile_code",
                "id": quoted_in(set(chunk)),
                "limit": str(len(chunk)),
            },
        )
        for r in rows:
            if isinstance(r, dict) and r.get("id") is not None:
                out[str(r.get("id"))] = r
    return out


async def fetch_followed_owner_ids(
    *, viewer_user_id: str, limit: int = 5000, require_available: bool = False, received_only: bool = False,
) -> Set[str]:
    if not viewer_user_id:
        return set()
    try:
        rows = await sb_get_json(
            "/rest/v1/myprofile_links",
            params={
                "select": "owner_user_id",
                "viewer_user_id": f"eq.{viewer_user_id}",
                "limit": str(int(limit)),
            },
        )
    except Exception:
        if require_available:
            raise
        return set()
    out: Set[str] = set()
    for r in rows:
        oid = str((r or {}).get("owner_user_id") or "").strip()
        if oid:
            out.add(oid)
    return await filter_piece_visible_owner_ids(viewer_user_id, out, received_only=received_only)
