from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set
from uuid import UUID

from fastapi import HTTPException

from follow_content_visibility import filter_piece_visible_owner_ids

from supabase_client import (
    sb_delete as _sb_delete_shared,
    sb_get as _sb_get_shared,
    sb_patch as _sb_patch_shared,
    sb_post_rpc as _sb_post_rpc_shared,
    sb_post as _sb_post_shared,
)

logger = logging.getLogger("piece.public_read.store")

# Current bridge views are backend read-only. Read helpers use dedicated current-name
# view constants; write/upsert/log paths keep the legacy physical table constants.
METRICS_TABLE = os.getenv("COCOLON_MYMODEL_QNA_METRICS_TABLE", "mymodel_qna_metrics")
METRICS_READ_TABLE = (
    os.getenv("COCOLON_PIECE_METRICS_READ_TABLE")
    or os.getenv("COCOLON_MYMODEL_QNA_METRICS_READ_TABLE")
    or "piece_metrics"
).strip() or "piece_metrics"
READS_TABLE = os.getenv("COCOLON_MYMODEL_QNA_READS_TABLE", "mymodel_qna_reads")
READS_READ_TABLE = (
    os.getenv("COCOLON_PIECE_READS_READ_TABLE")
    or os.getenv("COCOLON_MYMODEL_QNA_READS_READ_TABLE")
    or "piece_reads"
).strip() or "piece_reads"
RESONANCES_TABLE = os.getenv("COCOLON_MYMODEL_QNA_RESONANCES_TABLE", "mymodel_qna_resonances")
ECHOES_TABLE = os.getenv("COCOLON_MYMODEL_QNA_ECHOES_TABLE", "mymodel_qna_echoes")
DISCOVERY_LOGS_TABLE = os.getenv(
    "COCOLON_MYMODEL_QNA_DISCOVERY_LOGS_TABLE", "mymodel_qna_discovery_logs"
)
VIEW_LOGS_TABLE = os.getenv("COCOLON_MYMODEL_QNA_VIEW_LOGS_TABLE", "mymodel_qna_view_logs")
RESONANCE_LOGS_TABLE = os.getenv(
    "COCOLON_MYMODEL_QNA_RESONANCE_LOGS_TABLE", "mymodel_qna_resonance_logs"
)
MYMODEL_REFLECTIONS_TABLE = (
    os.getenv("MYMODEL_REFLECTIONS_TABLE", "mymodel_reflections") or "mymodel_reflections"
).strip() or "mymodel_reflections"
MYMODEL_REFLECTIONS_READ_TABLE = (
    os.getenv("COCOLON_MYMODEL_REFLECTIONS_READ_TABLE")
    or os.getenv("MYMODEL_REFLECTIONS_READ_TABLE")
    or "mymodel_reflections_read"
).strip() or "mymodel_reflections_read"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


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


def _instance_alias_owners(
    q_instance_ids: Set[str], alias_groups: Optional[Dict[str, Set[str]]],
) -> Dict[str, str]:
    owners: Dict[str, str] = {}
    for canonical in q_instance_ids:
        aliases = {canonical} | set((alias_groups or {}).get(canonical) or ())
        for alias in aliases:
            if not isinstance(alias, str) or not alias:
                raise HTTPException(status_code=502, detail="Invalid Piece state identity")
            if alias in owners and owners[alias] != canonical:
                raise HTTPException(status_code=502, detail="Conflicting Piece state identities")
            owners[alias] = canonical
    return owners


async def _read_alias_rows(
    path: str, *, params: Dict[str, str], instance_ids: Set[str],
) -> List[Dict[str, Any]]:
    """An alias aggregate cannot treat an unavailable partition as zero."""
    try:
        result: List[Dict[str, Any]] = []
        ordered = sorted(instance_ids)
        for offset in range(0, len(ordered), 200):
            chunk = set(ordered[offset:offset + 200])
            query = dict(params, q_instance_id=quoted_in(chunk), limit=str(len(chunk)))
            response = await sb_get(path, params=query)
            if response.status_code >= 300:
                raise ValueError("alias state read failed")
            rows = response.json()
            if (not isinstance(rows, list)
                    or any(not isinstance(row, dict) or row.get("q_instance_id") not in chunk for row in rows)
                    or len({row['q_instance_id'] for row in rows}) != len(rows)):
                raise ValueError("invalid alias state rows")
            result.extend(rows)
        return result
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Failed to load Piece state") from exc


