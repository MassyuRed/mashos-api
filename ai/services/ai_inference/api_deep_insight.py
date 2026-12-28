"""Normal authenticated routes for DeepInsight and its private 4B request."""
from __future__ import annotations

import asyncio
from base64 import b64decode, urlsafe_b64encode
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
import json
import logging
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from pydantic import (
    AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, ValidationError, field_serializer, field_validator,
    model_validator,
)

from api_emotion_submit import _extract_bearer_token, _resolve_user_id_from_token
from cocolon_meaning_experience_engine.deep_insight_question import (
    QuestionCandidate, QuestionPlanRejectionReason, QuestionRejectionStage, QuestionRun,
    generate_question, prepare_question_material, theme_question_aliases,
)
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_DISPLAY_WORDING_CORRECTIONS
from emlis_thread_config import MAX_ANSWER_CHARS, natural_reply_provider_settings
from generation_lock import build_lock_key, release_lock, try_acquire_lock
from piece_v2_runtime_control import piece_feature_flags_for_app
from response_microcache import get_or_compute
from supabase_client import sb_get, sb_post_rpc
from user_text import has_user_text


logger = logging.getLogger(__name__)
Lane = Literal["records", "theme"]
QuestionStatus = Literal["issued", "existing", "no_question", "daily_limit"]
_GENERATION_BUDGET_SECONDS = 96
_MODEL_REPLY_MARGIN_SECONDS = 1.0
_ISSUANCE_DEADLINE: ContextVar[float | None] = ContextVar("deep_insight_issuance_deadline", default=None)
_STORAGE_RPC_SECONDS = 8.0
_ISSUE_CONFIRMATION_SECONDS = _STORAGE_RPC_SECONDS
_NO_MERIT_CACHE_SECONDS = 15 * 60
_PIECE_SOURCE_LOOKUP_SECONDS = 1.5
_LOCK_RELEASE_SECONDS = 4.0
_PENDING_LOCK_RELEASES: set[asyncio.Task] = set()
PAID_PLAN_REQUIRED = "deep_insight_paid_plan_required"


class Question(BaseModel):
    id: UUID
    lane: Lane
    theme: str | None
    question_text: str
    issued_on: date
    answer_text: str | None
    answered_at: datetime | None
    answer_revision: int | None = Field(default=None, ge=0, strict=True, exclude_if=lambda value: value is None)

    @field_serializer("question_text")
    def display_question_text(self, text: str) -> str:
        if self.lane == "theme":
            return THEME_DISPLAY_WORDING_CORRECTIONS.get((self.theme, text), text)
        return text


class HistoryQuestion(Question):
    piece_source_input_id: UUID | None = Field(default=None, exclude_if=lambda value: value is None)


class HistoryPage(BaseModel):
    items: list[HistoryQuestion]
    next_cursor: str | None


class _HistoryPosition(BaseModel):
    issued_on: date
    issued_at: AwareDatetime
    id: UUID


class _HistoryCursor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    owner: UUID
    position: _HistoryPosition


class _StoredHistoryPage(BaseModel):
    items: list[HistoryQuestion]
    next_position: _HistoryPosition | None
    can_use_records: bool


class DeepInsightState(BaseModel):
    can_use_theme: bool
    can_use_records: bool = True
    records: Question | None
    theme: Question | None
    record_available_today: bool
    theme_available_today: bool
    theme_next_available_at: datetime | None = None
    theme_notification_enabled: bool = False
    history: list[HistoryQuestion]
    history_next_cursor: str | None = Field(default=None, exclude_if=lambda value: value is None)


class _StoredState(DeepInsightState):
    day: date
    history_next_position: _HistoryPosition | None = None


class QuestionCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lane: Lane
    theme: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def require_theme_only_in_theme_lane(self):
        if self.lane == "theme":
            if not self.theme or not self.theme.strip() or any(c in self.theme for c in "\n\r\x00"):
                raise ValueError("deep_insight_theme_required")
            self.theme = self.theme.strip()
        elif self.theme is not None:
            raise ValueError("deep_insight_theme_not_expected")
        return self


