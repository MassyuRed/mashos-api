"""Count active, published Piece records for a single account."""
from __future__ import annotations

import os
from typing import Any

from supabase_client import ensure_supabase_config, sb_get

MYMODEL_REFLECTIONS_TABLE = (
    os.getenv("MYMODEL_REFLECTIONS_TABLE") or "mymodel_reflections"
).strip() or "mymodel_reflections"
MYMODEL_REFLECTIONS_READ_TABLE = (
    os.getenv("COCOLON_MYMODEL_REFLECTIONS_READ_TABLE")
    or os.getenv("MYMODEL_REFLECTIONS_READ_TABLE")
    or "mymodel_reflections_read"
).strip() or "mymodel_reflections_read"
EMOTION_GENERATED_SOURCE_TYPE = "emotion_generated"
_READY_STATUS_FILTER = "in.(ready,published)"


def _parse_exact_count(resp: Any) -> int:
    try:
        cr = resp.headers.get("content-range") or resp.headers.get("Content-Range") or ""
        if "/" not in cr:
            return 0
        total = cr.split("/", 1)[1].strip()
        return 0 if total in ("", "*") else max(0, int(total))
    except Exception:
        return 0


async def count_piece_generated_total_for_owner(
    owner_user_id: str,
) -> int:
    uid = str(owner_user_id or "").strip()
    if not uid:
        return 0
    ensure_supabase_config()
    params = {
        "select": "id",
        "owner_user_id": f"eq.{uid}",
        "source_type": f"eq.{EMOTION_GENERATED_SOURCE_TYPE}",
        "is_active": "eq.true",
        "status": _READY_STATUS_FILTER,
        "limit": "0",
    }
    resp = await sb_get(
        f"/rest/v1/{MYMODEL_REFLECTIONS_READ_TABLE}",
        params=params,
        prefer="count=exact",
        timeout=10.0,
    )
    if resp.status_code not in (200, 206):
        raise RuntimeError(
            f"piece_generated owner count failed: {resp.status_code}"
        )
    return _parse_exact_count(resp)


__all__ = [
    "EMOTION_GENERATED_SOURCE_TYPE",
    "MYMODEL_REFLECTIONS_TABLE",
    "MYMODEL_REFLECTIONS_READ_TABLE",
    "count_piece_generated_total_for_owner",
]