async def fetch_instance_metrics(
    q_instance_ids: Set[str], *, alias_groups: Optional[Dict[str, Set[str]]] = None,
) -> Dict[str, Dict[str, Any]]:
    if not q_instance_ids:
        return {}
    alias_owners = _instance_alias_owners(q_instance_ids, alias_groups)
    try:
        read = _read_alias_rows if alias_groups is not None else sb_get_json
        rows = await read(
            f"/rest/v1/{METRICS_READ_TABLE}",
            params={
                "select": "q_instance_id,q_key,views,resonances",
                "q_instance_id": quoted_in(set(alias_owners)),
                "limit": str(max(1, len(alias_owners))),
            },
            **({"instance_ids": set(alias_owners)} if alias_groups is not None else {}),
        )
    except Exception:
        if alias_groups is not None:
            raise
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        iid = str(r.get("q_instance_id") or "").strip()
        canonical = alias_owners.get(iid)
        if canonical:
            if alias_groups is None:
                out[canonical] = r
            else:
                aggregate = out.setdefault(canonical, {
                    "q_instance_id": canonical, "views": 0, "resonances": 0})
                aggregate["views"] += int(r.get("views") or 0)
                aggregate["resonances"] += int(r.get("resonances") or 0)
    return out


async def fetch_reads(
    viewer_user_id: str, q_instance_ids: Set[str], *,
    alias_groups: Optional[Dict[str, Set[str]]] = None,
) -> Set[str]:
    if not viewer_user_id or not q_instance_ids:
        return set()
    alias_owners = _instance_alias_owners(q_instance_ids, alias_groups)
    try:
        read = _read_alias_rows if alias_groups is not None else sb_get_json
        rows = await read(
            f"/rest/v1/{READS_READ_TABLE}",
            params={
                "select": "q_instance_id",
                "viewer_user_id": f"eq.{viewer_user_id}",
                "q_instance_id": quoted_in(set(alias_owners)),
                "limit": str(max(1, len(alias_owners))),
            },
            **({"instance_ids": set(alias_owners)} if alias_groups is not None else {}),
        )
    except Exception:
        if alias_groups is not None:
            raise
        return set()
    out: Set[str] = set()
    for r in rows:
        qid = str(r.get("q_instance_id") or "").strip()
        if qid in alias_owners:
            out.add(alias_owners[qid])
    return out


async def is_resonated(
    viewer_user_id: str, q_instance_id: str, *,
    alias_groups: Optional[Dict[str, Set[str]]] = None,
) -> bool:
    if not viewer_user_id or not q_instance_id:
        return False
    aliases = set(_instance_alias_owners({q_instance_id}, alias_groups))
    try:
        resp = await sb_get(
            f"/rest/v1/{RESONANCES_TABLE}",
            params={
                "select": "viewer_user_id",
                "viewer_user_id": f"eq.{viewer_user_id}",
                "q_instance_id": quoted_in(aliases) if alias_groups is not None else f"eq.{q_instance_id}",
                "limit": "1",
            },
        )
    except Exception as exc:
        if alias_groups is not None:
            raise HTTPException(status_code=502, detail="Failed to load Piece state") from exc
        raise
    if resp.status_code >= 300:
        if alias_groups is not None:
            raise HTTPException(status_code=502, detail="Failed to load Piece state")
        logger.error("Supabase %s select failed: %s %s", RESONANCES_TABLE, resp.status_code, (resp.text or "")[:800])
        return False
    try:
        rows = resp.json()
        if alias_groups is not None and (not isinstance(rows, list)
                or any(not isinstance(row, dict) or row.get("viewer_user_id") != viewer_user_id for row in rows)):
            raise ValueError("invalid alias resonance state")
    except Exception as exc:
        if alias_groups is not None:
            raise HTTPException(status_code=502, detail="Failed to load Piece state") from exc
        raise
    return bool(isinstance(rows, list) and rows)