class QuestionResult(BaseModel):
    status: QuestionStatus
    question: Question | None = None
    theme_next_available_at: datetime | None = None


@dataclass(frozen=True)
class _Attempt:
    disposition: str
    result: QuestionResult | None = None
    error: tuple[int, str, dict[str, str] | None] | None = None
    rejection_stage: QuestionRejectionStage | None = None
    plan_rejection_reason: QuestionPlanRejectionReason | None = None
    theme_collision_candidate: tuple[str, str] | None = None
    unsaved_theme_candidate: QuestionCandidate | None = None


class AnswerCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question_id: UUID
    answer_text: str = Field(min_length=1, max_length=MAX_ANSWER_CHARS)
    # Omitted on first submission. A malformed edit must never become an initial answer.
    expected_answer_revision: int | None = Field(default=None, ge=0, le=2147483647, strict=True)

    @field_validator("expected_answer_revision")
    @classmethod
    def require_revision_if_set(cls, value):
        if value is None:
            raise ValueError("deep_insight_revision_required")
        return value

    @field_validator("answer_text")
    @classmethod
    def require_answer(cls, value):
        if not has_user_text(value) or "\x00" in value:
            raise ValueError("deep_insight_answer_required")
        return value


class AnswerResult(BaseModel):
    question: HistoryQuestion


class ThemeNotification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


class _StoredAnswer(AnswerResult):
    inserted: bool


async def _owner(authorization: str | None = Header(default=None)) -> str:
    token = _extract_bearer_token(authorization)
    if not token:
        raise HTTPException(401, "deep_insight_auth_required", headers={"WWW-Authenticate": "Bearer"})
    resolved = await _resolve_user_id_from_token(token)
    try:
        return str(UUID(resolved))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(401, "deep_insight_auth_required") from None


async def _rpc(name, payload):
    try:
        # HTTPX limits individual I/O phases. Bound the full RPC so a write
        # can time out and still leave time for a separate confirmation read.
        async with asyncio.timeout(_STORAGE_RPC_SECONDS):
            response = await sb_post_rpc(name, payload, timeout=_STORAGE_RPC_SECONDS)
            result = response.json()
    except (httpx.HTTPError, TimeoutError, TypeError, ValueError, RuntimeError):
        raise HTTPException(503, "deep_insight_storage_unavailable") from None
    if response.status_code >= 300:
        code = result.get("code") if isinstance(result, dict) else None
        if code == "42501" and result.get("message") in (
                PAID_PLAN_REQUIRED, "deep_insight_records_locked", "health_consent_required"):
            raise HTTPException(403, result["message"])
        error = {
            "P0002": (404, "deep_insight_question_unavailable"),
            "23505": (409, "deep_insight_answer_conflict"),
            "42501": (403, "deep_insight_theme_locked"),
            "22023": (422, "deep_insight_request_invalid"),
        }.get(code, (503, "deep_insight_storage_unavailable"))
        raise HTTPException(*error)
    if not isinstance(result, dict):
        raise HTTPException(503, "deep_insight_storage_unavailable")
    return result


def _stored(model, result):
    try:
        return model.model_validate(result)
    except ValidationError:
        raise HTTPException(503, "deep_insight_storage_unavailable") from None


