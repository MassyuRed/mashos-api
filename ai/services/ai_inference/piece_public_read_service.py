from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional, Set

from fastapi import HTTPException

from piece_public_read_store import (
    fetch_followed_owner_ids,
    fetch_native_piece_unread_state,
    fetch_native_public_piece_posts,
    fetch_native_resonance_history,
    fetch_profiles_by_ids,
    has_myprofile_link,
    mark_native_piece_read,
)

NEXUS_PUBLIC_FEED_DEFAULT_LIMIT = 20
_RESONANCE_REFILL_LIMIT = 100


def _normalize_public_sort(raw_sort: str) -> str:
    mode = str(raw_sort or "latest").strip().lower()
    if mode in {"latest", "oldest", "views", "resonance"}:
        return mode
    return "latest"


def _sort_nexus_items(items: List[Dict[str, Any]], sort_key: str) -> List[Dict[str, Any]]:
    mode = _normalize_public_sort(sort_key)

    def created(item: Dict[str, Any]) -> str:
        return str(item.get("created_at") or "")

    def qid(item: Dict[str, Any]) -> str:
        return str(item.get("q_instance_id") or "")

    if mode == "oldest":
        return sorted(items, key=lambda item: (created(item), qid(item)))
    if mode == "views":
        return sorted(
            items,
            key=lambda item: (
                int(((item.get("metrics") or {}).get("views") or 0)),
                int(((item.get("metrics") or {}).get("resonances") or 0)),
                created(item),
            ),
            reverse=True,
        )
    if mode == "resonance":
        return sorted(
            items,
            key=lambda item: (
                int(((item.get("metrics") or {}).get("resonances") or 0)),
                int(((item.get("metrics") or {}).get("views") or 0)),
                created(item),
            ),
            reverse=True,
        )
    return sorted(items, key=lambda item: (created(item), qid(item)), reverse=True)


async def build_nexus_reflections_payload(
    *,
    viewer_user_id: str,
    target_user_id: Optional[str],
    sort: str,
    limit: int,
    following_only: bool,
    include_piece_v2: bool = False,
    include_piece_v2_resonance: bool = False,
    include_piece_read_state: bool = False,
) -> Dict[str, Any]:
    viewer_id = str(viewer_user_id or "").strip()
    if not viewer_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    owner_filter = str(target_user_id or "").strip()
    if not include_piece_v2:
        return {"status": "ok", "sort": _normalize_public_sort(sort), "total_items": 0,
                "has_more": False, "items": []}
    if owner_filter and owner_filter != viewer_id:
        if not await has_myprofile_link(viewer_user_id=viewer_id, owner_user_id=owner_filter):
            raise HTTPException(status_code=403, detail="You are not allowed to query this MyProfile")
    fetch_oldest_first = _normalize_public_sort(sort) == "oldest"
    native_query = {
        "viewer_user_id": viewer_id,
        "target_user_id": owner_filter or None,
        "following_only": following_only,
        "sort": "oldest" if fetch_oldest_first else "latest",
        "limit": int(limit) + 1,
        "include_resonance": include_piece_v2_resonance,
    }
    native_rows = await fetch_native_public_piece_posts(**native_query)
    unread_ids = set()
    if include_piece_read_state:
        other_ids = {row["public_id"] for row in native_rows if row["owner_user_id"] != viewer_id}
        if other_ids:
            state = await fetch_native_piece_unread_state(viewer_id, other_ids)
            eligible_ids = set(state["eligible_ids"])
            native_rows = [row for row in native_rows
                           if row["owner_user_id"] == viewer_id or row["public_id"] in eligible_ids]
            unread_ids = set(state["unread_ids"])
    items = await _project_native_posts(native_rows, unread_ids=unread_ids)
    sorted_items = _sort_nexus_items(items, sort)
    total_items = len(sorted_items)
    return {
        "status": "ok",
        "sort": _normalize_public_sort(sort),
        "total_items": total_items,
        "has_more": total_items > int(limit),
        "items": sorted_items[: int(limit)],
    }


def _disclosable_posts(rows: list[dict]) -> list[dict]:
    # Posts saved before the disclosure check may still be present. Omit
    # them from displayed posts and the NEW badge without rewriting the owner's copy.
    from piece_v2_submitted_note import private_piece_disclosure
    return [row for row in rows if not private_piece_disclosure(row["body"])]


async def _project_native_posts(rows: list[dict], *, unread_ids: Optional[Set[str]] = None) -> list[dict]:
    return await _project_visible_posts(_disclosable_posts(rows), unread_ids=unread_ids)


