"""Read saved profile sources used by Piece without exposing a profile editor."""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Set

import httpx
from fastapi import HTTPException

from profile_create_entitlements import filter_question_rows_for_build_tier
from supabase_client import sb_get, sb_service_role_headers

logger = logging.getLogger(__name__)

QUESTIONS_TABLE = (os.getenv("COCOLON_MYMODEL_CREATE_QUESTIONS_TABLE", "profile_create_questions") or "").strip() or "profile_create_questions"
ANSWERS_READ_TABLE = (
    os.getenv("COCOLON_PROFILE_CREATE_ANSWERS_READ_TABLE")
    or os.getenv("COCOLON_MYMODEL_CREATE_ANSWERS_READ_TABLE")
    or "profile_create_answers"
).strip() or "profile_create_answers"

ANSWER_SELECT_BASE = "question_id,answer_text,updated_at,is_secret"
ANSWER_SELECT_WITH_DISPLAY = "question_id,answer_text,updated_at,is_secret,reflection_display_text,reflection_display_state,reflection_format_version,reflection_format_meta,reflection_display_updated_at"


def _looks_like_missing_reflection_display_columns(detail: Any) -> bool:
    txt = str(detail or "").lower()
    return ("reflection_display_" in txt) or ("reflection_format_" in txt)


async def _sb_get(path: str, *, params: Optional[Dict[str, str]] = None) -> httpx.Response:
    return await sb_get(path, params=params, headers=sb_service_role_headers(), timeout=8.0)


async def _fetch_questions(*, build_tier: str) -> List[Dict[str, Any]]:
    rows = await _fetch_questions_all_active()
    return filter_question_rows_for_build_tier(rows, build_tier=build_tier)


async def _fetch_questions_all_active() -> List[Dict[str, Any]]:
    """Return active rows in stable display order for the plan filter."""
    resp = await _sb_get(
        f"/rest/v1/{QUESTIONS_TABLE}",
        params={
            "select": "id,question_text,sort_order,tier,is_active",
            "is_active": "eq.true",
            "order": "sort_order.asc,id.asc",
        },
    )
    if resp.status_code >= 300:
        logger.error("Supabase %s select failed: %s", QUESTIONS_TABLE, resp.status_code)
        raise HTTPException(status_code=502, detail="Failed to load profile create questions")
    rows = resp.json()
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


async def _fetch_answers(*, user_id: str, question_ids: Optional[Set[int]] = None) -> Dict[int, Dict[str, Any]]:
    uid = str(user_id or "").strip()
    if not uid:
        return {}

    base_params: Dict[str, str] = {
        "user_id": f"eq.{uid}",
    }
    # If filtering by question_ids, use `in.(...)`
    if question_ids:
        ids = sorted({int(x) for x in question_ids if isinstance(x, int) or str(x).strip().isdigit()})
        if ids:
            base_params["question_id"] = f"in.({','.join(str(i) for i in ids)})"

    params_v2 = dict(base_params)
    params_v2["select"] = ANSWER_SELECT_WITH_DISPLAY
    resp = await _sb_get(f"/rest/v1/{ANSWERS_READ_TABLE}", params=params_v2)
    if resp.status_code >= 300 and _looks_like_missing_reflection_display_columns(resp.text):
        logger.warning("Reflection display columns not available on %s yet; falling back to base select", ANSWERS_READ_TABLE)
        params_v1 = dict(base_params)
        params_v1["select"] = ANSWER_SELECT_BASE
        resp = await _sb_get(f"/rest/v1/{ANSWERS_READ_TABLE}", params=params_v1)

    if resp.status_code >= 300:
        logger.error("Supabase %s select failed: %s", ANSWERS_READ_TABLE, resp.status_code)
        raise HTTPException(status_code=502, detail="Failed to load create answers")

    rows = resp.json()
    out: Dict[int, Dict[str, Any]] = {}
    if isinstance(rows, list):
        for r in rows:
            if not isinstance(r, dict):
                continue
            try:
                qid = int(r.get("question_id"))
            except Exception:
                continue
            out[qid] = r
    return out