async def fetch_resonated_instances(
    viewer_user_id: str, q_instance_ids: Set[str], *,
    alias_groups: Optional[Dict[str, Set[str]]] = None,
) -> Set[str]:
    if not viewer_user_id or not q_instance_ids:
        return set()
    alias_owners = _instance_alias_owners(q_instance_ids, alias_groups)
    try:
        read = _read_alias_rows if alias_groups is not None else sb_get_json
        rows = await read(
            f"/rest/v1/{RESONANCES_TABLE}",
            params={
                "select": "q_instance_id",
                "viewer_user_id": f"eq.{viewer_user_id}",
                "q_instance_id": quoted_in(set(alias_owners)),
                "limit": str(max(1, len(alias_owners))),
            },
            **({"instance_ids": set(alias_owners)} if alias_groups is not None else {}),
        )
    except Exception:
        if alias_groups is not None:
            raise
        return set()
    out: Set[str] = set()
    for r in rows:
        qid = str((r or {}).get("q_instance_id") or "").strip()
        if qid in alias_owners:
            out.add(alias_owners[qid])
    return out


async def upsert_read(viewer_user_id: str, q_instance_id: str) -> None:
    if not viewer_user_id or not q_instance_id:
        return
    payload = {
        "viewer_user_id": str(viewer_user_id),
        "q_instance_id": str(q_instance_id),
        "viewed_at": _now_iso(),
    }
    resp = await _sb_post_shared(
        f"/rest/v1/{READS_TABLE}",
        json=payload,
        prefer="resolution=merge-duplicates,return=minimal",
    )
    if resp.status_code >= 300:
        logger.warning("Supabase %s upsert failed: %s %s", READS_TABLE, resp.status_code, (resp.text or "")[:800])


async def mark_generated_piece_read(viewer_user_id: str, q_instance_id: str) -> None:
    try:
        response = await _sb_post_shared(
            f"/rest/v1/{READS_TABLE}",
            json={"viewer_user_id": viewer_user_id, "q_instance_id": q_instance_id, "viewed_at": _now_iso()},
            prefer="resolution=ignore-duplicates,return=minimal",
        )
        if response.status_code >= 300:
            raise ValueError
    except Exception:
        raise HTTPException(503, "Piece read marker unavailable",
                            headers={"Cache-Control": "private, no-store"}) from None


async def insert_view_log(*, target_user_id: str, viewer_user_id: str, question_id: int, q_key: str, q_instance_id: str) -> None:
    if not target_user_id or not viewer_user_id or not q_instance_id:
        return
    if str(target_user_id) == str(viewer_user_id):
        return
    payload = {
        "target_user_id": str(target_user_id),
        "viewer_user_id": str(viewer_user_id),
        "question_id": int(question_id),
        "q_key": str(q_key or "").strip(),
        "q_instance_id": str(q_instance_id),
        "created_at": _now_iso(),
    }
    try:
        resp = await _sb_post_shared(
            f"/rest/v1/{VIEW_LOGS_TABLE}",
            json=payload,
            prefer="return=minimal",
        )
        if resp.status_code >= 300:
            logger.warning("Supabase %s insert failed: %s %s", VIEW_LOGS_TABLE, resp.status_code, (resp.text or "")[:800])
    except Exception as exc:
        logger.warning("Supabase %s insert failed: %s", VIEW_LOGS_TABLE, exc)


async def inc_metric(
    *, q_key: str, q_instance_id: Optional[str] = None, field: str, delta: int = 1
) -> Dict[str, int]:
    """Atomically update the existing instance/global public counters.

    Authentication and current public-row access remain the caller's job. One
    service-role RPC owns both counters; no stale read/absolute PATCH is used.
    """
    kk = str(q_key or "").strip()
    iid = str(q_instance_id or "").strip() or None
    if not kk:
        return {"views": 0, "resonances": 0}
    if field not in ("views", "resonances") or type(delta) is not int or delta not in (-1, 1):
        raise ValueError("invalid metric increment")
    # The RPC is intentionally bound to the existing physical table. An old
    # deployment override must be reconciled before enabling this implementation.
    if METRICS_TABLE != "mymodel_qna_metrics":
        raise HTTPException(status_code=502, detail="Piece metrics table is not supported")
    try:
        response = await _sb_post_rpc_shared("piece_increment_legacy_metric", {
            "p_q_key": kk, "p_q_instance_id": iid,
            "p_field": field, "p_delta": delta,
        }, timeout=8.0)
        if response.status_code >= 300:
            raise ValueError("metric RPC failed")
        result = response.json()
        required = {"views", "resonances"}
        if iid is not None:
            required.update({"global_views", "global_resonances"})
        if (not isinstance(result, dict) or set(result) != required
                or any(type(result[key]) is not int or result[key] < 0 for key in required)):
            raise ValueError("invalid metric RPC response")
        return {key: result[key] for key in required}
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("atomic Piece metric update failed")
        raise HTTPException(status_code=502, detail="Failed to update Piece metrics") from exc


