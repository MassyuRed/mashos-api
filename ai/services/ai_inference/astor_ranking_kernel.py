# -*- coding: utf-8 -*-
"""Build the four global emotion aggregates for the existing ranking_board.v1 reader."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from supabase_client import ensure_supabase_config, sb_post_rpc
from astor_ranking_boards import (
    EMOTIONS_METRIC,
    RANKING_BOARD_TIMEZONE,
    RANKING_BOARD_VERSION,
    normalize_board_payload,
)

logger = logging.getLogger("astor_ranking_kernel")


RANKING_RANGE_KEYS: Sequence[str] = ("day", "week", "month", "year")

SUPPORTED_RANKING_METRICS: Sequence[str] = (EMOTIONS_METRIC,)


def _now_iso_z() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _canonical_metric_key(value: Any) -> str:
    key = str(value or "").strip().lower()
    if key not in SUPPORTED_RANKING_METRICS:
        raise ValueError(f"Unsupported ranking metric: {value}")
    return key


def _canonical_range_key(value: Any) -> str:
    s = str(value or "").strip().lower()
    if s in ("日",):
        return "day"
    if s in ("週",):
        return "week"
    if s in ("月",):
        return "month"
    if s in ("年",):
        return "year"
    return s or "week"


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


async def _rpc_rows(fn: str, payload: Mapping[str, Any]) -> List[Dict[str, Any]]:
    ensure_supabase_config()
    resp = await sb_post_rpc(str(fn or "").strip(), dict(payload or {}), timeout=10.0)
    if resp.status_code >= 300:
        body = (resp.text or "")[:1500]
        logger.error("ranking rpc failed: fn=%s status=%s body=%s", fn, resp.status_code, body)
        raise RuntimeError(f"ranking rpc failed: {fn} ({resp.status_code})")
    try:
        data = resp.json()
    except Exception as exc:
        logger.error("ranking rpc returned non-json: fn=%s err=%s", fn, exc)
        raise RuntimeError(f"ranking rpc returned invalid json: {fn}") from exc
    if not isinstance(data, list):
        return []
    return [row for row in data if isinstance(row, dict)]


def _normalize_emotions_rows(rows: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for raw in rows or []:
        if not isinstance(raw, Mapping):
            continue
        emotion = _coerce_text(raw.get("emotion"))
        if not emotion:
            continue
        count = _coerce_int(raw.get("count"), 0)
        rank = _coerce_int(raw.get("rank"), 0)
        items.append(
            {
                "rank": rank or (len(items) + 1),
                "emotion": emotion,
                "count": count,
                "value": count,
            }
        )
    items.sort(key=lambda x: (int(x.get("rank") or 0), str(x.get("emotion") or "")))
    return items


async def generate_metric_range_rows(
    metric_key: str,
    *,
    range_key: str,
) -> List[Dict[str, Any]]:
    _canonical_metric_key(metric_key)
    rk = _canonical_range_key(range_key)
    if rk not in RANKING_RANGE_KEYS:
        raise ValueError(f"Unsupported ranking range: {range_key}")

    rows = await _rpc_rows("rank_emotions", {"p_range": rk})
    return _normalize_emotions_rows(rows)


async def generate_ranking_board(
    metric_key: str,
    *,
    range_keys: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Build a global emotion board for the requested periods.

    The returned payload is already normalized into `ranking_board.v1` shape and
    can be stored directly via `astor_ranking_boards.upsert_ranking_board_draft`.
    """
    mk = _canonical_metric_key(metric_key)

    chosen_ranges: List[str] = []
    seen = set()
    for raw in (range_keys or RANKING_RANGE_KEYS):
        rk = _canonical_range_key(raw)
        if rk not in RANKING_RANGE_KEYS or rk in seen:
            continue
        seen.add(rk)
        chosen_ranges.append(rk)
    if not chosen_ranges:
        chosen_ranges = list(RANKING_RANGE_KEYS)

    ranges_payload: Dict[str, List[Dict[str, Any]]] = {}
    for rk in chosen_ranges:
        ranges_payload[rk] = await generate_metric_range_rows(mk, range_key=rk)

    board = {
        "version": RANKING_BOARD_VERSION,
        "metric_key": mk,
        "timezone": RANKING_BOARD_TIMEZONE,
        "generated_at": _now_iso_z(),
        "ranges": ranges_payload,
        "meta": {"kernel": "rpc_kernel_v1"},
    }
    return normalize_board_payload(mk, board)


__all__ = [
    "RANKING_RANGE_KEYS",
    "SUPPORTED_RANKING_METRICS",
    "generate_metric_range_rows",
    "generate_ranking_board",
]
