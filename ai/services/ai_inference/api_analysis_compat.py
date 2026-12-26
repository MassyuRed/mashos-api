from __future__ import annotations

from typing import Literal, Optional

from fastapi import FastAPI, Header, Path, Query

from api_analysis_reads import MyWebHomeSummaryResponse, MyWebWeeklyDaysResponse
from api_analysis_reports import (
    MyWebEnsureRequest,
    MyWebEnsureResponse,
    MyWebReadyReportsResponse,
    MyWebReportDetailResponse,
)
from api_report_reads import MyWebUnreadStatusResponse
from route_compat_delegate import call_registered_route_json


def register_analysis_compat_routes(app: FastAPI) -> None:
    @app.get('/myweb/home-summary', response_model=MyWebHomeSummaryResponse)
    async def compat_myweb_home_summary(
        authorization: Optional[str] = Header(default=None, alias='Authorization'),
    ) -> MyWebHomeSummaryResponse:
        payload = await call_registered_route_json(
            app,
            path='/analysis/home-summary',
            detail='Legacy /myweb/home-summary compat failed',
            authorization=authorization,
        )
        return MyWebHomeSummaryResponse(**payload)