async def _project_visible_posts(rows: list[dict], *, unread_ids: Optional[Set[str]] = None) -> list[dict]:
    if not rows:
        return []
    profiles = await fetch_profiles_by_ids(sorted({row["owner_user_id"] for row in rows}))
    unread_ids = unread_ids or set()
    items = []
    for row in rows:
        owner_id = row["owner_user_id"]
        item = {
            "q_instance_id": row["public_id"], "source_type": "piece_v2",
            "owner": {"user_id": owner_id, "display_name": (profiles.get(owner_id) or {}).get("display_name")},
            "body": row["body"], "created_at": row["published_at"],
        }
        if "resonances" in row:
            item["metrics"] = {"views": 0, "resonances": row["resonances"]}
            item["viewer_state"] = {
                "is_new": row["public_id"] in unread_ids,
                "is_resonated": row["is_resonated"], "can_resonate": row["can_resonate"],
            }
        if "saved_at" in row:
            item["saved_at"] = row["saved_at"]
        items.append(item)
    return items


async def build_native_resonance_history(*, viewer_user_id: str, order: str, limit: int, offset: int,
                                         retention: dict, status_only: bool = False) -> tuple[list[dict], int, int]:
    async def read_page(size):
        return await fetch_native_resonance_history(viewer_user_id=viewer_user_id,
            order=order, limit=size, offset=offset, retention=retention)

    rows, total = await read_page(limit)
    visible = _disclosable_posts(rows)
    if len(visible) < limit and offset + len(rows) < total:
        # The badge may request just one row. Widen once at the same position;
        # never merge in posts whose permission changed between the two reads.
        rows, total = await read_page(limit + _RESONANCE_REFILL_LIMIT)
        visible = _disclosable_posts(rows)

    # SQL offsets count all authorized records, including older posts that the
    # disclosure check hides. Resume *at* the first unreturned visible record.
    consumed = rows.index(visible[limit]) if len(visible) > limit else len(rows)
    page = visible[:limit]
    if status_only:
        items = [{"q_instance_id": row["public_id"], "saved_at": row["saved_at"]} for row in page]
    else:
        items = await _project_visible_posts(page)
    return items, total, consumed


async def _visible_following_posts(viewer_id: str, *, use_feed_window: bool) -> list[dict]:
    limit = NEXUS_PUBLIC_FEED_DEFAULT_LIMIT
    state = await fetch_native_piece_unread_state(viewer_id, limit=limit + 1)
    if not any(row["owner_user_id"] != viewer_id for row in state["items"]):
        return []
    # The unread RPC has no body. Check the same latest window once, including
    # the viewer's posts, before applying the feed's display limit.
    rows = await fetch_native_public_piece_posts(
        viewer_user_id=viewer_id, target_user_id=None, following_only=False, sort="latest", limit=limit + 1,
    )

    def publication(row):
        return row["public_id"], row["owner_user_id"], row["published_at"]

    states = {publication(row): row["is_new"] for row in state["items"]}
    candidates = _sort_nexus_items([{
        "q_instance_id": row["public_id"], "created_at": row["published_at"],
        "owner_user_id": row["owner_user_id"], "is_new": states.get(publication(row)),
    } for row in _disclosable_posts(rows)], "latest")
    if use_feed_window:
        candidates = candidates[:limit]
    # A new or republished post can take a slot between reads. Don't report
    # its status until both snapshots agree, or pull an older post into its slot.
    return [row for row in candidates if row["owner_user_id"] != viewer_id and row["is_new"] is not None]


async def build_qna_public_unread_status_payload(
    *, viewer_user_id: str, include_piece_v2: bool = False, use_feed_window: bool = False,
) -> Dict[str, Any]:
    viewer_id = str(viewer_user_id or "").strip()
    if not viewer_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    if include_piece_v2:
        followed, following_posts = await asyncio.gather(
            fetch_followed_owner_ids(viewer_user_id=viewer_id, limit=5000, require_available=True),
            _visible_following_posts(viewer_id, use_feed_window=use_feed_window),
        )
        accessible_target_count = 1 + len(followed - {viewer_id})
    else:
        accessible_target_count = 1
        following_posts = []
    following_has_unread = any(row["is_new"] for row in following_posts)
    return {
        "status": "ok",
        "viewer_user_id": viewer_id,
        "scope": "accessible",
        "accessible_target_count": int(accessible_target_count),
        "self_has_unread": False,
        "following_has_unread": bool(following_has_unread),
        "has_unread": bool(following_has_unread),
        "latest_post_id": following_posts[0]["q_instance_id"] if following_posts else None,
    }


async def mark_nexus_piece_read(
    *, viewer_user_id: str, q_instance_id: str, native_enabled: bool,
) -> str:
    iid = str(q_instance_id or "").strip()
    if iid.startswith("piece:"):
        if not native_enabled:
            raise HTTPException(404, "Piece not found")
        await mark_native_piece_read(viewer_user_id, iid)
        return iid
    raise HTTPException(410, "Legacy Piece read markers have been retired")