async def _delete_by_q_instance_ids(table: str, q_instance_ids: Set[str]) -> bool:
    table_name = str(table or "").strip()
    ids = {str(value or "").strip() for value in (q_instance_ids or set()) if str(value or "").strip()}
    if not table_name or not ids:
        return True

    params = {
        "q_instance_id": (
            f"eq.{next(iter(ids))}" if len(ids) == 1 else quoted_in(ids)
        )
    }
    try:
        resp = await _sb_delete_shared(
            f"/rest/v1/{table_name}",
            params=params,
            prefer="return=minimal",
            timeout=8.0,
        )
    except Exception as exc:
        logger.warning("Supabase %s delete failed: %s", table_name, exc)
        return False
    if resp.status_code >= 300:
        logger.warning(
            "Supabase %s delete failed: %s %s",
            table_name,
            resp.status_code,
            (resp.text or "")[:800],
        )
        return False
    return True


async def delete_piece_related_state(q_instance_ids: Set[str]) -> Dict[str, List[str]]:
    ids = {str(value or "").strip() for value in (q_instance_ids or set()) if str(value or "").strip()}
    result: Dict[str, List[str]] = {"deleted": [], "failed": []}
    if not ids:
        return result

    for table_name in [
        READS_TABLE,
        RESONANCES_TABLE,
        ECHOES_TABLE,
        DISCOVERY_LOGS_TABLE,
        VIEW_LOGS_TABLE,
        RESONANCE_LOGS_TABLE,
        METRICS_TABLE,
    ]:
        ok = await _delete_by_q_instance_ids(table_name, ids)
        result["deleted" if ok else "failed"].append(str(table_name))
    return result


async def delete_generated_piece_row(
    *,
    row_id: str,
    owner_user_id: str,
    source_type: str = "emotion_generated",
) -> bool:
    rid = str(row_id or "").strip()
    owner_id = str(owner_user_id or "").strip()
    source = str(source_type or "emotion_generated").strip() or "emotion_generated"
    if not rid or not owner_id:
        return False

    resp = await _sb_delete_shared(
        f"/rest/v1/{MYMODEL_REFLECTIONS_TABLE}",
        params={
            "id": f"eq.{rid}",
            "owner_user_id": f"eq.{owner_id}",
            "source_type": f"eq.{source}",
        },
        prefer="return=representation",
        timeout=8.0,
    )
    if resp.status_code >= 300:
        logger.error(
            "Supabase %s delete failed: %s %s",
            MYMODEL_REFLECTIONS_TABLE,
            resp.status_code,
            (resp.text or "")[:1200],
        )
        raise HTTPException(status_code=502, detail="ピースを削除できませんでした")
    try:
        rows = resp.json()
    except Exception:
        rows = []
    return bool(isinstance(rows, list) and rows)


__all__ = [
    "METRICS_TABLE",
    "METRICS_READ_TABLE",
    "READS_TABLE",
    "READS_READ_TABLE",
    "RESONANCES_TABLE",
    "ECHOES_TABLE",
    "DISCOVERY_LOGS_TABLE",
    "VIEW_LOGS_TABLE",
    "RESONANCE_LOGS_TABLE",
    "MYMODEL_REFLECTIONS_TABLE",
    "MYMODEL_REFLECTIONS_READ_TABLE",
    "quoted_in",
    "sb_get",
    "sb_get_json",
    "has_myprofile_link",
    "fetch_profiles_by_ids",
    "fetch_followed_owner_ids",
    "fetch_instance_metrics",
    "fetch_reads",
    "fetch_resonated_instances",
    "is_resonated",
    "upsert_read",
    "insert_view_log",
    "inc_metric",
    "delete_generated_piece_row",
    "delete_piece_related_state",
]