async def _generate_candidate(system: str, material: dict) -> str:
    # The existing normal Emlis recipient author serves OpenAI-compatible
    # system/user messages. This is a separate request and never uses its
    # recipient reply as a question or as evidence.
    settings = natural_reply_provider_settings()
    endpoint, model, key = (settings[name].strip() for name in ("endpoint", "model", "api_key"))
    try:
        parsed = urlsplit(endpoint)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or not parsed.path.endswith("/chat/completions")
                or not model or not key):
            raise ValueError
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(material, ensure_ascii=False, separators=(",", ":"))},
        ]
        request_body = {"model": model, "messages": messages, "temperature": 0, "max_tokens": 2048,
                        "stream": False, "chat_template_kwargs": {"enable_thinking": False}}
        timeout = float(_GENERATION_BUDGET_SECONDS)
        deadline = _ISSUANCE_DEADLINE.get()
        if deadline is not None:
            timeout = min(timeout, deadline - asyncio.get_running_loop().time())
            if timeout <= _MODEL_REPLY_MARGIN_SECONDS:
                raise TimeoutError
            # The GPU can be busy with a Map phase. Do not let a stage keep
            # its place in the model queue after its issuance window passes.
            request_body["deadline_seconds"] = timeout - _MODEL_REPLY_MARGIN_SECONDS
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(follow_redirects=False,
                    timeout=httpx.Timeout(timeout, connect=min(5.0, timeout))) as client:
                from health_consent_guard import require_consent
                await require_consent()
                async with client.stream("POST", endpoint, headers={"Authorization": "Bearer " + key},
                                         json=request_body) as response:
                    response.raise_for_status()
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > 32768:
                            raise ValueError
        result = json.loads(body)
        if result["model"] != model or len(result["choices"]) != 1:
            raise ValueError
        choice = result["choices"][0]
        message = choice["message"]
        if (choice["finish_reason"] != "stop" or message["role"] != "assistant"
                or message.get("tool_calls") or message.get("function_call") or message.get("reasoning_content")
                or not isinstance(message["content"], str)):
            raise ValueError
        return message["content"]
    except (httpx.HTTPError, TimeoutError, TypeError, ValueError, KeyError, IndexError, AttributeError):
        raise HTTPException(503, "deep_insight_question_unavailable") from None


async def _issue_state(owner: str, lane: Lane):
    state = _stored(_StoredState, await _rpc("deep_insight_state", {"p_user_id": owner}))
    if not state.can_use_theme:
        raise HTTPException(403, PAID_PLAN_REQUIRED)
    question = state.records if lane == "records" else state.theme
    next_available = state.theme_next_available_at if lane == "theme" else None
    if question is not None:
        return state, QuestionResult(status="existing", question=question, theme_next_available_at=next_available)
    if lane == "records" and not state.can_use_records:
        raise HTTPException(403, "deep_insight_records_locked")
    available = state.record_available_today if lane == "records" else state.theme_available_today
    return state, None if available else QuestionResult(status="daily_limit", theme_next_available_at=next_available)


def _release_question_lock_in_background(lease) -> None:
    # Issuance or withholding has already finished. Give the owner-bound
    # cleanup its own budget so it cannot turn that outcome into a timeout.
    async def release() -> None:
        try:
            async with asyncio.timeout(_LOCK_RELEASE_SECONDS):
                await release_lock(lock_key=lease.lock_key, owner_id=lease.owner_id)
        except Exception:
            logger.warning("DeepInsight generation lock cleanup incomplete")

    task = asyncio.create_task(release())
    _PENDING_LOCK_RELEASES.add(task)
    task.add_done_callback(_PENDING_LOCK_RELEASES.discard)


async def _issue_candidate(owner, command, material, prepared, sources, deadline, *, retained_candidate=None):
    if retained_candidate is None:
        token = _ISSUANCE_DEADLINE.set(deadline)
        try:
            run = await generate_question(prepared, sources, material=material, generate=_generate_candidate)
        finally:
            _ISSUANCE_DEADLINE.reset(token)
    else:
        run = QuestionRun(retained_candidate, "selected")
    if (command.lane == "theme" and run.candidate is not None
            and await _answered_other_theme_wording_repeat(owner, command.theme, run.candidate.text, deadline)):
        return QuestionRun(None, "rejected", rejection_stage="duplicate")
    return run


