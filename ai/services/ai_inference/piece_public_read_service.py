from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import HTTPException

from access_policy.viewer_access_policy import resolve_piece_view_tiers
from astor_account_status_enqueue import enqueue_account_status_refresh
from astor_global_summary_enqueue import enqueue_global_summary_refresh
from astor_ranking_enqueue import enqueue_ranking_board_refresh
from follow_content_visibility import filter_piece_visible_owner_ids, hidden_share_code_owner_ids
from piece_generated_display import get_public_generated_reflection_text
from piece_generated_identity import generated_instance_aliases
from piece_generated_access import (
    EMOTION_GENERATED_SOURCE_TYPE,
    build_generated_q_key,
    fetch_active_emotion_generated_reflections_for_owner,
    fetch_emotion_generated_row_by_instance_id,
    generated_lookup_values,
    generated_public_id,
    generated_row_sort_key,
    is_generated_reflection_instance_id,
    resolve_generated_reflection_access,
)
from piece_public_read_store import (
    delete_generated_piece_row,
    delete_piece_related_state,
    fetch_followed_owner_ids,
    fetch_instance_metrics,
    fetch_native_piece_unread_state,
    fetch_native_public_piece_posts,
    fetch_native_resonance_history,
    fetch_profiles_by_ids,
    fetch_reads,
    fetch_resonated_instances,
    has_myprofile_link,
    inc_metric,
    is_resonated,
    mark_generated_piece_read,
    mark_native_piece_read,
    upsert_read,
)

NEXUS_PUBLIC_FEED_DEFAULT_LIMIT = 20


def _dump_model(model: Any) -> Any:
    if hasattr(model, "model_dump"):
        return model.model_dump()
    if hasattr(model, "dict"):
        return model.dict()
    return model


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


def _generated_created_at(row: Dict[str, Any]) -> Optional[str]:
    return str((row or {}).get("published_at") or (row or {}).get("updated_at") or (row or {}).get("created_at") or "").strip() or None


def _run_in_background(coro: Any) -> None:
    async def _runner() -> None:
        try:
            await coro
        except Exception:
            return

    try:
        asyncio.create_task(_runner())
    except Exception:
        return


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _generated_alias_groups(rows: List[Dict[str, Any]]) -> Dict[str, Set[str]]:
    groups: Dict[str, Set[str]] = {}
    for row in rows:
        canonical = generated_public_id(row)
        if canonical:
            groups.setdefault(canonical, set()).update(generated_instance_aliases(row))
    return groups


async def _fetch_nexus_generated_rows(
    owner_ids: Set[str], *, limit: int, ascending: bool = False,
) -> List[Dict[str, Any]]:
    rows_nested = await asyncio.gather(*[
        fetch_active_emotion_generated_reflections_for_owner(owner_id, limit=limit, ascending=ascending)
        for owner_id in sorted(owner_ids)
    ])
    merged = {}
    for owner_rows in rows_nested:
        for row in owner_rows or []:
            public_id = generated_public_id(row)
            if public_id and str(row.get("question") or "").strip():
                merged[public_id] = row
    return sorted(merged.values(), key=generated_row_sort_key, reverse=not ascending)


