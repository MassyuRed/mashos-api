from __future__ import annotations

from typing import Any, Optional

from fastapi import FastAPI, Header, Path, Query, Request, Response

from api_emotion_piece import (
    EmotionReflectionPreviewRequest,
    EmotionReflectionPreviewResponse,
    EmotionReflectionQuotaResponse,
)
from api_nexus import (
    NexusRecommendUsersResponse,
)
from route_compat_delegate import call_registered_route_json


def register_piece_compat_routes(app: FastAPI, *, include_preview: bool = True,
                                 include_quota: bool = True) -> None:
    async def compat_emotion_reflection_quota(
        authorization: Optional[str] = Header(default=None, alias='Authorization'),
    ) -> EmotionReflectionQuotaResponse:
        payload = await call_registered_route_json(
            app,
            path='/emotion/piece/quota',
            detail='Legacy /emotion/reflection/quota compat failed',
            authorization=authorization,
        )
        return EmotionReflectionQuotaResponse(**payload)

    # A save-quota response cannot be projected through the old publish DTO.
    if include_quota:
        app.add_api_route('/emotion/reflection/quota', compat_emotion_reflection_quota,
                          methods=['GET'], response_model=EmotionReflectionQuotaResponse)

    async def compat_emotion_reflection_preview(
        request: Request,
        payload: EmotionReflectionPreviewRequest,
        authorization: Optional[str] = Header(default=None, alias='Authorization'),
    ) -> EmotionReflectionPreviewResponse:
        result = await call_registered_route_json(
            app,
            path='/emotion/piece/preview',
            method='POST',
            detail='Legacy /emotion/reflection/preview compat failed',
            request=request,
            payload=payload,
            authorization=authorization,
        )
        return EmotionReflectionPreviewResponse(**result)

    # The old DTO/delegate cannot call the saved-source v2 preview handler.
    # Default registration preserves the alias; the isolated candidate omits it.
    if include_preview:
        app.add_api_route('/emotion/reflection/preview', compat_emotion_reflection_preview,
                          methods=['POST'], response_model=EmotionReflectionPreviewResponse)

    @app.get('/mymodel/recommend/users', response_model=NexusRecommendUsersResponse)
    async def compat_mymodel_recommend_users(
        limit: int = Query(default=8, ge=1, le=100),
        authorization: Optional[str] = Header(default=None, alias='Authorization'),
    ) -> NexusRecommendUsersResponse:
        payload = await call_registered_route_json(
            app,
            path='/nexus/recommend/users',
            detail='Legacy /mymodel/recommend/users compat failed',
            limit=limit,
            authorization=authorization,
        )
        return NexusRecommendUsersResponse(**payload)