async def _issue_from_material(owner, command, day, guard, material, prepared, sources, deadline, *,
                               allow_theme_alternate, retained_candidate=None):
    # Foreground and background callers share each owner's daily lane slot.
    lock_key = build_lock_key(namespace="deep-insight", user_id=owner, report_type=command.lane,
                              period_start=day, period_end=f"{command.lane}-slot")
    async with asyncio.timeout_at(deadline):
        try:
            lease = await try_acquire_lock(lock_key=lock_key, ttl_seconds=120)
        except (HTTPException, httpx.HTTPError, RuntimeError, ValueError):
            raise HTTPException(503, "deep_insight_question_unavailable") from None
        if not lease.acquired:
            state, result = await _issue_state(owner, command.lane)
            if result is not None:
                return _Attempt(result.status, result)
            if command.lane == "theme" and state.day.isoformat() != day:
                return _Attempt("theme_day_changed_before_generation", QuestionResult(status="no_question"))
            raise HTTPException(503, "deep_insight_question_unavailable", headers={"Retry-After": "3"})

    release_in_background = False
    try:
        async with asyncio.timeout_at(deadline):
            state, result = await _issue_state(owner, command.lane)
            if result is not None:
                release_in_background = result.status == "existing"
                return _Attempt(result.status, result)
            if state.day.isoformat() != day:
                disposition = "theme_day_changed_before_generation" if command.lane == "theme" else "source_changed"
                return _Attempt(disposition, QuestionResult(status="no_question"))

            run = await _issue_candidate(owner, command, material, prepared, sources, deadline,
                                         retained_candidate=retained_candidate)
            if (allow_theme_alternate and command.lane == "theme" and run.candidate is None and run.rejection_stage == "duplicate"
                    and prepared["question_key"] is not None):
                # Another position can still ask for a different answer.
                # Keep the same slot, deadline and history for one other position.
                alternate, alternate_sources = prepare_question_material(material, lane="theme", theme=command.theme,
                    excluded_theme_keys=(prepared["question_key"],))
                if alternate["question_key"] is not None:
                    run = await _issue_candidate(owner, command, material, alternate, alternate_sources, deadline)
        candidate = run.candidate
        if candidate is None:
            release_in_background = True
            if command.lane == "theme":
                # Another device can acquire the next JST day's lock while
                # this attempt is still reviewing a candidate from yesterday.
                try:
                    async with asyncio.timeout_at(deadline):
                        _, current = await _issue_state(owner, command.lane)
                except (HTTPException, TimeoutError) as error:
                    if isinstance(error, HTTPException) and error.status_code != 503:
                        raise
                else:
                    if current is not None:
                        return _Attempt(current.status, current)
            return _Attempt(run.disposition, QuestionResult(status="no_question"),
                            rejection_stage=run.rejection_stage, plan_rejection_reason=run.plan_rejection_reason)

        try:
            async with asyncio.timeout_at(deadline):
                result = _stored(QuestionResult, await _rpc("deep_insight_issue_grounded", {
                    "p_user_id": owner, "p_day": day, "p_lane": command.lane, "p_theme": command.theme,
                    "p_question_text": candidate.text, "p_question_key": candidate.question_key,
                    "p_text_key": candidate.text_key, "p_material_guard": guard,
                    "p_grounding_receipt": candidate.receipt,
                }))
        except (HTTPException, TimeoutError) as error:
            if isinstance(error, HTTPException) and error.status_code != 503:
                raise
            # A committed write may lose its reply at the generation deadline.
            # Give the owner's slot one bounded read without reissuing the write.
            async with asyncio.timeout(_ISSUE_CONFIRMATION_SECONDS):
                _, confirmed = await _issue_state(owner, command.lane)
            if confirmed is None or confirmed.status != "existing":
                raise
            result = confirmed
        release_in_background = result.status in ("issued", "existing") and result.question is not None
        if result.status == "no_question":
            collision = None
            if allow_theme_alternate and command.lane == "theme" and prepared["question_key"] == candidate.question_key:
                collision = candidate.question_key, candidate.text_key
            return _Attempt("source_changed_or_duplicate", result, theme_collision_candidate=collision,
                            unsaved_theme_candidate=candidate if command.lane == "theme" else None)
        return _Attempt(result.status, result)
    finally:
        if release_in_background:
            _release_question_lock_in_background(lease)
        else:
            # A conflicting write may immediately retry under the same lock.
            await release_lock(lock_key=lease.lock_key, owner_id=lease.owner_id)