async def _build_public_piece_items(
    *, viewer_user_id: str, rows: List[Dict[str, Any]], received_only: bool = False,
) -> List[Dict[str, Any]]:
    if not rows:
        return []
    owner_ids = {
        str((row or {}).get("owner_user_id") or "").strip()
        for row in rows
        if str((row or {}).get("owner_user_id") or "").strip()
    }
    alias_groups = _generated_alias_groups(rows)
    q_instance_ids = set(alias_groups)
    profiles_map, metrics, read_set, resonated_set = await asyncio.gather(
        fetch_profiles_by_ids(list(owner_ids)),
        fetch_instance_metrics(q_instance_ids, alias_groups=alias_groups),
        fetch_reads(viewer_user_id, q_instance_ids, alias_groups=alias_groups),
        fetch_resonated_instances(viewer_user_id, q_instance_ids, alias_groups=alias_groups),
    )
    hidden_codes = await hidden_share_code_owner_ids(owner_ids - {viewer_user_id})
    # An author can withdraw access while the feed is loading. Check the actual
    # authors again before projecting either the post or its owner information.
    visible_owner_ids = await filter_piece_visible_owner_ids(
        viewer_user_id, owner_ids, received_only=received_only,
    )
    items: List[Dict[str, Any]] = []
    for row in rows:
        iid = generated_public_id(row)
        if not iid:
            continue
        owner_user_id = str((row or {}).get("owner_user_id") or "").strip()
        if owner_user_id not in visible_owner_ids:
            continue
        owner_profile = profiles_map.get(owner_user_id) or {}
        question_text = str((row or {}).get("question") or "").strip()
        body = get_public_generated_reflection_text(row)
        if not question_text or not body:
            continue
        q_key = build_generated_q_key(row)
        metric_row = metrics.get(iid) or {}
        views = int(metric_row.get("views") or 0)
        resonances = int(metric_row.get("resonances") or 0)
        items.append(
            {
                "q_instance_id": iid,
                "source_type": EMOTION_GENERATED_SOURCE_TYPE,
                "owner": {
                    "user_id": owner_user_id,
                    "display_name": str(owner_profile.get("display_name") or "").strip() or None,
                    "friend_code": None if owner_user_id in hidden_codes else
                        str(owner_profile.get("friend_code") or "").strip() or None,
                },
                "question": {"q_key": q_key, "title": question_text},
                "body": body,
                "created_at": _generated_created_at(row),
                "metrics": {
                    "views": views,
                    "resonances": resonances,
                },
                "viewer_state": {
                    "is_new": owner_user_id != viewer_user_id and iid not in read_set,
                    "is_resonated": iid in resonated_set,
                    "can_resonate": owner_user_id != viewer_user_id,
                },
            }
        )
    return items


async def _fetch_generated_list_items_public(*, viewer_user_id: str, target_user_id: str) -> List[Dict[str, Any]]:
    rows = await fetch_active_emotion_generated_reflections_for_owner(target_user_id, limit=200)
    items = await _build_public_piece_items(viewer_user_id=viewer_user_id, rows=rows)
    out: List[Dict[str, Any]] = []
    for item in items:
        out.append(
            {
                "title": str(((item.get("question") or {}).get("title") or "")).strip(),
                "q_key": str(((item.get("question") or {}).get("q_key") or "")).strip(),
                "q_instance_id": str(item.get("q_instance_id") or "").strip(),
                "generated_at": item.get("created_at"),
                "views": int(((item.get("metrics") or {}).get("views") or 0)),
                "resonances": int(((item.get("metrics") or {}).get("resonances") or 0)),
                "is_new": bool(((item.get("viewer_state") or {}).get("is_new") or False)),
            }
        )
    return out


async def _compute_public_unread_for_target(*, viewer_user_id: str, target_user_id: str) -> Dict[str, Any]:
    if str(viewer_user_id or "").strip() == str(target_user_id or "").strip():
        return {
            "status": "ok",
            "viewer_user_id": str(viewer_user_id),
            "target_user_id": str(target_user_id),
            "total_items": 0,
            "unread_count": 0,
            "has_unread": False,
        }
    rows = await fetch_active_emotion_generated_reflections_for_owner(target_user_id, limit=500)
    alias_groups = _generated_alias_groups(rows)
    q_instance_ids = set(alias_groups)
    read_set = await fetch_reads(viewer_user_id, q_instance_ids, alias_groups=alias_groups)
    total_items = len(q_instance_ids)
    unread_count = sum(1 for iid in q_instance_ids if iid not in read_set)
    return {
        "status": "ok",
        "viewer_user_id": str(viewer_user_id),
        "target_user_id": str(target_user_id),
        "total_items": int(total_items),
        "unread_count": int(unread_count),
        "has_unread": bool(unread_count > 0),
    }


