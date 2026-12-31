"""Authenticated, default-off application API with a persistent read-only mode."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from api_account_visibility import _require_user_id
from emlis_thread_config import MAX_ANSWER_CHARS, read_enabled, writes_enabled
from emlis_thread_store import ThreadStoreError
from user_text import has_user_text

logger = logging.getLogger(__name__)


async def _refresh_map_after_answer(owner: str, recorded_at: str) -> None:
    from analysis_cumulative_service import request_map_refresh
    try:
        await request_map_refresh(owner, trigger="emlis_answer", requested_at=recorded_at)
    except Exception:
        # The saved answer remains readable and an ordinary map opening can
        # reserve the existing owner job when it finds changed material.
        logger.warning("Cumulative map refresh enqueue failed after Emlis answer save")


class ThreadOperationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1, strict=True)
    idempotency_key: str = Field(min_length=1, max_length=128, strict=True)


class ThreadAnswerBody(ThreadOperationBody):
    include_in_piece: bool = Field(default=False, strict=True)
    question_id: str = Field(min_length=1, max_length=128, strict=True)
    answer_text: str = Field(min_length=1, max_length=MAX_ANSWER_CHARS, strict=True)
    authored_at: datetime | None = None

    @field_validator("answer_text")
    @classmethod
    def nonblank(cls, value):
        if not has_user_text(value):
            raise ValueError("answer_required")
        return value

    @field_validator("authored_at")
    @classmethod
    def offset_required(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("answer_time_offset_required")
        return value


class ThreadActionBody(ThreadOperationBody):
    action: Literal["skip", "stop", "continue", "retry_response"]
    question_id: str | None = Field(default=None, max_length=128)
    operation_id: UUID | None = None


class ThreadFrameFeedbackBody(ThreadOperationBody):
    frame_ref: str = Field(min_length=1,max_length=128)
    status: Literal["CONFIRMED","REJECTED","REVISED"]
    correction_text: str | None = Field(default=None,min_length=1,max_length=2000)


class ThreadInterpretationCorrectionBody(ThreadOperationBody):
    eius: bool = Field(default=False, strict=True)
    include_in_piece: bool = Field(default=False, strict=True)
    reread_id: UUID | None = None
    target_event_id: UUID
    target_text: str = Field(min_length=1, max_length=2000, strict=True)
    explanation: str = Field(min_length=1, max_length=2000, strict=True)

    @field_validator("target_text", "explanation")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("correction_fields_required")
        return value

class InterpretationUpdate(BaseModel):
    id: UUID
    thread_id: UUID
    target_event_id: UUID
    target_text: str
    explanation: str
    created_at: str
    revision: int
    reuse: bool
    state: Literal["saved", "pending", "ready", "unavailable", "needs_detail", "edited"]
    include_in_piece: bool | None = None
    reply_started_at: str | None = None
    reply_text: str | None


class UpdatePage(BaseModel):
    items: list[InterpretationUpdate]
    next_cursor: UUID | None


class MapUpdate(BaseModel):
    id: UUID
    kind: Literal["overview", "structure", "node", "edge"]
    target_text: str
    explanation: str
    created_at: str
    revision: int
    reuse: bool


class MapUpdatePage(BaseModel):
    items: list[MapUpdate]
    next_cursor: UUID | None


async def _refresh_after_map_note(owner_id):
    try:
        from analysis_cumulative_service import request_map_refresh
        await request_map_refresh(owner_id, force=True, trigger="manual", debounce_seconds=0)
    except Exception:  # noqa: BLE001 - do not turn an acknowledged save into a retry
        # The changed source already invalidates the prior current result.
        # A subsequent map view will ensure the queue if this request fails.
        logger.warning("Map refresh unavailable after saving a note preference")


class UpdateChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["edit", "delete", "pause", "resume"]
    expected_revision: int = Field(ge=1, strict=True)
    explanation: str | None = Field(default=None, min_length=1, max_length=2000, strict=True)


class ThreadFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")
    frame_key: str
    frame_ref: str
    trigger: str
    received_meaning: str
    input_id: UUID
    recorded_at: str
    status: Literal["TENTATIVE","CONFIRMED","REJECTED","REVISED"]
    correction_text: str | None

class ThreadOperationReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    idempotency_key: str
    event_id: UUID
    question_id: str | None
    operation_id: UUID | None
    attempt_id: UUID | None
    status: str


class ThreadOriginal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    created_at: str
    memo: str | None
    memo_action: str | None


class ThreadTimelineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    include_in_piece: bool | None = None
    event_id: UUID
    round_index: int = Field(default=0, ge=0, le=3)
    kind: Literal["OBSERVATION", "QUESTION", "ANSWER", "CORRECTION"]
    recorded_at: str | None = None
    text: str
    stage: str | None = None
    is_current: bool | None = None
    question_id: str | None = None
    authored_at: str | None = None
    is_disputed: bool | None = None
    target_event_id: UUID | None = None
    target_text: str | None = None
    assessment: Literal["NEEDS_DETAIL", "UNASSESSED"] | None = None
    operation_key: str | None = None


class ThreadObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    text: str
    recipient_display_name_call: str | None = None


class ThreadResponse(BaseModel):
    """Exact public allowlist; private events/graphs/checkpoints cannot escape."""
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["cocolon.emlis_thread.application.v1"]
    thread_id: UUID | None
    revision: int | None = None
    state: Literal["NOT_CREATED", "INITIALIZING", "AWAITING_ANSWER", "AWAITING_CONTINUE", "REFINING", "COMPLETED", "RESPONSE_FAILED"]
    original: ThreadOriginal
    timeline: list[ThreadTimelineItem]
    pending_question: ThreadTimelineItem | None = None
    current_observation: ThreadObservation | None = None
    body_state: str | None = None
    answer_saved: bool = False
    answer_assessment: str | None = None
    meaning_updated: bool = False
    failure_code: str | None = None
    operation_id: UUID | None = None
    attempt_id: UUID | None = None
    requested_attempt_id: UUID | None = None
    can_retry: bool
    can_write: bool = True
    can_continue: bool = False
    issued_count: int = 0
    question_limit: int = 1
    started_question_limit: int = 1
    processing_deadline_at: str | None = None
    saved_original_piece_available: bool = False
    interpretive_frames: list[ThreadFrame] = Field(default_factory=list)
    requested_operation: ThreadOperationReceipt | None = None
    correction_saved: bool = False
    correction_assessment: Literal["NEEDS_DETAIL", "UNASSESSED"] | None = None
    can_correct: bool = False
    correction_target: ThreadObservation | None = None


def register_emlis_thread_routes(app: FastAPI, *, service=None):
    def owner():
        if service is not None:
            return service
        from emlis_thread_factory import application_thread_service
        return application_thread_service()

    async def user(authorization, response, *, write=False):
        response.headers["Cache-Control"] = "private, no-store"
        if not read_enabled():
            raise HTTPException(404, "emlis_thread_not_enabled", headers={"Cache-Control": "private, no-store"})
        me = await _require_user_id(authorization)
        if write and not writes_enabled():
            raise HTTPException(503, "application_paused", headers={"Cache-Control": "private, no-store"})
        return me

    async def call(awaitable):
        try:
            return await awaitable
        except ThreadStoreError as exc:
            raise HTTPException(exc.status, exc.code, headers={"Cache-Control": "private, no-store"}) from None

    @app.get("/emlis/threads/by-input/{emotion_id}", response_model=ThreadResponse, response_model_exclude_unset=True)
    async def read_thread(emotion_id: UUID, response: Response, authorization: str | None = Header(default=None)):
        me = await user(authorization, response)
        return await call(owner().get(me, str(emotion_id)))

    @app.post("/emlis/threads/{thread_id}/answers", response_model=ThreadResponse, response_model_exclude_unset=True)
    async def answer(thread_id: UUID, body: ThreadAnswerBody, response: Response, background_tasks: BackgroundTasks,
                     authorization: str | None = Header(default=None)):
        me = await user(authorization, response, write=True)
        values = body.model_dump(exclude_unset=True)
        values["authored_at"] = body.authored_at.isoformat() if body.authored_at else None
        return await call(owner().answer(
            me, str(thread_id), **values,
            on_answer_saved=lambda recorded_at: background_tasks.add_task(_refresh_map_after_answer, me, recorded_at),
        ))

    @app.post("/emlis/threads/{thread_id}/actions", response_model=ThreadResponse, response_model_exclude_unset=True)
    async def action(thread_id: UUID, body: ThreadActionBody, response: Response, authorization: str | None = Header(default=None)):
        me = await user(authorization, response, write=True)
        values = body.model_dump()
        values["operation_id"] = str(body.operation_id) if body.operation_id else None
        return await call(owner().action(me, str(thread_id), **values))

    @app.post("/emlis/threads/{thread_id}/frames",response_model=ThreadResponse,response_model_exclude_unset=True)
    async def frame_feedback(thread_id: UUID,body: ThreadFrameFeedbackBody,response: Response,authorization: str | None = Header(default=None)):
        me = await user(authorization,response,write=True)
        return await call(owner().frame_feedback(me,str(thread_id),**body.model_dump()))

    @app.post("/emlis/threads/{thread_id}/corrections", response_model=ThreadResponse | InterpretationUpdate, response_model_exclude_unset=True)
    async def interpretation_correction(thread_id: UUID, body: ThreadInterpretationCorrectionBody,
                                        response: Response, authorization: str | None = Header(default=None)):
        me = await user(authorization, response, write=True)
        values = body.model_dump(exclude_unset=True)
        values["target_event_id"] = str(body.target_event_id)
        if values.pop("eius", False):
            from emlis_interpretation_updates import reread

            if "reread_id" in values:
                if body.reread_id is None or "include_in_piece" in values:
                    raise HTTPException(422, "eius_invalid_read_request", headers={"Cache-Control": "private, no-store"})
                values["reread_id"] = str(body.reread_id)
            return await call(reread(owner(), me, str(thread_id), **values))
        if "reread_id" in values or "include_in_piece" in values:
            raise HTTPException(422, "eius_required", headers={"Cache-Control": "private, no-store"})
        return await call(owner().correct_interpretation(me, str(thread_id), paid_only=True, **values))

    @app.get("/emlis/interpretation-updates", response_model=UpdatePage, response_model_exclude_unset=True)
    async def read_updates(response: Response, thread_id: UUID | None = None, cursor: UUID | None = None,
                           authorization: str | None = Header(default=None)):
        from emlis_interpretation_updates import list_updates

        me = await user(authorization, response)
        return await call(list_updates(me, str(thread_id) if thread_id else None, str(cursor) if cursor else None))

    @app.post("/emlis/interpretation-updates/{entry_id}", response_model=dict[str, bool])
    async def change_update(entry_id: UUID, body: UpdateChange, response: Response,
                            authorization: str | None = Header(default=None)):
        from emlis_interpretation_updates import change

        me = await user(authorization, response, write=True)
        return await call(change(me, str(entry_id), **body.model_dump()))

    @app.get("/emlis/map-updates", response_model=MapUpdatePage)
    async def list_map_notes(response: Response, cursor: UUID | None = None,
                             authorization: str | None = Header(default=None)):
        from emlis_interpretation_updates import list_map_updates

        me = await user(authorization, response)
        return await call(list_map_updates(me, str(cursor) if cursor else None))

    @app.post("/emlis/map-updates/{entry_id}", response_model=dict[str, bool])
    async def change_map_note(entry_id: UUID, body: UpdateChange, response: Response, tasks: BackgroundTasks,
                              authorization: str | None = Header(default=None)):
        from emlis_interpretation_updates import change_map_update

        me = await user(authorization, response, write=True)
        saved = await call(change_map_update(me, str(entry_id), **body.model_dump()))
        tasks.add_task(_refresh_after_map_note, me)
        return saved