async def _candidate_context(owner, command):
    if command.lane == "theme":
        context = await _rpc("deep_insight_theme_candidate_context", {
            "p_user_id": owner, "p_theme": command.theme,
        })
    else:
        context = await _rpc("deep_insight_candidate_context", {"p_user_id": owner})
    try:
        guard, material = context["guard"], context["material"]
        if not isinstance(guard, str) or not guard:
            raise ValueError
        return guard, material
    except (ValueError, KeyError, TypeError):
        raise HTTPException(503, "deep_insight_storage_unavailable") from None


async def _try_issue(owner, command, day, guard, material, deadline, *, excluded_theme_key=None,
                     retained_candidate=None):
    prepared, sources = None, ()
    if retained_candidate is None:
        selection = {} if excluded_theme_key is None else {"excluded_theme_keys": (excluded_theme_key,)}
        try:
            prepared, sources = prepare_question_material(material, lane=command.lane, theme=command.theme, **selection)
        except (ValueError, KeyError, TypeError):
            raise HTTPException(503, "deep_insight_storage_unavailable") from None
        if command.lane == "records" and not sources:
            return _Attempt("no_material", QuestionResult(status="no_question"))
        if excluded_theme_key is not None and prepared["question_key"] is None:
            return _Attempt("rejected", QuestionResult(status="no_question"), rejection_stage="duplicate")

    scope = guard + ":" + (command.theme or "")
    if excluded_theme_key is not None:
        scope += ":" + excluded_theme_key
    cache_key = build_lock_key(namespace="deep-insight-v2", user_id=owner, report_type=command.lane,
                               period_start=day, period_end=scope)

    async def attempt():
        try:
            async with asyncio.timeout_at(deadline + _ISSUE_CONFIRMATION_SECONDS):
                return await _issue_from_material(owner, command, day, guard, material, prepared, sources, deadline,
                    allow_theme_alternate=excluded_theme_key is None and retained_candidate is None,
                    retained_candidate=retained_candidate)
        except TimeoutError:
            return _Attempt("unavailable", error=(503, "deep_insight_question_unavailable", None))
        except HTTPException as exc:
            return _Attempt("unavailable", error=(exc.status_code, exc.detail, exc.headers))

    # A caller timing out must not cancel a shared microcache result. The
    # producer has the same bounded generation and confirmation budget.
    return await asyncio.shield(get_or_compute(cache_key, 0, attempt,
        ttl_resolver=lambda row: _NO_MERIT_CACHE_SECONDS if row.disposition == "no_merit" else 0))


def _map_source_matches(material, expected_version):
    if expected_version is None:
        return True
    reference = material.get("map") if isinstance(material, dict) else None
    return isinstance(reference, dict) and reference.get("source_version") == expected_version


async def _answered_other_theme_wording_repeat(owner, theme, question, deadline):
    aliases = theme_question_aliases(question)
    if aliases is None:
        return False
    scope, text_keys = aliases
    try:
        async with asyncio.timeout_at(deadline), asyncio.timeout(_STORAGE_RPC_SECONDS):
            response = await sb_get("/rest/v1/deep_insight_questions", params={
                "select": "question_text", "user_id": f"eq.{owner}", "lane": "eq.theme", "theme": f"neq.{theme}",
                "answered_at": "not.is.null", "text_key": "in.(" + ",".join(text_keys) + ")", "limit": str(len(text_keys)),
            }, timeout=_STORAGE_RPC_SECONDS, read_retry_count=0)
            if response.status_code != 200:
                return False
            rows = response.json()
            if not isinstance(rows, list) or len(rows) > len(text_keys):
                return False
            # The historical key strips quote punctuation. Check the literal
            # wording before treating a quoted expression as the same scope.
            return any(older[0] == scope for row in rows if isinstance(row, dict)
                and isinstance(text := row.get("question_text"), str) and (older := theme_question_aliases(text)) is not None)
    except (httpx.HTTPError, TimeoutError, ValueError, TypeError, RuntimeError):
        return False