async def _build_public_piece_detail_response(
    *,
    viewer_user_id: str,
    q_instance_id: str,
    mark_viewed: bool,
) -> Dict[str, Any]:
    iid = str(q_instance_id or "").strip()
    row = await resolve_generated_reflection_access(viewer_user_id=viewer_user_id, q_instance_id=iid)
    target_user_id = str((row or {}).get("owner_user_id") or "").strip()
    is_self = target_user_id == viewer_user_id
    if not is_self and not await has_myprofile_link(
        viewer_user_id=viewer_user_id, owner_user_id=target_user_id,
    ):
        raise HTTPException(status_code=404, detail="Reflection not found")
    body = get_public_generated_reflection_text(row)
    if not body:
        raise HTTPException(status_code=404, detail="Reflection not found")
    q_key = build_generated_q_key(row)
    title = str((row or {}).get("question") or "").strip()
    if not title:
        raise HTTPException(status_code=404, detail="Reflection not found")
    iid = generated_public_id(row)
    if not iid:
        raise HTTPException(status_code=404, detail="Reflection not found")
    alias_groups = _generated_alias_groups([row])
    resonated_task = asyncio.create_task(is_resonated(viewer_user_id, iid, alias_groups=alias_groups))

    views = 0
    resonances = 0
    is_new = False
    if mark_viewed:
        await upsert_read(viewer_user_id, iid)
        if is_self:
            metrics = await fetch_instance_metrics({iid}, alias_groups=alias_groups)
            metric_row = metrics.get(iid) or {}
            views = int(metric_row.get("views") or 0)
            resonances = int(metric_row.get("resonances") or 0)
        else:
            counts = await inc_metric(q_key=q_key, q_instance_id=iid, field="views", delta=1)
            metrics = await fetch_instance_metrics({iid}, alias_groups=alias_groups)
            aggregate = metrics.get(iid) or counts
            views = int(aggregate.get("views") or 0)
            resonances = int(aggregate.get("resonances") or 0)
            requested_at = _now_iso()
            _run_in_background(
                enqueue_ranking_board_refresh(
                    metric_key="mymodel_views",
                    user_id=viewer_user_id,
                    trigger="piece_public_detail_mark_viewed",
                    requested_at=requested_at,
                    debounce=True,
                )
            )
            _run_in_background(
                enqueue_account_status_refresh(
                    target_user_id=target_user_id,
                    actor_user_id=viewer_user_id,
                    trigger="piece_public_detail_mark_viewed",
                    requested_at=requested_at,
                    debounce=True,
                )
            )
            _run_in_background(
                enqueue_global_summary_refresh(
                    trigger="piece_public_detail_mark_viewed",
                    requested_at=requested_at,
                    actor_user_id=viewer_user_id,
                    debounce=True,
                )
            )
    else:
        metrics_task = asyncio.create_task(fetch_instance_metrics({iid}, alias_groups=alias_groups))
        reads_task = asyncio.create_task(fetch_reads(viewer_user_id, {iid}, alias_groups=alias_groups))
        metrics, read_set = await asyncio.gather(metrics_task, reads_task)
        metric_row = metrics.get(iid) or {}
        views = int(metric_row.get("views") or 0)
        resonances = int(metric_row.get("resonances") or 0)
        is_new = iid not in read_set

    is_resonated_now = await resonated_task
    return {
        "title": title,
        "body": body,
        "q_key": q_key,
        "q_instance_id": iid,
        "owner_user_id": target_user_id or None,
        "views": int(views or 0),
        "resonances": int(resonances or 0),
        "is_new": bool(is_new),
        "is_resonated": bool(is_resonated_now),
        "can_resonate": not is_self,
    }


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
    followed_owner_ids = await fetch_followed_owner_ids(
        viewer_user_id=viewer_id, limit=5000, received_only=not owner_filter,
    )
    if owner_filter:
        if owner_filter != viewer_id and owner_filter not in followed_owner_ids:
            allowed = await has_myprofile_link(viewer_user_id=viewer_id, owner_user_id=owner_filter)
            if not allowed:
                raise HTTPException(status_code=403, detail="You are not allowed to query this MyProfile")
        target_owner_ids = {owner_filter}
    elif following_only:
        target_owner_ids = set(followed_owner_ids)
    else:
        target_owner_ids = set(followed_owner_ids)
        target_owner_ids.add(viewer_id)
    if not target_owner_ids and not include_piece_v2:
        return {"status": "ok", "sort": _normalize_public_sort(sort), "total_items": 0, "has_more": False, "items": []}
    fetch_oldest_first = _normalize_public_sort(sort) == "oldest"
    legacy_read = _fetch_nexus_generated_rows(target_owner_ids, limit=max(limit * 3, 50),
                                             ascending=fetch_oldest_first)
    native_query = {
        "viewer_user_id": viewer_id,
        "target_user_id": owner_filter or None,
        "following_only": following_only,
        "sort": "oldest" if fetch_oldest_first else "latest",
        "limit": int(limit) + 1,
        "include_resonance": include_piece_v2_resonance,
    }
    native_rows = None
    if include_piece_v2 and include_piece_read_state:
        # The unread-state lookup below rechecks visibility for the native IDs.
        rows, native_rows = await asyncio.gather(legacy_read, fetch_native_public_piece_posts(**native_query))
    else:
        rows = await legacy_read
    items = await _build_public_piece_items(
        viewer_user_id=viewer_id, rows=rows, received_only=not owner_filter,
    )
    if include_piece_v2:
        if native_rows is None:
            native_rows = await fetch_native_public_piece_posts(**native_query)
        if include_piece_read_state:
            other_ids = {row["public_id"] for row in native_rows if row["owner_user_id"] != viewer_id}
            state = await fetch_native_piece_unread_state(viewer_id, other_ids) if other_ids else {
                "eligible_ids": [], "unread_ids": [],
            }
            eligible_ids = set(state["eligible_ids"])
            native_rows = [
                row for row in native_rows if row["owner_user_id"] == viewer_id or row["public_id"] in eligible_ids
            ]
            items.extend(await _project_native_posts(native_rows, unread_ids=set(state["unread_ids"])))
        else:
            items.extend(await _project_native_posts(native_rows))
    sorted_items = _sort_nexus_items(items, sort)
    total_items = len(sorted_items)
    return {
        "status": "ok",
        "sort": _normalize_public_sort(sort),
        "total_items": total_items,
        "has_more": total_items > int(limit),
        "items": sorted_items[: int(limit)],
    }


