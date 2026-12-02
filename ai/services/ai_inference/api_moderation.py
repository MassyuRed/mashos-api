"""Signed-in reports and private block management."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from api_account_visibility import _require_user_id
from api_follow import _invalidate_friend_api_caches
from api_emotion_submit import _invalidate_emotion_log_receiver_caches
from moderation_store import NO_STORE, moderation_rpc
from piece_generated_access import generated_public_id, resolve_generated_reflection_access
from piece_generated_display import get_public_generated_reflection_text


class ContentReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_type: Literal[
        "piece_post", "user", "emlis_reply", "piece_preview", "piece_saved",
        "deep_insight_question", "watashi_map",
    ]
    target_id: str = Field(min_length=1, max_length=160)
    reason: Literal["harassment", "inappropriate", "spam", "privacy", "other"]
    details: str | None = Field(default=None, max_length=1000)


class ModerationSuccess(BaseModel):
    ok: Literal[True] = True


class UserBlock(BaseModel):
    user_id: UUID
    display_name: str | None
    created_at: datetime


class UserBlocks(BaseModel):
    items: list[UserBlock]


def _target_uuid(value: str) -> str:
    try:
        return str(UUID(value))
    except (AttributeError, ValueError, TypeError):
        raise HTTPException(422, "Invalid moderation target", headers=NO_STORE) from None


async def _report_target(reporter_id: str, body: ContentReport) -> tuple[str, str, str | None]:
    target_id = body.target_id.strip()
    if body.target_type == "piece_post":
        if target_id.startswith("reflection:"):
            try:
                row = await resolve_generated_reflection_access(
                    viewer_user_id=reporter_id, q_instance_id=target_id,
                )
            except HTTPException as error:
                if error.status_code in (403, 404):
                    raise HTTPException(404, "Moderation target not found", headers=NO_STORE) from None
                raise
            canonical_id = generated_public_id(row)
            return canonical_id, _target_uuid(row["id"]), get_public_generated_reflection_text(row)
        if target_id.startswith("piece:"):
            target_uuid = _target_uuid(target_id.removeprefix("piece:"))
            return f"piece:{target_uuid}", target_uuid, None
        raise HTTPException(422, "Invalid moderation target", headers=NO_STORE)
    if body.target_type == "watashi_map":
        target_id = target_id.removeprefix("artifact:")
    target_uuid = _target_uuid(target_id)
    return target_uuid, target_uuid, None


def _success(payload: object) -> ModerationSuccess:
    if payload is not True:
        raise HTTPException(503, "Moderation unavailable", headers=NO_STORE)
    return ModerationSuccess()


def register_moderation_routes(app: FastAPI) -> None:
    @app.post("/moderation/reports", response_model=ModerationSuccess)
    async def submit_report(body: ContentReport, response: Response, authorization: str | None = Header(default=None)):
        response.headers.update(NO_STORE)
        reporter = await _require_user_id(authorization)
        target_id, target_uuid, legacy_text = await _report_target(reporter, body)
        result = await moderation_rpc("moderation_submit_content_report_v1", {
            "p_reporter_id": reporter, "p_target_type": body.target_type,
            "p_target_id": target_id, "p_target_uuid": target_uuid, "p_reason": body.reason,
            "p_details": body.details, "p_legacy_readable_text": legacy_text,
        })
        return _success(result)

    @app.get("/moderation/blocks", response_model=UserBlocks)
    async def list_blocks(response: Response, authorization: str | None = Header(default=None)):
        response.headers.update(NO_STORE)
        viewer = await _require_user_id(authorization)
        result = await moderation_rpc("moderation_read_user_blocks_v1", {"p_user_id": viewer})
        try:
            return UserBlocks.model_validate({"items": result})
        except ValidationError:
            raise HTTPException(503, "Moderation unavailable", headers=NO_STORE) from None

    async def set_block(user_id: UUID, blocked: bool, response: Response, authorization: str | None):
        response.headers.update(NO_STORE)
        viewer = await _require_user_id(authorization)
        target = str(user_id)
        result = _success(await moderation_rpc("moderation_set_user_block_v1", {
            "p_user_id": viewer, "p_target_user_id": target, "p_blocked": blocked,
        }))
        await _invalidate_friend_api_caches(viewer, target)
        await _invalidate_emotion_log_receiver_caches([viewer, target])
        return result

    @app.put("/moderation/blocks/{user_id}", response_model=ModerationSuccess)
    async def block_user(user_id: UUID, response: Response, authorization: str | None = Header(default=None)):
        return await set_block(user_id, True, response, authorization)

    @app.delete("/moderation/blocks/{user_id}", response_model=ModerationSuccess)
    async def unblock_user(user_id: UUID, response: Response, authorization: str | None = Header(default=None)):
        return await set_block(user_id, False, response, authorization)