async def _confirmed_question_text_collision(owner, text_key, deadline):
    """Check the storage uniqueness boundary without loading another theme's text."""
    try:
        async with asyncio.timeout_at(deadline), asyncio.timeout(_STORAGE_RPC_SECONDS):
            response = await sb_get("/rest/v1/deep_insight_questions", params={
                "select": "id", "user_id": f"eq.{owner}", "text_key": f"eq.{text_key}", "limit": "1",
            }, timeout=_STORAGE_RPC_SECONDS, read_retry_count=0)
            if response.status_code != 200:
                return False
            rows = response.json()
            return isinstance(rows, list) and len(rows) == 1 and UUID(rows[0]["id"]).int != 0
    except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        return False


async def _issue_question(owner, command, deadline, *, expected_map_version=None):
    state, previous = await _issue_state(owner, command.lane)
    if previous is not None:
        return _Attempt(previous.status, previous)

    day = state.day.isoformat()
    guard, material = await _candidate_context(owner, command)
    if not _map_source_matches(material, expected_map_version):
        return _Attempt("stale_map", QuestionResult(status="no_question"))
    outcome = await _try_issue(owner, command, day, guard, material, deadline)
    rollover_before_generation = outcome.disposition == "theme_day_changed_before_generation"
    if outcome.disposition != "source_changed_or_duplicate" and not rollover_before_generation:
        return outcome

    # Re-read eligibility and the lane's material after a conflicting write
    # or an observed change in the theme generation slot at midnight.
    refreshed_state, previous = await _issue_state(owner, command.lane)
    if previous is not None:
        return _Attempt(previous.status, previous)
    day_changed = refreshed_state.day != state.day
    if day_changed and not rollover_before_generation and outcome.unsaved_theme_candidate is None:
        return _Attempt("source_changed", outcome.result)

    refreshed_guard, refreshed_material = await _candidate_context(owner, command)
    if not _map_source_matches(refreshed_material, expected_map_version):
        return _Attempt("stale_map", QuestionResult(status="no_question"))
    if rollover_before_generation:
        return await _try_issue(owner, command, refreshed_state.day.isoformat(), refreshed_guard, refreshed_material, deadline)
    if day_changed:
        # The old write explicitly reported no question. Keep the answerable
        # wording if its theme history is unchanged, using the new owner's slot.
        if refreshed_guard != guard:
            return _Attempt("source_changed", outcome.result)
        return await _try_issue(owner, command, refreshed_state.day.isoformat(), refreshed_guard, refreshed_material, deadline,
            retained_candidate=outcome.unsaved_theme_candidate)
    if refreshed_guard == guard:
        if outcome.theme_collision_candidate is None:
            return outcome
        tried_key, text_key = outcome.theme_collision_candidate
        if not await _confirmed_question_text_collision(owner, text_key, deadline):
            return outcome
        return await _try_issue(owner, command, day, refreshed_guard, refreshed_material, deadline,
            excluded_theme_key=tried_key)
    return await _try_issue(owner, command, day, refreshed_guard, refreshed_material, deadline)


async def _issue_with_deadline(owner, command, *, expected_map_version=None):
    deadline = asyncio.get_running_loop().time() + _GENERATION_BUDGET_SECONDS
    try:
        async with asyncio.timeout_at(deadline + _ISSUE_CONFIRMATION_SECONDS):
            return await _issue_question(owner, command, deadline, expected_map_version=expected_map_version)
    except TimeoutError:
        return _Attempt("unavailable", error=(503, "deep_insight_question_unavailable", None))


async def assess_deep_insight_records(owner, source_guard):
    """Run the same issuance policy after a current map became available."""
    expected_version = sha256(source_guard.encode()).hexdigest()
    try:
        outcome = await _issue_with_deadline(owner, QuestionCommand(lane="records"),
                                             expected_map_version=expected_version)
        if outcome.error is not None:
            raise HTTPException(*outcome.error)
    except HTTPException as exc:
        if exc.status_code == 403 and exc.detail in {PAID_PLAN_REQUIRED, "deep_insight_records_locked"}:
            return "records_locked"
        raise RuntimeError("deep_insight_record_assessment_unavailable") from None
    return outcome.disposition


