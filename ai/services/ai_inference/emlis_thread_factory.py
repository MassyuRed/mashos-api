"""Shared normal-application owner; private provider settings stay server-side."""
from __future__ import annotations

import asyncio
import os

from emlis_thread_service import Q3_PROFILE
from emlis_thread_config import observation_reply_provider_settings
from kokoro_weather_service import build_emlis_kokoro_comparison
from cocolon_meaning_experience_engine.natural_reply import PROFILE, SelfHostedNaturalReplySource

_initial_tasks = {}


def application_thread_service():
    from emlis_thread_service import EmlisThreadService
    profile = os.environ.get("EMLIS_AI_RESPONSE_PROFILE", "").strip()
    if not profile:
        return EmlisThreadService(runtime_profile=Q3_PROFILE, enforce_application_policy=True,
                                  paid_question_policy=True)
    source = None
    if profile:
        if profile != PROFILE:
            raise ValueError("unsupported_emlis_response_profile")
        settings = observation_reply_provider_settings()
        try:
            source = SelfHostedNaturalReplySource(**settings)
        except ValueError:
            # Saved replies remain readable during provider configuration loss.
            # The profile remains selected, so a new write cannot fall back.
            source = None
    context_update_mode = os.getenv("COCOLON_EMLIS_CONTEXT_UPDATE")
    from emlis_ai_context_service import _resolve_display_name_for_user
    from emlis_watashi_map_context import read_emlis_watashi_map_context
    return EmlisThreadService(runtime_profile=Q3_PROFILE, enforce_application_policy=True,
                              paid_question_policy=True,
                              natural_reply_source=source, response_profile=profile or None,
                              recipient_display_name_source=_resolve_display_name_for_user,
                              natural_context_update_enabled=context_update_mode in {"true", "paid"},
                              natural_context_update_paid_only=context_update_mode == "paid",
                              kokoro_comparison_source=build_emlis_kokoro_comparison,
                              watashi_map_source=read_emlis_watashi_map_context,
                              concise_free_initial_reply=os.getenv("EMLIS_CONCISE_FREE_INITIAL_REPLY", "true") == "true",
                              initial_observation_follow_enabled=
                                  os.getenv("COCOLON_EMLIS_INITIAL_OBSERVATION_FOLLOW") == "true")


def schedule_initial_reply(owner, user_id, input_id):
    """Admission and generation share one retained task, outside submit's wait.

    Cross-process duplicate admission is still prevented by SQL CAS; the service
    persists CALL_STARTED before the one provider request. GET never schedules.
    """
    key = (user_id, input_id)
    if key in _initial_tasks:
        return
    task = asyncio.create_task(owner.start(user_id, input_id))
    _initial_tasks[key] = task

    def finished(result):
        if _initial_tasks.get(key) is result:
            del _initial_tasks[key]
        if not result.cancelled():
            # Failure is read through the persisted state. Consume without
            # logging exception text, input, keys, or a provider response.
            result.exception()
    task.add_done_callback(finished)
