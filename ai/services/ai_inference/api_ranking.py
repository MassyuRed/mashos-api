# -*- coding: utf-8 -*-
"""Authenticated emotion counts for Nexus and the signed-in user.

Both RPCs use JST date boundaries. Only the global response uses a shared
board. Per-user responses always use a cache key scoped to the caller.
"""

from __future__ import annotations

import logging
import os
import time
from collections import OrderedDict
from threading import Lock
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Header, HTTPException, Query

from api_emotion_submit import (
    _extract_bearer_token,
    _resolve_user_id_from_token,
)
from astor_ranking_boards import fetch_latest_ready_ranking_board, select_board_rows
from supabase_client import sb_post_rpc


logger = logging.getLogger("ranking_api")


def _env_int(name: str, default: int) -> int:
    try:
        v = os.getenv(name, str(default))
        return int(v) if v is not None and str(v).strip() != "" else int(default)
    except Exception:
        return int(default)


_RANKING_CACHE_TTL_SECONDS = _env_int("COCOLON_RANKING_CACHE_TTL_SECONDS", 30)
_RANKING_CACHE_MAX_ITEMS = _env_int("COCOLON_RANKING_CACHE_MAX_ITEMS", 256)

# key -> (expires_at_monotonic, response_dict)
_ranking_cache: "OrderedDict[str, tuple[float, Dict[str, Any]]]" = OrderedDict()
_ranking_cache_lock = Lock()


def _ranking_cache_get(key: str) -> Optional[Dict[str, Any]]:
    if _RANKING_CACHE_TTL_SECONDS <= 0:
        return None
    now = time.monotonic()
    with _ranking_cache_lock:
        ent = _ranking_cache.get(key)
        if not ent:
            return None
        exp, val = ent
        if exp <= now:
            _ranking_cache.pop(key, None)
            return None
        # LRU refresh
        try:
            _ranking_cache.move_to_end(key)
        except Exception:
            pass
        return val


def _ranking_cache_set(key: str, value: Dict[str, Any]) -> None:
    if _RANKING_CACHE_TTL_SECONDS <= 0:
        return
    now = time.monotonic()
    exp = now + float(_RANKING_CACHE_TTL_SECONDS)
    with _ranking_cache_lock:
        _ranking_cache[key] = (exp, value)
        try:
            _ranking_cache.move_to_end(key)
        except Exception:
            pass
        # prune (LRU)
        if _RANKING_CACHE_MAX_ITEMS > 0:
            while len(_ranking_cache) > _RANKING_CACHE_MAX_ITEMS:
                try:
                    _ranking_cache.popitem(last=False)
                except Exception:
                    break


async def _require_user_id(authorization: Optional[str]) -> str:
    token = _extract_bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Missing bearer token")
    return await _resolve_user_id_from_token(token)


def _normalize_range(v: Optional[str]) -> str:
    s = str(v or "").strip()
    if not s:
        return "week"
    s_lower = s.lower()
    allowed = {"day", "week", "month", "year", "日", "週", "月", "年"}
    if s_lower in allowed:
        return s_lower
    if s in allowed:
        return s
    raise HTTPException(status_code=400, detail="Invalid range. Use day/week/month/year (or 日/週/月/年).")


async def _fetch_emotion_items(fn: str, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    resp = await sb_post_rpc(fn, payload, timeout=8.0)
    if resp.status_code >= 300:
        logger.error("Supabase rpc %s failed: %s", fn, resp.status_code)
        raise HTTPException(status_code=502, detail="Failed to fetch ranking")

    data = resp.json()
    items: List[Dict[str, Any]] = []
    if not isinstance(data, list):
        return items
    for row in data:
        if not isinstance(row, dict):
            continue
        count = int(row.get("count") or 0)
        items.append({
            "rank": int(row.get("rank") or 0),
            "emotion": str(row.get("emotion") or "").strip(),
            "count": count,
            "value": count,
        })
    return items


async def _fetch_ready_board_rows(metric_key: str, range_key: str) -> Optional[List[Dict[str, Any]]]:
    try:
        board = await fetch_latest_ready_ranking_board(metric_key)
    except Exception as exc:
        logger.warning("ranking board fetch failed: metric=%s err=%s", metric_key, exc)
        return None
    if not board:
        return None
    try:
        rows = select_board_rows(board, range_key)
    except Exception as exc:
        logger.warning("ranking board row selection failed: metric=%s range=%s err=%s", metric_key, range_key, exc)
        return None
    return [r for r in rows if isinstance(r, dict)]


def _coerce_int(value: Any, default: int = 0) -> int:
    try:
        return int(value or 0)
    except Exception:
        return int(default)


def _coerce_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _pick_first_int(row: Dict[str, Any], keys: List[str], *, default: int = 0) -> int:
    for key in keys:
        if row.get(key) is not None:
            return _coerce_int(row.get(key), default)
    return int(default)


def _publish_emotion_items_from_board_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        emotion = _coerce_text(r.get("emotion"))
        if not emotion:
            continue
        count = _pick_first_int(r, ["count", "value"], default=0)
        rank = _coerce_int(r.get("rank"), len(items) + 1)
        items.append({
            "rank": rank,
            "emotion": emotion,
            "count": count,
            "value": count,
        })
    items.sort(key=lambda x: (int(x.get("rank") or 0), str(x.get("emotion") or "")))
    return items


def register_ranking_routes(app: FastAPI) -> None:
    """Register ranking endpoints on the given FastAPI app."""

    @app.get("/ranking/emotions")
    async def ranking_emotions(
        range: str = Query(default="week"),
        authorization: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        # Auth required (prevents public scraping)
        await _require_user_id(authorization)
        p_range = _normalize_range(range)

        cache_key = f"ranking:emotions:{p_range}"
        cached = _ranking_cache_get(cache_key)
        if cached is not None:
            return cached

        board_rows = await _fetch_ready_board_rows("emotions", p_range)
        if board_rows is not None:
            items = _publish_emotion_items_from_board_rows(board_rows)
        else:
            items = await _fetch_emotion_items("rank_emotions", {"p_range": p_range})
        resp_out = {"status": "ok", "range": p_range, "timezone": "Asia/Tokyo", "items": items}
        _ranking_cache_set(cache_key, resp_out)
        return resp_out

    @app.get("/ranking/emotions/self")
    async def ranking_emotions_self(
        range: str = Query(default="week"),
        authorization: Optional[str] = Header(default=None),
    ) -> Dict[str, Any]:
        user_id = await _require_user_id(authorization)
        p_range = _normalize_range(range)

        cache_key = f"ranking:emotions_self:{user_id}:{p_range}"
        cached = _ranking_cache_get(cache_key)
        if cached is not None:
            return cached

        items = await _fetch_emotion_items("rank_user_emotions", {"p_user_id": user_id, "p_range": p_range})
        resp_out = {"status": "ok", "range": p_range, "timezone": "Asia/Tokyo", "items": items}
        _ranking_cache_set(cache_key, resp_out)
        return resp_out