async def _attach_piece_source_inputs(app: FastAPI, owner: str, questions: list[HistoryQuestion]) -> None:
    if not piece_feature_flags_for_app(app)["piece_v2_preview_enabled"]:
        return
    answered_records = [question for question in questions if question.lane == "records"
                        and question.answer_text is not None and question.answered_at is not None]
    if not answered_records:
        return
    try:
        async with asyncio.timeout(_PIECE_SOURCE_LOOKUP_SECONDS):
            links = await _rpc("deep_insight_piece_history_links", {
                "p_owner": owner, "p_question_ids": [str(question.id) for question in answered_records],
            })
    except (HTTPException, TimeoutError):
        # Return the saved questions and answers when links are unavailable.
        return
    from piece_v2_source_adapter import eligible_deep_insight_history_source

    for question in answered_records:
        try:
            input_id = UUID(eligible_deep_insight_history_source(
                owner, str(question.id), question.answer_text, question.answered_at.isoformat(),
                links.get(str(question.id)),
            ))
        except (ValueError, TypeError, AttributeError):
            continue
        if input_id.int != 0:
            question.piece_source_input_id = input_id


async def _read_question(owner: str, question_id: UUID) -> HistoryQuestion:
    return _stored(HistoryQuestion, await _rpc("deep_insight_question_by_id", {
        "p_user_id": owner, "p_question_id": str(question_id),
    }))


def _history_cursor(owner: str, position: _HistoryPosition | None) -> str | None:
    if position is None:
        return None
    encoded = _HistoryCursor(owner=UUID(owner), position=position).model_dump_json().encode()
    return urlsafe_b64encode(encoded).decode().rstrip("=")


def _history_position(owner: str, cursor: str | None) -> _HistoryPosition | None:
    if cursor is None:
        return None
    try:
        raw = b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        decoded = _HistoryCursor.model_validate_json(raw)
        if str(decoded.owner) != owner:
            raise ValueError
        return decoded.position
    except ValueError:
        raise HTTPException(422, "deep_insight_history_cursor_invalid") from None


async def _edit_answer(owner: str, command: AnswerCommand, expected: int) -> HistoryQuestion:
    from health_consent_guard import (
        ConsentRequired,
        ConsentUnavailable,
        require_bound_consent,
    )

    try:
        receipt = await require_bound_consent(owner)
    except ConsentRequired:
        raise HTTPException(403, "health_consent_required") from None
    except ConsentUnavailable:
        raise HTTPException(503, "deep_insight_storage_unavailable") from None
    payload = {
        "p_user_id": owner, "p_question_id": str(command.question_id), "p_answer_text": command.answer_text,
        "p_expected_revision": expected, "p_consent_version": receipt["version"],
        "p_consent_revision": receipt["revision"],
    }
    try:
        result = await _rpc("deep_insight_edit_answer_and_refresh", payload)
    except HTTPException as error:
        if error.status_code != 503:
            raise
        # Recheck consent, plan and revision in the same transaction on a lost
        # response. The identical edit is a no-op and never submits a second job.
        result = await _rpc("deep_insight_edit_answer_and_refresh", payload)
    question = _stored(AnswerResult, result).question
    if (question.id != command.question_id or question.answered_at is None or
            question.answer_text != command.answer_text or question.answer_revision not in (expected, expected + 1)):
        raise HTTPException(503, "deep_insight_storage_unavailable")
    return question