async def _project_native_posts(rows: list[dict], *, unread_ids: Optional[Set[str]] = None) -> list[dict]:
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
                                         retention: dict, status_only: bool = False) -> tuple[list[dict], int]:
    rows, total = await fetch_native_resonance_history(viewer_user_id=viewer_user_id,
        order=order, limit=limit, offset=offset, retention=retention)
    if status_only:
        return [{"q_instance_id": row["public_id"], "saved_at": row["saved_at"]} for row in rows], total
    return await _project_native_posts(rows), total


async def build_qna_public_list_payload(
    *,
    viewer_user_id: str,
    target_user_id: Optional[str],
    sort: str,
    metric: str,
) -> Dict[str, Any]:
    viewer_id = str(viewer_user_id or "").strip()
    tgt = str(target_user_id or viewer_id).strip()
    if not tgt:
        raise HTTPException(status_code=400, detail="target_user_id is required")
    if tgt != viewer_id:
        allowed = await has_myprofile_link(viewer_user_id=viewer_id, owner_user_id=tgt)
        if not allowed:
            raise HTTPException(status_code=403, detail="You are not allowed to query this MyProfile")
    tiers = await resolve_piece_view_tiers(viewer_user_id=viewer_id, target_user_id=tgt)
    items = await _fetch_generated_list_items_public(viewer_user_id=viewer_id, target_user_id=tgt)
    sort_key = str(sort or "newest").strip().lower()
    metric_key = str(metric or "views").strip().lower()
    if sort_key == "popular":
        if metric_key not in ("views", "resonances"):
            metric_key = "views"
        if metric_key == "resonances":
            items.sort(key=lambda x: (int(x.get("resonances") or 0), int(x.get("views") or 0), x.get("generated_at") or ""), reverse=True)
        else:
            items.sort(key=lambda x: (int(x.get("views") or 0), int(x.get("resonances") or 0), x.get("generated_at") or ""), reverse=True)
    else:
        items.sort(key=lambda x: (x.get("generated_at") or "", x.get("q_instance_id") or ""), reverse=True)
    return {
        "items": items,
        "meta": {
            "viewer_user_id": viewer_id,
            "target_user_id": tgt,
            "subscription_tier": str(tiers.subscription_tier),
            "view_tier": str(tiers.view_tier),
            "build_tier": str(tiers.build_tier),
            "effective_tier": str(tiers.effective_tier),
            "total_items": len(items),
        },
    }


