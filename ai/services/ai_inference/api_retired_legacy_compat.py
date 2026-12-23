from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException


def _gone(detail: str) -> HTTPException:
    return HTTPException(status_code=410, detail=detail)


def register_retired_legacy_compat_routes(app: FastAPI) -> None:
    """Register unpaired legacy public endpoints that are intentionally retired.

    These endpoints have no canonical replacement and must not live in core runtime modules.
    They remain available only as 410 compatibility surfaces during the sunset window.
    """

    @app.get("/profile-create/questions")
    @app.get("/account/profile-create")
    @app.post("/profile-create/answers")
    async def profile_create_retired() -> Any:
        raise _gone("固定質問による自己紹介は終了しました。")

    @app.post("/emotion/secret")
    async def emotion_secret_retired() -> Any:
        raise _gone("感情入力のシークレット設定は終了しました。記録は変更されていません。")

    @app.get("/friends/manage")
    async def friends_manage_retired() -> Any:
        raise _gone("Friends manage is no longer available")

    @app.get("/mymodel/qna/discoveries/reflections")
    async def piece_discoveries_reflections_retired() -> Any:
        raise _gone("Discoveries is no longer available")

    @app.post("/mymodel/qna/discoveries/submit")
    async def piece_discoveries_submit_retired() -> Any:
        raise _gone("Discoveries is no longer available")

    @app.post("/mymodel/qna/discoveries/delete")
    async def piece_discoveries_delete_retired() -> Any:
        raise _gone("Discoveries is no longer available")

    @app.get("/mymodel/qna/discoveries/history")
    async def piece_discoveries_history_retired() -> Any:
        raise _gone("Discoveries is no longer available")

    # All former ranking surfaces are static retirement notices only.
    @app.get("/ranking/emotions")
    @app.get("/ranking/emotions/self")
    @app.get("/nexus/emotion-ranking")
    @app.get("/ranking/input_count")
    @app.get("/ranking/input_length")
    @app.get("/ranking/login_streak")
    @app.get("/ranking/piece_views")
    @app.get("/ranking/piece_resonances")
    @app.get("/ranking/mymodel_resonances")
    async def personal_rankings_retired() -> Any:
        raise _gone("ランキングと今日の全体感情は廃止しました。")

    @app.get("/ranking/mymodel_used")
    async def ranking_mymodel_used_retired() -> Any:
        raise _gone("マイモデルの利用回数ランキングは利用できません")

    @app.get("/ranking/mymodel_questions")
    async def ranking_piece_questions_retired() -> Any:
        raise _gone("ピースの質問ランキングは利用できません")

    @app.get("/ranking/mymodel_discoveries")
    async def ranking_piece_discoveries_retired() -> Any:
        raise _gone("ピースの発見ランキングは利用できません")
