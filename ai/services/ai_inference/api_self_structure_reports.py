from __future__ import annotations

"""Current Self Structure report read API entrypoint.

This module owns the current-vocabulary Self Structure report history/detail
route definitions. Legacy MyProfile-named modules may delegate here during the
rename-safe phase.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, Header, HTTPException, Path, Query, Response
from pydantic import BaseModel, Field

from api_account_visibility import _require_user_id
from analysis_cumulative_service import MAP_BRANCH_COMBINED_MAX_ITEMS, MAP_BRANCH_MAX_ITEMS, MAP_BRANCH_PAGE_SIZE
from report_artifact_read_service import get_detail, list_history


class SelfStructureReportHistoryItem(BaseModel):
    id: str
    report_type: str
    title: Optional[str] = None
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    generated_at: Optional[str] = None
    updated_at: Optional[str] = None
    source_profile: Optional[str] = None
    snapshot_month: Optional[str] = None
    captured_at: Optional[str] = None


class SelfStructureReportHistoryResponse(BaseModel):
    status: str = "ok"
    items: List[SelfStructureReportHistoryItem] = Field(default_factory=list)
    limit: int = 60
    offset: int = 0
    has_more: bool = False
    next_offset: Optional[int] = None
    subscription_tier: str = "free"


class SelfStructureReportDetailItem(SelfStructureReportHistoryItem):
    content_text: Optional[str] = None
    content_json: Dict[str, Any] = Field(default_factory=dict)


class SelfStructureReportDetailResponse(BaseModel):
    status: str = "ok"
    item: SelfStructureReportDetailItem
    map_subscription_tier: Optional[Literal['free', 'plus', 'premium']] = None
    map_plan_scoped: bool = False
    map_has_overflow: Optional[bool] = Field(default=None, exclude_if=lambda value: value is None)
    map_continuation_unconfirmed: Optional[bool] = Field(default=None, exclude_if=lambda value: value is None)


def register_self_structure_report_routes(app: FastAPI) -> None:
    @app.get("/self-structure/reports/history", response_model=SelfStructureReportHistoryResponse)
    async def get_self_structure_report_history(
        response: Response,
        report_type: str = Query(default="monthly"),
        limit: int = Query(default=60, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ) -> SelfStructureReportHistoryResponse:
        """Current owner for Self Structure report history."""
        me = await _require_user_id(authorization)
        payload = await list_history(
            user_id=me,
            family="self_structure",
            report_type=str(report_type or "monthly"),
            limit=int(limit or 60),
            offset=int(offset or 0),
            now_utc=datetime.now(timezone.utc),
        )
        response.headers['Cache-Control'] = 'private, no-store'
        return SelfStructureReportHistoryResponse(**payload)

    @app.get("/self-structure/reports/{report_id}", response_model=SelfStructureReportDetailResponse)
    async def get_self_structure_report_detail(
        response: Response,
        report_id: str = Path(..., min_length=1),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
        month: Optional[str] = Query(default=None),
        map_renderer: Optional[str] = Header(default=None, alias="X-Watashi-Map-Renderer"),
        map_structure_relations: Optional[str] = Header(default=None, alias="X-Watashi-Map-Structure-Relations"),
        map_continuation: Optional[str] = Header(default=None, alias="X-Watashi-Map-Continuation"),
        map_continuation_items: Optional[str] = Header(default=None, alias="X-Watashi-Map-Continuation-Items"),
        map_continuation_status: Optional[str] = Header(default=None, alias="X-Watashi-Map-Continuation-Status"),
    ) -> SelfStructureReportDetailResponse:
        """Current owner for Self Structure report detail."""
        me = await _require_user_id(authorization)
        branch_view = dict(include_branches=map_renderer == 'semantic.v3')
        if branch_view['include_branches'] and map_continuation == 'v1':
            branch_view['include_overflow'] = 'items.v1' if map_continuation_items == 'v1' else True
        payload = await get_detail(
            user_id=me,
            family="self_structure",
            report_id=str(report_id or "").strip(),
            now_utc=datetime.now(timezone.utc),
            month=month,
            **branch_view,
        )
        from analysis_cumulative_service import map_response_for_renderer
        response.headers['Cache-Control'] = 'private, no-store'
        return SelfStructureReportDetailResponse(**map_response_for_renderer(
            payload, map_renderer, map_structure_relations, map_continuation_status))

    @app.get("/self-structure/reports/{report_id}/branches")
    async def get_map_branches(
        response: Response,
        report_id: str = Path(..., min_length=1),
        offset: int = Query(default=0, ge=0, le=MAP_BRANCH_COMBINED_MAX_ITEMS),
        month: Optional[str] = Query(default=None),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
        map_continuation: Optional[str] = Header(default=None, alias="X-Watashi-Map-Continuation"),
        map_continuation_items: Optional[str] = Header(default=None, alias="X-Watashi-Map-Continuation-Items"),
    ):
        me = await _require_user_id(authorization)
        from analysis_cumulative_service import map_overflow_branches
        response.headers['Cache-Control'] = 'private, no-store'
        include_items = map_continuation == 'v1' and map_continuation_items == 'v1'
        if offset > MAP_BRANCH_MAX_ITEMS and (not include_items or offset % MAP_BRANCH_PAGE_SIZE):
            raise HTTPException(422, 'analysis_map_continuation_offset_invalid')
        return await map_overflow_branches(me, report_id, month=month, offset=offset, include_items=include_items)

    @app.get("/self-structure/reports/{report_id}/evidence")
    async def get_map_evidence(
        response: Response,
        report_id: str = Path(..., min_length=1),
        node: str = Query(...),
        month: Optional[str] = Query(default=None),
        authorization: Optional[str] = Header(default=None, alias="Authorization"),
    ):
        me = await _require_user_id(authorization)
        from analysis_cumulative_service import map_evidence
        response.headers['Cache-Control'] = 'private, no-store'
        return await map_evidence(me, report_id, node, month=month)


__all__ = [
    "SelfStructureReportHistoryItem",
    "SelfStructureReportHistoryResponse",
    "SelfStructureReportDetailItem",
    "SelfStructureReportDetailResponse",
    "register_self_structure_report_routes",
]