async def delete_nexus_piece_payload(
    *,
    viewer_user_id: str,
    q_instance_id: str,
) -> Dict[str, Any]:
    viewer_id = str(viewer_user_id or "").strip()
    iid = str(q_instance_id or "").strip()
    if not viewer_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    if not iid:
        raise HTTPException(status_code=400, detail="q_instance_id is required")
    if not is_generated_reflection_instance_id(iid):
        raise HTTPException(status_code=404, detail="ピースが見つかりません")

    row = await fetch_emotion_generated_row_by_instance_id(iid)
    if not row:
        raise HTTPException(status_code=404, detail="ピースが見つかりません")
    owner_user_id = str((row or {}).get("owner_user_id") or "").strip()
    if not owner_user_id:
        raise HTTPException(status_code=404, detail="ピースが見つかりません")
    if owner_user_id != viewer_id:
        raise HTTPException(status_code=403, detail="自分のピースだけ削除できます")

    row_id = str((row or {}).get("id") or "").strip()
    if not row_id:
        raise HTTPException(status_code=404, detail="ピースが見つかりません")

    canonical_iid = generated_public_id(row) or iid
    deleted = await delete_generated_piece_row(
        row_id=row_id,
        owner_user_id=viewer_id,
        source_type=EMOTION_GENERATED_SOURCE_TYPE,
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="ピースが見つかりません")

    cleanup_ids: Set[str] = set(generated_lookup_values(iid))
    cleanup_ids.update(generated_lookup_values(canonical_iid))
    public_id = str((row or {}).get("public_id") or "").strip()
    cleanup_ids.update(generated_lookup_values(public_id))
    cleanup_ids.update(generated_lookup_values(row_id))
    cleanup_ids = {value for value in cleanup_ids if str(value or "").strip()}
    cleanup = await delete_piece_related_state(cleanup_ids)

    requested_at = _now_iso()
    for metric_key in ("mymodel_views", "mymodel_resonances"):
        _run_in_background(
            enqueue_ranking_board_refresh(
                metric_key=metric_key,
                user_id=viewer_id,
                trigger="piece_delete",
                requested_at=requested_at,
                debounce=True,
            )
        )
    _run_in_background(
        enqueue_account_status_refresh(
            target_user_id=viewer_id,
            actor_user_id=viewer_id,
            trigger="piece_delete",
            requested_at=requested_at,
            debounce=True,
        )
    )
    _run_in_background(
        enqueue_global_summary_refresh(
            trigger="piece_delete",
            requested_at=requested_at,
            actor_user_id=viewer_id,
            debounce=True,
        )
    )

    return {
        "status": "ok",
        "q_instance_id": canonical_iid,
        "deleted": True,
        "cleanup": cleanup,
    }