def register_deep_insight_routes(app: FastAPI) -> None:
    router = APIRouter(prefix="/deep-insight")

    @router.get("", response_model=DeepInsightState)
    async def read_deep_insight(response: Response, request: Request, owner: str = Depends(_owner)):
        response.headers["Cache-Control"] = "no-store"
        state = _stored(_StoredState, await _rpc("deep_insight_state", {"p_user_id": owner}))
        if state.can_use_theme:
            state.history_next_cursor = _history_cursor(owner, state.history_next_position)
        if state.can_use_records:
            await _attach_piece_source_inputs(request.app, owner, state.history)
        return state

    @router.get("/history", response_model=HistoryPage)
    async def read_deep_insight_history(response: Response, request: Request, owner: str = Depends(_owner),
                                        limit: int = Query(default=30, ge=1, le=40),
                                        cursor: str | None = Query(default=None, max_length=512, pattern=r"^[A-Za-z0-9_-]+$")):
        response.headers["Cache-Control"] = "no-store"
        after = _history_position(owner, cursor)
        payload = {"p_user_id": owner, "p_limit": limit}
        if after is not None:
            payload.update({f"p_after_{key}": value for key, value in after.model_dump(mode="json").items()})
        page = _stored(_StoredHistoryPage, await _rpc("deep_insight_history_page", payload))
        if page.can_use_records:
            await _attach_piece_source_inputs(request.app, owner, page.items)
        return HistoryPage(items=page.items, next_cursor=_history_cursor(owner, page.next_position))

    @router.get("/questions/{question_id}", response_model=HistoryQuestion)
    async def read_deep_insight_question(question_id: UUID, response: Response, request: Request,
                                         owner: str = Depends(_owner)):
        response.headers["Cache-Control"] = "no-store"
        question = await _read_question(owner, question_id)
        await _attach_piece_source_inputs(request.app, owner, [question])
        return question

    @router.patch("/theme-notification", response_model=ThemeNotification)
    async def update_deep_insight_theme_notification(command: ThemeNotification, response: Response,
                                                     owner: str = Depends(_owner)):
        response.headers["Cache-Control"] = "no-store"
        saved = await _rpc("deep_insight_theme_notification_write", {
            "p_user_id": owner, "p_enabled": command.enabled,
        })
        return _stored(ThemeNotification, saved)

    @router.post("/questions", response_model=QuestionResult)
    async def issue_deep_insight_question(command: QuestionCommand, response: Response, owner: str = Depends(_owner)):
        response.headers["Cache-Control"] = "no-store"
        outcome = await _issue_with_deadline(owner, command)
        if outcome.plan_rejection_reason is not None:
            logger.info("DeepInsight generation %s %s stage=%s reason=%s", command.lane,
                        outcome.disposition, outcome.rejection_stage, outcome.plan_rejection_reason)
        elif outcome.rejection_stage is None:
            logger.info("DeepInsight generation %s %s", command.lane, outcome.disposition)
        else:
            logger.info("DeepInsight generation %s %s stage=%s",
                        command.lane, outcome.disposition, outcome.rejection_stage)
        if outcome.error is not None:
            raise HTTPException(*outcome.error)
        return outcome.result

    @router.post("/answers", response_model=AnswerResult)
    async def answer_deep_insight_question(command: AnswerCommand, request: Request, response: Response,
                                            owner: str = Depends(_owner)):
        from analysis_cumulative_service import _map_refresh_queue_enabled

        response.headers["Cache-Control"] = "no-store"
        if command.expected_answer_revision is not None:
            if not _map_refresh_queue_enabled():
                raise HTTPException(503, "deep_insight_refresh_unavailable")
            question = await _edit_answer(owner, command, command.expected_answer_revision)
            await _attach_piece_source_inputs(request.app, owner, [question])
            return AnswerResult(question=question)
        # The RPC rechecks the paid plan under a profile lock before saving and queueing.
        try:
            saved = _stored(_StoredAnswer, await _rpc("deep_insight_answer_and_refresh", {
                "p_user_id": owner, "p_question_id": str(command.question_id), "p_answer_text": command.answer_text,
                "p_enqueue_map": _map_refresh_queue_enabled(),
            }))
            question = saved.question
        except HTTPException as error:
            if error.status_code != 503:
                raise
            # The answer and map refresh can commit before the reply is lost.
            question = await _read_question(owner, command.question_id)
            if (question.id != command.question_id or question.answered_at is None
                    or question.answer_text != command.answer_text):
                raise
        await _attach_piece_source_inputs(request.app, owner, [question])
        return AnswerResult(question=question)

    app.include_router(router)