async def build_qna_public_unread_payload(*, viewer_user_id: str, target_user_id: Optional[str]) -> Dict[str, Any]:
    viewer_id = str(viewer_user_id or "").strip()
    tgt = str(target_user_id or viewer_id).strip()
    if not tgt:
        raise HTTPException(status_code=400, detail="target_user_id is required")
    if tgt != viewer_id:
        allowed = await has_myprofile_link(viewer_user_id=viewer_id, owner_user_id=tgt)
        if not allowed:
            raise HTTPException(status_code=403, detail="You are not allowed to query this MyProfile")
    return await _compute_public_unread_for_target(viewer_user_id=viewer_id, target_user_id=tgt)


async def build_qna_public_unread_status_payload(
    *, viewer_user_id: str, include_piece_v2: bool = False, use_feed_window: bool = False,
) -> Dict[str, Any]:
    viewer_id = str(viewer_user_id or "").strip()
    if not viewer_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    followed_owner_ids = await fetch_followed_owner_ids(
        viewer_user_id=viewer_id, limit=5000, **({"require_available": True} if use_feed_window else {}),
    )
    followed_owner_ids.discard(viewer_id)
    accessible_target_count = 1 + len(followed_owner_ids)
    limit = NEXUS_PUBLIC_FEED_DEFAULT_LIMIT
    received_owner_ids = await filter_piece_visible_owner_ids(viewer_id, followed_owner_ids, received_only=True)
    owners = received_owner_ids | {viewer_id} if use_feed_window else received_owner_ids
    generated = _fetch_nexus_generated_rows(owners, limit=max(limit * 3, 50) if use_feed_window else 500)
    if include_piece_v2:
        rows, native = await asyncio.gather(generated, fetch_native_piece_unread_state(viewer_id, limit=limit + 1))
    else:
        rows, native = await generated, {"items": []}
    candidates = [{
        "q_instance_id": generated_public_id(row), "created_at": _generated_created_at(row),
        "owner_user_id": row["owner_user_id"], "generated_row": row,
    } for row in rows]
    candidates.extend({
        "q_instance_id": row["public_id"], "created_at": row["published_at"],
        "owner_user_id": row["owner_user_id"], "is_new": row["is_new"],
    } for row in native["items"])
    candidates = _sort_nexus_items(candidates, "latest")
    if use_feed_window:
        candidates = candidates[:limit]
    following_posts = [row for row in candidates if row["owner_user_id"] != viewer_id]
    alias_groups = _generated_alias_groups([row["generated_row"] for row in following_posts if "generated_row" in row])
    read_set = await fetch_reads(viewer_id, set(alias_groups), alias_groups=alias_groups)
    following_has_unread = bool(set(alias_groups) - read_set) or any(row.get("is_new") for row in following_posts)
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
    if not is_generated_reflection_instance_id(iid):
        raise HTTPException(404, "Piece not found")
    row = await resolve_generated_reflection_access(viewer_user_id=viewer_user_id, q_instance_id=iid)
    canonical_id = generated_public_id(row)
    if not canonical_id or not str(row.get("question") or "").strip():
        raise HTTPException(404, "Piece not found")
    if row["owner_user_id"] != viewer_user_id:
        await mark_generated_piece_read(viewer_user_id, canonical_id)
    return canonical_id


async def build_qna_public_detail_payload(
    *,
    viewer_user_id: str,
    q_instance_id: str,
    mark_viewed: bool,
) -> Dict[str, Any]:
    iid = str(q_instance_id or "").strip()
    if not is_generated_reflection_instance_id(iid):
        raise HTTPException(status_code=404, detail="Reflection not found")
    return await _build_public_piece_detail_response(
        viewer_user_id=str(viewer_user_id),
        q_instance_id=iid,
        mark_viewed=bool(mark_viewed),
    )
