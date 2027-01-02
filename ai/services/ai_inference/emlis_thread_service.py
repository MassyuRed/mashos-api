"""Persisted Emlis application: separate answer, meaning and body commits.

Q2 and Q3 saved profiles retain their source and round contracts. GET never
evaluates an answer or starts work. Application policy is checked at admission
and before each write; pausing preserves the reader and saved corrections.
"""
from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass, is_dataclass, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
from uuid import uuid4

import httpx
from fastapi import HTTPException

from emlis_ai_current_input_bundle import build_emlis_current_input_bundle
from emlis_ai_user_address_service import display_name_call, repair_emlis_reply_address
from cocolon_meaning_experience_engine.emotion_observation import STRENGTH_SCORE
from publish_governance import history_material_window_utc, parse_iso_utc, timestamp_in_history_material_window
from cocolon_meaning_experience_engine import MeaningExperienceEngine
from cocolon_meaning_experience_engine.contracts import GenerationRequest, EngineStatus, ExecutionMode
from cocolon_meaning_experience_engine.source_kernel import freeze_text_source
from cocolon_meaning_experience_engine.emlis_thread_source import admit_emlis_thread, identity
from cocolon_meaning_experience_engine.natural_reply import (
    ACTIVE_MEANING_PROFILE, ARTIFACT_SCHEMA, BOUND_ANSWER_FOLLOW_CONTEXT_VERSION,
    JOY_BENEFACTIVE_ACTION, OTHER_JOY_SPEAKER,
)
from cocolon_meaning_experience_engine.emlis_thread_contracts import (
    EmlisThreadInputV1, EmlisQuestionControlV1, EmlisClarificationV1,
    EmlisQuestionDecisionV1, SupplementalAnswerSource, InterpretationCorrectionSource, SEMANTIC_SCHEMA,
    DIRECT_FEELING_CORRECTION_POLICY,
)
from cocolon_meaning_experience_engine.self_appraisal import (
    SCHEMA as SELF_APPRAISAL_SCHEMA, receive_self_appraisal,
)
from emlis_thread_store import EmlisThreadStore, ThreadStoreError
from emlis_thread_config import APPLICATION_EXECUTION_MODE, MAX_ANSWER_CHARS, writes_enabled
from user_text import has_user_text
from health_consent_guard import withdrawal_limited

ATTEMPT_SECONDS = 30
DTO_SCHEMA = "cocolon.emlis_thread.application.v1"
RUNTIME_PROFILE = "q2.free.one_round.v1"
Q3_PROFILE = "q3.plan.sequential.v1"
NATURAL_REPLY_PROFILE = "natural_reply.v1"
NATURAL_QUESTION_POLICY = "native_bound_question.v1"
_KOKORO_REPLY_TIERS = {'plus', 'premium'}
_KOKORO_READ_TIMEOUT = 0.75
_WATASHI_MAP_READ_TIMEOUT = 2.0
_KOKORO_STRENGTH_COMPARISON_VERSION = 'emlis.kokoro.comparison.v2'
_KOKORO_MIXED_STRENGTH_COMPARISON_VERSION = 'emlis.kokoro.comparison.v3'
_KOKORO_NEW_SELECTION_STRENGTH_VERSION = 'emlis.kokoro.comparison.v6'
_KOKORO_COMBINED_STRENGTH_COMPARISON_VERSION = 'emlis.kokoro.comparison.v7'
_KOKORO_PREVIOUS_DAY_STRENGTH_VERSION = 'emlis.kokoro.comparison.v8'
_KOKORO_DISTINCT_PREVIOUS_DAY_STRENGTH_VERSION = 'emlis.kokoro.comparison.v9'
_APPLICATION_QUESTION_LIMITS = {"free": 0, "plus": 1, "premium": 3}


@dataclass(frozen=True)
class _ObservationScope:
    """Select extensions only after source admission. Never grant new access on replay."""
    tier: str

    @classmethod
    def admitted(cls, snapshot):
        started = snapshot['thread']['data'].get('started_tier')
        return cls(started if started == snapshot['tier'] and started in _APPLICATION_QUESTION_LIMITS else '')

    @property
    def paid(self):
        return self.tier in _KOKORO_REPLY_TIERS

    @property
    def premium(self):
        return self.tier == 'premium'


def question_limit(t, tier, *, application=False):
    started = t.get("started_question_limit", 1)
    data = t.get("data", {})
    if application:
        return min(started, _APPLICATION_QUESTION_LIMITS.get(data.get("started_tier", tier), 0),
                   _APPLICATION_QUESTION_LIMITS.get(tier, 0))
    if (data.get("runtime_profile") == Q3_PROFILE
            and data.get("response_profile") == NATURAL_REPLY_PROFILE
            and data.get("natural_question_policy") == NATURAL_QUESTION_POLICY):
        return min(started, 3)
    return min(started, 3 if tier == "premium" else 1)
RETRYABLE_FAILURES = {"storage_temporarily_unavailable", "worker_interrupted"}


def _json(value):
    def encode(obj):
        if is_dataclass(obj):
            return asdict(obj)
        if isinstance(obj, Enum):
            return obj.value
        if isinstance(obj, bytes):
            return {"encoding": "base64", "value": base64.b64encode(obj).decode("ascii")}
        raise TypeError("unsupported_private_artifact_type")
    return json.loads(json.dumps(value, default=encode, ensure_ascii=False))


def _now(snapshot):
    return parse_iso_utc(snapshot["now"])


def _event(kind, payload, thread, *, key=None, question_id=None, event_id=None):
    return {"id": event_id or str(uuid4()), "kind": kind,
        "round_index": thread.get("issued_count", 0) + (1 if kind == "QUESTION" else 0),
        "question_id": question_id, "operation_id": thread.get("active_operation_id"),
        "attempt_id": thread.get("active_attempt_id"), "idempotency_key": key, "payload": _json(payload)}


def _find(snapshot, event_id):
    return next((e for e in snapshot["events"] if e["id"] == event_id), None)


def _corrections(snapshot):
    return tuple(InterpretationCorrectionSource(**e["payload"]["source"])
        for e in snapshot["events"] if e["kind"] == "OPERATION"
        and e["payload"].get("stage") == "INTERPRETATION_CORRECTION")


def _direct_feeling_correction_ids(snapshot):
    return tuple(e['id'] for e in snapshot['events'] if e['kind'] == 'OPERATION'
        and e['payload'].get('stage') == 'INTERPRETATION_CORRECTION'
        and e['payload'].get('analysis_correction_policy') == DIRECT_FEELING_CORRECTION_POLICY)


def _needs_correction_detail(text):
    import re
    value = re.sub(r"[\s。．.!！?？、,]+", "", text)
    return value in {"違う", "違います", "そうではありません", "そうじゃない",
                     "なんか違う", "わからない", "分からない"}


def _request(snapshot, *, checkpoint_ref=None, include_context=True, analysis_source_only=False):
    t, original = snapshot["thread"], dict(snapshot["original"])
    # DB optional text is nullable; the source kernel requires text leaves.
    # Adapt only this generation copy. Preserve the raw snapshot for storage CAS.
    for field in ("memo", "memo_action"):
        if field in original and original[field] is None:
            original[field] = ""
    original["created_at"] = parse_iso_utc(original["created_at"]).isoformat()
    semantic_profile = t["data"].get("semantic_profile")
    if semantic_profile is not None:
        from cocolon_meaning_experience_engine.emlis_semantic_admission import PROFILE, PROFILE_V2, MODEL_PROFILE
        if semantic_profile not in {PROFILE, PROFILE_V2, MODEL_PROFILE} or (not include_context and not analysis_source_only) or t["data"].get("execution_mode") != ExecutionMode.OFFLINE_CANDIDATE.value:
            raise ValueError("semantic_profile_or_history_not_supported")
    req = GenerationRequest("emlis-" + t["id"], build_emlis_current_input_bundle(original), original["id"],
                            execution_mode=ExecutionMode.OFFLINE_CANDIDATE.value if semantic_profile else APPLICATION_EXECUTION_MODE)
    ref = freeze_text_source(req).envelope.envelope_id
    if t["data"].get("original_source_ref", ref) != ref:
        raise ValueError("original_source_changed")
    question_events = [e for e in snapshot["events"] if e["kind"] == "QUESTION"]
    question, asked, questions = None, (), []
    for question_event in question_events:
        q = dict(question_event["payload"])
        d = dict(q.pop("decision"))
        for field in ("supporting_evidence_refs", "affected_meaning_refs", "affected_reception_refs", "asked_target_refs"):
            d[field] = tuple(d[field])
        question = EmlisClarificationV1(decision=EmlisQuestionDecisionV1(**d), **q)
        questions.append(question)
        asked = (*asked, question.decision.target_ref)
    answers = tuple(SupplementalAnswerSource(**e["payload"]["source"])
                    for e in snapshot["events"] if e["kind"] == "ANSWER")
    q3 = t["data"]["runtime_profile"] == Q3_PROFILE
    control = EmlisQuestionControlV1(question, asked, t["issued_count"],
        issued_questions=tuple(questions) if q3 else (), question_limit=question_limit(t, snapshot["tier"]))
    history = []
    if q3 and include_context:
        from cocolon_meaning_experience_engine.emlis_thread_history import OwnedHistorySourceV1
        rows = {tuple(h["guard"]):h for h in snapshot.get("context", {}).get("history", [])}
        for guard in t["data"].get("context_guards", []):
            h = rows.get(tuple(guard))
            if h is None:
                raise ValueError("history_source_changed")
            ht = h["thread"] or {"id":"history-"+h["original"]["id"], "issued_count":0,
                "data":{"runtime_profile":Q3_PROFILE}, "started_question_limit":1}
            past = _request({"thread":ht,"original":h["original"],"events":h["events"],"tier":"free"}, include_context=False)
            history.append(OwnedHistorySourceV1(past, h["original"]["created_at"], tuple(guard)))
    rejected = tuple(sorted(f["frame_key"] for f in snapshot.get("context", {}).get("feedback", [])
                            if f["status"] == "REJECTED")) if q3 else ()
    from cocolon_meaning_experience_engine.emlis_thread_history import FrameFeedbackSourceV1
    feedback_sources = tuple(FrameFeedbackSourceV1(**{k:f[k] for k in ("frame_key","frame_ref","source_emotion_id","status","correction_text","version","updated_at")},
        target_context_json=_saved_frame_target(snapshot, f) if t['data'].get('response_profile') == NATURAL_REPLY_PROFILE else None)
        for f in snapshot.get("context",{}).get("feedback",[])) if q3 and include_context else ()
    return replace(req, emlis_thread=EmlisThreadInputV1(t["id"], ref, answers=answers,
        current_round=len(answers), question_control_context=control, admitted_history=tuple(history),
        rejected_frame_keys=rejected, frame_feedback_sources=feedback_sources,
        capability_snapshot="Q3_" + snapshot["tier"].upper() if q3 else "FREE_Q1",
        prepared_meaning_checkpoint_ref=checkpoint_ref,
        interpretation_corrections=_corrections(snapshot),
        direct_feeling_correction_ids=_direct_feeling_correction_ids(snapshot)))


def _saved_frame_target(snapshot, feedback):
    """Use exact saved commands; cross-thread commands need frozen dependencies."""
    matches = []
    events = list(snapshot['events'])
    if 'frame_target_dependencies' in snapshot['thread']['data']:
        targets = feedback.get('target_operations', [])
        if len(targets) > 1:
            return None
        events.extend(targets)
    seen = {}
    for event in events:
        if event['id'] in seen:
            if seen[event['id']] != event['payload']:
                return None
            continue
        seen[event['id']] = event['payload']
        payload = event['payload']
        saved = payload.get('frame_feedback_target')
        if (event['kind'] != 'OPERATION' or type(saved) is not dict
                or payload.get('status') != 'FRAME_' + feedback['status']
                or payload.get('request_fingerprint') != identity('frame-feedback-request',
                    feedback['frame_ref'], feedback['status'], feedback['correction_text'])):
            continue
        if (saved.get('feedback_version') == feedback['version']
                and saved.get('frame_key') == feedback['frame_key']
                and saved.get('frame_ref') == feedback['frame_ref']
                and saved.get('input_id') == feedback['source_emotion_id']):
            matches.append(saved)
    return json.dumps(matches[0], ensure_ascii=False, sort_keys=True) if len(matches) == 1 else None


def _check(snapshot, *, viewing_history=False):
    t = snapshot.get("thread")
    if not viewing_history and not _in_material_window(snapshot, snapshot['original']):
        raise ThreadStoreError("thread_unavailable", 404)
    if t and (t["source_snapshot"] != snapshot["original"] or t["data"]["runtime_profile"] not in {RUNTIME_PROFILE, Q3_PROFILE}):
        raise ThreadStoreError("thread_source_or_contract_changed", 409)
    return t


def _in_material_window(snapshot, original):
    return timestamp_in_history_material_window(original['created_at'], snapshot['tier'], _now(snapshot))


def _context_current(snapshot, guards=None):
    t = snapshot.get("thread")
    if not t or t["data"].get("runtime_profile") != Q3_PROFILE:
        return True
    guards = guards if guards is not None else t["data"].get("context_guards", [])
    limit = 6 if snapshot["tier"] == "premium" else 3 if snapshot["tier"] == "plus" else 0
    live = {tuple(h["guard"]) for h in snapshot.get("context", {}).get("history", [])}
    return len(guards) <= limit and all(tuple(g) in live for g in guards)


def _saved_context_dependencies_current(snapshot):
    t = snapshot.get("thread")
    if not t or t["data"].get("runtime_profile") != Q3_PROFILE:
        return True
    feedback = [[f["frame_key"], f["version"]] for f in snapshot.get("context", {}).get("feedback", [])]
    targets_current = ('frame_target_dependencies' not in t['data'] or
        t['data']['frame_target_dependencies'] == snapshot.get('context', {}).get('frame_target_dependencies', []))
    return (targets_current and _context_current(snapshot)
            and t["data"].get("context_feedback",[]) == feedback)


def _generation_current(snapshot):
    t = snapshot.get("thread")
    if not t or t["data"].get("runtime_profile") != Q3_PROFILE:
        return True
    return (_saved_context_dependencies_current(snapshot)
            and t["data"].get("evaluated_tier", snapshot["tier"]) == snapshot["tier"])


def _retryable_received_scene_answer(snapshot):
    """Recognize an old first-answer binding failure before any reply acquisition."""
    from cocolon_meaning_experience_engine.emlis_question import original_meaning_plan, question_candidate
    from cocolon_meaning_experience_engine.emlis_question_wording import legacy_question_prompt

    t = snapshot['thread']
    data = t['data']
    if (t['issued_count'] != 1 or not t.get('latest_answer_event_id')
            or t.get('current_meaning_event_id') or t.get('active_attempt_id')
            or data.get('answer_assessment') != 'PENDING'
            or data.get('natural_question_policy') != NATURAL_QUESTION_POLICY
            or data.get('started_tier') != snapshot['tier'] or snapshot['tier'] not in _KOKORO_REPLY_TIERS
            or not _generation_current(snapshot)):
        return False
    # No retry was attempted and no model call began after the answer. The
    # generic historical failure code alone cannot establish either fact.
    events = snapshot['events']
    if len(events) < 3 or events[-3]['id'] != t['latest_answer_event_id']:
        return False
    answer, operation, failed = events[-3:]
    if (answer['kind'] != 'ANSWER' or operation['kind'] != 'OPERATION'
            or operation['payload'].get('stage') != 'ANSWER' or operation['payload'].get('status') != 'RUNNING'
            or failed['kind'] != 'OPERATION' or failed['payload'].get('status') != 'RESPONSE_FAILED'):
        return False
    try:
        request = _request(snapshot)
        received = admit_emlis_thread(request)
        issued = received.control.question_control_context.pending_question
        if (len(received.answers) != 1 or received.source_prefix_ref != t['source_prefix_ref']
                or not issued or issued.question_id != answer['question_id']
                or issued.decision.target_kind != 'PERSONAL_RECEIVED_MEANING'):
            return False
        # Read only the original scenes to verify how the saved question was
        # selected. The existing retry action processes the saved answer.
        opening = replace(received, answers=(), control=replace(received.control, answers=(), current_round=0,
            question_control_context=EmlisQuestionControlV1(question_limit=t['started_question_limit'])))
        plan = original_meaning_plan(opening)
        _, selected = question_candidate(opening, plan, parent_request_id=request.request_id)
        _, first_without_reasons = question_candidate(opening, plan, parent_request_id=request.request_id,
                                                      respect_control=False)
        def matches_issued(candidate):
            # Only the exact earlier rendering of this question is accepted.
            return candidate is not None and (candidate == issued or
                replace(candidate, prompt_private=legacy_question_prompt(candidate.prompt_private)) == issued)
        return matches_issued(selected) and first_without_reasons is not None and not matches_issued(first_without_reasons)
    except (ValueError, KeyError, TypeError):
        return False


def _context_ref(snapshot, *, tier=None):
    base = identity("context", snapshot["tier"] if tier is None else tier,
                    snapshot["thread"]["data"].get("context_guards", []),
                    snapshot["thread"]["data"].get("context_feedback", []))
    targets = snapshot['thread']['data'].get('frame_target_dependencies', [])
    return identity('context-frame-targets', base, [':'.join(map(str, row)) for row in targets]) if targets else base


def _observation_context_current(snapshot, payload):
    if payload.get('eius_guards'):
        live = snapshot.get('context', {}).get('eius_guards', [])
        if snapshot['tier'] not in _KOKORO_REPLY_TIERS or not all(g in live for g in payload['eius_guards']):
            return False
    # Only this saved observation was authored from the unchanged original
    # alone. A preceding paid acknowledgement can still depend on history.
    if payload.get('first_skip_current_only') is True:
        return True
    if payload.get('initial_original_only') is True:
        thread = snapshot['thread']
        data = thread['data']
        if (payload.get('stage') == 'INITIAL' and thread['state'] == 'COMPLETED'
                and snapshot['tier'] == data.get('started_tier') == data.get('evaluated_tier') == 'plus'
                and payload.get('source_prefix_ref') == thread['source_prefix_ref']
                and payload.get('context_ref') == _context_ref(snapshot)):
            # The saved body used only this unchanged original. The thread
            # still carries its broader source guards for write operations.
            return True
    return (_generation_current(snapshot) and _context_current(snapshot, payload.get('context_guards', []))
            and payload.get('context_ref') == _context_ref(snapshot))


def _verified_saved_tier(snapshot):
    """Authorize only the final saved event on an owner-checked history read."""
    access = snapshot.get('saved_reply_access')
    t = snapshot.get('thread')
    if not t or not isinstance(access, dict) or access.get('valid') is not True:
        return None
    data = t['data']
    tier = access.get('tier')
    if (tier not in ('free', 'plus', 'premium')
            or tier != data.get('evaluated_tier', data.get('started_tier'))
            or data.get('runtime_profile') != Q3_PROFILE or data.get('response_profile') != NATURAL_REPLY_PROFILE
            or t['state'] != 'COMPLETED' or data.get('failure_code') or t.get('active_attempt_id')
            or t.get('active_operation_id') or t['source_snapshot'] != snapshot['original']
            or data.get('body_state') not in {'FINAL', 'REFINED', 'PARTIALLY_REFINED', 'UNCHANGED', 'SAFETY'}):
        return None
    event = _find(snapshot, t.get('last_observation_event_id'))
    if not event or event['kind'] != 'OBSERVATION':
        return None
    p = event['payload']
    schema = SELF_APPRAISAL_SCHEMA if data['body_state'] == 'SAFETY' else ARTIFACT_SCHEMA
    if tier == snapshot['tier'] and not p.get('eius_guards'):
        return None
    if (p.get('artifact', {}).get('schema_version') == schema
            and p.get('source_prefix_ref') == t['source_prefix_ref']
            and p.get('context_guards') == data.get('context_guards', [])
            and p.get('context_ref') == _context_ref(snapshot, tier=tier)):
        return tier
    return None


def _saved_recipient(snapshot, observation):
    """The greeting belongs to the delivered reply, even after a profile change."""
    if not observation.get('operation_id'):
        return {}
    p = observation['payload']
    for event in reversed(snapshot['events']):
        if event['kind'] != 'OPERATION' or event.get('operation_id') != observation['operation_id']:
            continue
        receipt = event['payload']
        name = receipt.get('recipient_display_name_call')
        if (receipt.get('stage') == 'NATURAL_REPLY_RECEIVED'
                and receipt.get('source_prefix_ref') == p.get('source_prefix_ref')
                and receipt.get('context_ref') == p.get('context_ref')
                and receipt.get('reply', {}).get('text') == p.get('text')
                and isinstance(name, str) and name.endswith('さん') and name[:-2].strip()):
            return {'recipient_display_name_call': name}
    return {}


def archived_initial_observation(snapshot):
    """Locate the original-only Piece control after a plan change."""
    t = snapshot.get('thread')
    if not t:
        return None
    data = t['data']
    prior_tier = data.get('evaluated_tier')
    if (prior_tier not in ('free', 'plus', 'premium') or prior_tier == snapshot['tier']
            or data.get('runtime_profile') != Q3_PROFILE or data.get('response_profile') != NATURAL_REPLY_PROFILE
            or t['state'] != 'COMPLETED' or data.get('body_state') != 'FINAL' or t['issued_count'] != 0
            or t.get('active_attempt_id') or t.get('active_operation_id') or t.get('latest_answer_event_id')
            or t.get('current_meaning_event_id') or data.get('failure_code')):
        return None
    observation = _find(snapshot, t.get('last_observation_event_id'))
    if not observation or observation['kind'] != 'OBSERVATION' or observation['round_index'] != 0:
        return None
    payload = observation['payload']
    if (payload.get('eius_guards') or payload.get('stage') != 'INITIAL' or payload.get('source_prefix_ref') != t['source_prefix_ref']
            or payload.get('artifact', {}).get('schema_version') != ARTIFACT_SCHEMA
            or payload.get('context_guards') != data.get('context_guards', [])
            or payload.get('context_ref') != _context_ref(snapshot, tier=prior_tier)
            or any(event['kind'] in ('ANSWER', 'QUESTION') or (event['kind'] == 'OPERATION'
                and event['payload'].get('stage') == 'INTERPRETATION_CORRECTION') for event in snapshot['events'])):
        return None
    return observation


def _kokoro_period(comparison):
    if comparison.get('previous_day_id'):
        return '今回と同じ日の前の記録'
    return '同じ日の前の記録' if comparison['same_day'] else '前日の記録'


def _kokoro_paragraph(comparison, *, show_new_strength=False):
    period = _kokoro_period(comparison)
    previous, current = comparison['previous'], comparison['current']
    if set(previous) == set(current):
        shared = 'と'.join(current)
        return f'{period}にも{shared}を残していましたね。'
    previous_labels = 'と'.join(f'強い{label}' if strength == 'strong' else label
                               for label, strength in previous.items())
    current_labels = 'と'.join(
        f'強い{label}' if show_new_strength and label not in previous and strength == 'strong' else label
        for label, strength in current.items()
    )
    return f'{period}では{previous_labels}、今回は{current_labels}を選んでいましたね。'


def _kokoro_strength_paragraph(comparison):
    previous, current = comparison['previous'], comparison['current']
    if len(current) != 1 or previous.keys() != current.keys():
        return None
    label, = current
    previous_strength = STRENGTH_SCORE.get(previous[label])
    current_strength = STRENGTH_SCORE.get(current[label])
    if previous_strength is None or current_strength is None or previous_strength == current_strength:
        return None
    period = _kokoro_period(comparison)
    direction = '強く' if current_strength > previous_strength else '弱く'
    return f'{period}にも{label}があり、今回はそのときより{direction}記録していましたね。'


def _answered_feeling_comparison(original, text, comparison):
    """Keep the graph optional. Its earlier entry may refer to another event."""
    if comparison.get('version') != _KOKORO_STRENGTH_COMPARISON_VERSION or comparison.get('previous_day_id'):
        return None
    labels = original.get('emotions') or []
    if len(labels) != 1 or 'そのときより' in text or '前日' in text or '先に書いたとき' in text:
        return None
    label = labels[0]
    feeling = {'喜び': 'うれしい気持ち', '不安': '不安', '怒り': '怒り', '悲しみ': '悲しみ', '平穏': '穏やかな気持ち'}.get(label)
    if not feeling:
        return None
    for day, earlier in (('同じ日の前の記録', 'この日、先に書いたとき'), ('前日の記録', '前日')):
        for direction in ('弱く', '強く'):
            if comparison.get('text') != f'{day}にも{label}があり、今回はそのときより{direction}記録していましたね。':
                continue
            if label == '平穏':
                detail = (f'{earlier}よりも、今のほうが気持ちが穏やかなんですね。' if direction == '強く'
                          else f'{earlier}のほうが、今より気持ちが穏やかだったんですね。')
            elif direction == '強く':
                detail = f'{earlier}にも{feeling}があって、今はそのときより強く感じているんですね。'
            else:
                detail = f'{earlier}にも{feeling}があって、そのときのほうが今より強く感じていたんですね。'
            return text + '\n\n' + detail
    return None


def _open_choice_with_chart(original, reply, comparison):
    """A separate, revocable rendering. The base never depends on this chart.

    Compare just the two reported strengths. The earlier occasion need not
    have involved this decision. Never attribute the change to the check.
    """
    if (comparison and not comparison.get('previous_day_id') and comparison.get('version') in (
            _KOKORO_MIXED_STRENGTH_COMPARISON_VERSION, _KOKORO_COMBINED_STRENGTH_COMPARISON_VERSION)):
        from cocolon_meaning_experience_engine.receiving_news import compare_worry
        return compare_worry(original, reply, comparison.get('text'))
    if not comparison or comparison.get('version') != _KOKORO_STRENGTH_COMPARISON_VERSION:
        return None
    from cocolon_meaning_experience_engine.emlis_question import pending_experience

    scene = pending_experience(original.get('memo') or '', original.get('memo_action') or '')
    from cocolon_meaning_experience_engine.accepted_request import with_chart
    from cocolon_meaning_experience_engine.spoken_words import chart_context
    if chart_context(original, scene):
        return _answered_feeling_comparison(original, reply, comparison)
    if scene and scene.reflection and (combined := with_chart(scene, original, reply, comparison.get('text'))):
        return combined
    if not scene or not scene.initial_check or scene.multiple_checks or scene.subject not in reply:
        return None
    emotions = original.get('emotions') or []
    if emotions not in (['不安'], ['喜び']) or '。' not in reply.rstrip('。'):
        return None
    label = emotions[0]
    # Only the established single-emotion comparison can supply a direction.
    first, _, last = reply.rstrip('。').rpartition('。')
    if not last or not first or 'そのときより' in reply:
        return None
    for day, earlier in (('同じ日の前の記録', 'この日、先に書いたときも'), ('前日の記録', '前日にも')):
        for direction in ('強く', '弱く'):
            if comparison.get('text') != f'{day}にも{label}があり、今回はそのときより{direction}記録していましたね。':
                continue
            # Keep the comparison distinct from the cause of the feeling.
            # Preserve the explicit degree if it appears only in the final
            # sentence, as well as all previously received answers.
            detail = f'{earlier}{label}があって、今はそのときより{direction}感じるんですね。'
            opening, _, rest = reply.partition('。')
            return opening + '。' + detail + rest
    return None


def _kokoro_strength_directions(previous, current):
    changes = []
    for label, strength in current.items():
        earlier = STRENGTH_SCORE.get(previous.get(label))
        later = STRENGTH_SCORE.get(strength)
        if earlier is not None and later is not None and earlier != later:
            direction = '強く' if later > earlier else '弱く'
            changes.append(f'{label}を{direction}')
    return '、'.join(changes)


def _kokoro_mixed_strength_paragraph(comparison, *, selection_paragraph=None):
    previous, current = comparison['previous'], comparison['current']
    if max(len(previous), len(current)) <= 1:
        return None
    directions = _kokoro_strength_directions(previous, current)
    if not directions:
        return None
    if previous.keys() == current.keys():
        period = _kokoro_period(comparison)
        labels = 'と'.join(current)
        return f'{period}にも{labels}があり、今回はそのときより{directions}記録していましたね。'
    selection_paragraph = selection_paragraph or _kokoro_paragraph(comparison)
    return f'{selection_paragraph}そのときより{directions}記録しています。'


def _kokoro_comparison_paragraph(comparison, saved_version):
    # The evidence digest comes from the same exact records for this and earlier wording.
    version = comparison['version']
    has_previous_day = bool(comparison.get('previous_day_id'))
    plain_selection = _kokoro_paragraph(comparison)
    use_combined_strength = saved_version in {
        None, _KOKORO_COMBINED_STRENGTH_COMPARISON_VERSION, _KOKORO_PREVIOUS_DAY_STRENGTH_VERSION,
        _KOKORO_DISTINCT_PREVIOUS_DAY_STRENGTH_VERSION,
    }
    strong_selection = None
    if use_combined_strength or saved_version == _KOKORO_NEW_SELECTION_STRENGTH_VERSION:
        selection = _kokoro_paragraph(comparison, show_new_strength=True)
        if selection != plain_selection:
            strong_selection = selection

    if has_previous_day or saved_version in {None, _KOKORO_STRENGTH_COMPARISON_VERSION}:
        strength = _kokoro_strength_paragraph(comparison)
        if strength:
            return (version if has_previous_day else _KOKORO_STRENGTH_COMPARISON_VERSION), strength

    if has_previous_day or saved_version in {None, _KOKORO_MIXED_STRENGTH_COMPARISON_VERSION,
                                            _KOKORO_COMBINED_STRENGTH_COMPARISON_VERSION}:
        mixed_strength = _kokoro_mixed_strength_paragraph(comparison, selection_paragraph=strong_selection)
        if mixed_strength:
            if strong_selection:
                return _KOKORO_COMBINED_STRENGTH_COMPARISON_VERSION, mixed_strength
            return (version if has_previous_day else _KOKORO_MIXED_STRENGTH_COMPARISON_VERSION), mixed_strength

    if strong_selection:
        if has_previous_day and use_combined_strength:
            return _KOKORO_COMBINED_STRENGTH_COMPARISON_VERSION, strong_selection
        if not has_previous_day and saved_version in {None, _KOKORO_NEW_SELECTION_STRENGTH_VERSION}:
            return _KOKORO_NEW_SELECTION_STRENGTH_VERSION, strong_selection
    return version, plain_selection


_KOKORO_JOY_CONTRAST = frozenset({'悲しみ', '不安'})
_KOKORO_ANXIETY_CONTRAST = frozenset({'平穏'})
_KOKORO_RELIEF_CONTRAST = frozenset({'不安'})
_KOKORO_RELIEF_SPEAKER = r'(?:私|わたし|僕|ぼく)は[、，,]?[ \t\u3000]*'
_KOKORO_COMPLETED_RELIEF_CAUSE = (
    r'[^はがも。．.!！?？「」『』\r\n、，,]{0,50}?(?:話せ|相談でき|説明でき|確認でき|聞け|伝えられ)'
    r'(?:て|た(?:ので|から))[、，,]?[ \t\u3000]*')
_KOKORO_NONCURRENT_RELIEF_TIME = re.compile(
    r'昨日|きのう|昨夜|昨晩|ゆうべ|おととい|一昨日|先日|先週|先月|以前|前回|当時|明日|あした|来週|来月')
# 「昨日の朝は」 dates the statement, while 「昨日の連絡」 dates its subject.
_KOKORO_NONCURRENT_RELIEF_OPENING = re.compile(
    rf'(?:{_KOKORO_RELIEF_SPEAKER})?(?:{_KOKORO_NONCURRENT_RELIEF_TIME.pattern})'
    r'(?:(?!の)|の(?:朝|昼|夕方|夜|午前|午後)(?=[には、，,]))')
_KOKORO_WRITTEN_RELIEF = re.compile(
    r'(?:(?:今日|きょう|今朝)(?:は|[、，,])?[ \t\u3000]*)?'
    rf'(?:(?:{_KOKORO_RELIEF_SPEAKER})?(?P<completed_cause>{_KOKORO_COMPLETED_RELIEF_CAUSE})'
    rf'|(?:[^。．.!！?？「」『』\r\n]{{2,60}}(?:ので|から)[、，,][ \t\u3000]*)?'
    rf'{_KOKORO_RELIEF_SPEAKER})?'
    r'(?:(?:少し|ちょっと|やっと)[ \t\u3000]*)?'
    r'(?:ほっと(?:した|しました)|安心(?:した|しました)|気が楽に(?:なった|なりました))')
_KOKORO_JOY_FEELING = r'(?P<feeling>(?:うれし|嬉し)(?:い|かった))(?:(?:ん|の)?です)?'
_KOKORO_JOY_REASON = r'(?P<reason>[^。！？!?「」『』\r\n]{2,100}?)'
_KOKORO_JOY_REASON_FORMS = (
    re.compile(rf'{_KOKORO_JOY_FEELING}。[ \t\u3000]*{_KOKORO_JOY_REASON}(?:から|ため)です'),
    re.compile(rf'{_KOKORO_JOY_REASON}(?:ので|から)[、，,]?[ \t\u3000]*{_KOKORO_JOY_FEELING}'),
)
_KOKORO_WRITER_RELATIVE = re.compile(r'私|わたし|僕|ぼく|俺|おれ|自分|うち|我が|父|母|兄|姉|弟|妹')
_KOKORO_OTHER_JOY_TOPIC = re.compile(rf'{OTHER_JOY_SPEAKER}(?:は|も)')
_KOKORO_NAMED_JOY_ACTION = re.compile(
    rf'(?P<speaker>{OTHER_JOY_SPEAKER})は[、，,]?[ \t\u3000]*(?P<action>{JOY_BENEFACTIVE_ACTION})')


def _kokoro_written_joy_reason(memo):
    for form in _KOKORO_JOY_REASON_FORMS:
        match = form.fullmatch(memo)
        if match is None:
            continue
        reason = match['reason'].strip()
        if _KOKORO_WRITER_RELATIVE.search(reason):
            continue
        if _KOKORO_OTHER_JOY_TOPIC.search(reason):
            named_action = _KOKORO_NAMED_JOY_ACTION.fullmatch(reason)
            if named_action is None:
                continue
            reason = f'{named_action["speaker"]}が{named_action["action"]}'
        if reason.endswith(('た', 'んだ', 'いだ')) and not reason.endswith(('ました', 'でした')):
            return reason, match['feeling']
    return None


def _kokoro_written_relief(memo):
    match = _KOKORO_WRITTEN_RELIEF.fullmatch(memo)
    return (match is not None
            and not _KOKORO_NONCURRENT_RELIEF_TIME.search(match['completed_cause'] or '')
            and not _KOKORO_NONCURRENT_RELIEF_OPENING.match(memo))


def _kokoro_reply_memo(original):
    from cocolon_meaning_experience_engine.emlis_question import standalone_feeling_match

    memo = original.get('memo') or ''
    action = original.get('memo_action') or ''
    plain_memo = memo.strip().rstrip('。．.')
    if (not action.strip() and original.get('emotions') == ['平穏']
            and _kokoro_written_relief(plain_memo)):
        return plain_memo
    feeling = standalone_feeling_match(memo, action)
    if feeling is None and not action.strip() and original.get('emotions') == ['喜び']:
        if _kokoro_written_joy_reason(plain_memo):
            return plain_memo
        opening, _, reason = memo.strip().rstrip('。').partition('。')
        if re.fullmatch(r'[^。！？!?「」『』\n]{2,100}(?:から|ため)です', reason.strip()):
            feeling = standalone_feeling_match(opening, action)
    if feeling is None:
        return None
    adjective = feeling['adjective'] or ''
    label = None
    if adjective.startswith(('嬉し', 'うれし')):
        label = '喜び'
    elif adjective.startswith('悲し'):
        label = '悲しみ'
    elif feeling['nominal'] == '不安':
        label = '不安'
    if label and original.get('emotions') == [label]:
        return memo.strip().rstrip('。．.')
    return None


def _kokoro_selection_reply(comparison, observation, memo):
    previous, current = comparison['previous'], comparison['current']
    if not previous or len(current) != 1:
        return None
    now, = current
    quote = f'「{memo}」'
    repeated = previous.keys() == current.keys()
    joy_contrast = previous.keys() <= _KOKORO_JOY_CONTRAST
    written_joy = _kokoro_written_joy_reason(memo) if now == '喜び' else None
    if written_joy and (now in previous or joy_contrast):
        reason, feeling = written_joy
        reception = f'{reason}ことが{feeling}んですね。Emlisも一緒に喜んでいます。'
    elif now == '喜び' and repeated and '。' not in memo:
        reception = f'今回の{quote}という気持ちも聞かせてもらえて、Emlisはうれしいです。'
    elif now == '平穏' and previous.keys() == _KOKORO_RELIEF_CONTRAST and _kokoro_written_relief(memo):
        reception = f'{quote}と聞けて、Emlisもうれしいです。'
    elif comparison.get('previous_day_id'):
        return None
    elif now == '喜び' and joy_contrast:
        if '。' in memo:
            reception = f'{quote}と、喜びの理由も聞かせてくれて、Emlisもうれしいです。'
        elif memo.startswith(('今日', 'きょう')):
            reception = f'{quote}と、今日の喜びも聞かせてもらえて、Emlisもうれしいです。'
        else:
            reception = f'{quote}と書いてくれたその喜びを聞けて、Emlisもうれしいです。'
    elif now == '不安' and previous.keys() <= _KOKORO_ANXIETY_CONTRAST:
        reception = f'穏やかさも、今回{quote}と書いてくれた気持ちも、Emlisは大事に受け止めています。'
    elif now == '悲しみ' and _kokoro_strength_paragraph(comparison):
        reception = f'{quote}と教えてくれた今回の悲しみを、Emlisは大事に受け止めています。'
    else:
        return None
    return f'{observation}\n{reception}'


def _watashi_map_answer_refs(snapshot, through_answer_id):
    """Bind a reply to the issued question and authored answer it received."""
    thread = snapshot['thread']
    questions = {}
    refs = []
    for event in snapshot['events']:
        if event['kind'] == 'QUESTION':
            questions[event['question_id']] = event['round_index']
        if event['kind'] != 'ANSWER':
            continue
        source = event['payload']['source']
        answer_id, question_id = event['id'], event['question_id']
        round_index = event['round_index']
        if (questions.get(question_id) != round_index or source['round_index'] != round_index
                or source['answer_id'] != answer_id or source['question_id'] != question_id
                or source['thread_id'] != thread['id']
                or source['original_source_ref'] != thread['data']['original_source_ref']):
            return None
        refs.append([answer_id, question_id, identity('emlis-watashi-map-answer', source)])
        if answer_id == through_answer_id:
            return refs
    return None


def _show_watashi_map(snapshot, payload, reception, *, saved_tier=None):
    if ((saved_tier or snapshot['tier']) != 'premium' or not reception
            or reception['binding'] != snapshot.get('watashi_map_binding')):
        return False
    refs = reception.get('answer_refs')
    if payload['stage'] == 'REFINED':
        return bool(refs and refs == _watashi_map_answer_refs(snapshot, refs[-1][0]))
    return payload['stage'] == 'INITIAL' and refs is None


def _previously_received_sections(snapshot, material, text, watashi_map, comparison):
    """Keep unchanged background in its earlier reply when this reply addresses a different feeling."""
    from cocolon_meaning_experience_engine.natural_reply import answered_reception_scenes
    from emlis_watashi_map_context import _current_choice

    scenes = answered_reception_scenes(material)
    if len(scenes) < 2:
        return []
    occasion, original_feeling, _, expressed = scenes[-1]
    if occasion not in text or not any(text.startswith(event) for event, *_ in scenes):
        return []
    # A separate purchase reason can be newly relevant in the actual answer.
    # Preserve it when the reply or the occasion itself concerns that choice.
    choice = _current_choice(snapshot['original']) if watashi_map else None
    independent_choice = choice and choice[0] not in text and choice[2][0] not in text
    # A repeated strength measurement of calm is independent of a different
    # occasion's stated fear or distress. A changed selection can add context.
    distress = r'(?:寂し|さびし|悲し|かなし|苦し|くるし|怖|こわ|つら|辛)(?:い|かった)$'
    independent_strength = (comparison and comparison['version'] == _KOKORO_STRENGTH_COMPARISON_VERSION
        and snapshot['original'].get('emotions') == ['平穏'] and '平穏' not in text
        and re.search(distress, original_feeling) and re.search(distress, expressed))
    repeated = set()
    disputed = {row['payload']['source']['target_event_id'] for row in snapshot['events']
                if row['kind'] == 'OPERATION' and row['payload'].get('stage') == 'INTERPRETATION_CORRECTION'}
    for row in snapshot['events']:
        previous = row['payload']
        if (row['kind'] != 'OBSERVATION' or previous.get('stage') != 'REFINED' or row['id'] in disputed
                or not _observation_context_current(snapshot, previous)):
            continue
        omitted = previous.get('previously_received_sections', ())
        earlier_map = previous.get('watashi_map_reception')
        if (independent_choice and 'map' not in omitted and earlier_map
                and earlier_map['binding'] == watashi_map['binding'] and earlier_map['text'] == watashi_map['text']
                and _show_watashi_map(snapshot, previous, earlier_map)):
            repeated.add('map')
        if (independent_strength and 'graph' not in omitted and comparison == previous.get('kokoro_comparison')
                and comparison == snapshot.get('kokoro_comparison')):
            repeated.add('graph')
    return sorted(repeated)


def _observation_text(snapshot, payload, *, include_recipient_context=False, saved_tier=None):
    artifact = payload.get("artifact", {})
    if artifact.get("history_line") and not _context_current(snapshot, payload.get("context_guards", [])):
        return f"見えたこと：\n{artifact['observation']}\n\nEmlisから：\n{artifact['reception']}"
    if artifact.get("schema_version") == ARTIFACT_SCHEMA:
        text = repair_emlis_reply_address(payload["text"], leading_only=True)
        if not include_recipient_context:
            return text
        sections = [text]
        watashi_map = payload.get('watashi_map_reception')
        previously_received = payload.get('previously_received_sections', ())
        show_map = 'map' not in previously_received and _show_watashi_map(
            snapshot, payload, watashi_map, saved_tier=saved_tier)
        if show_map:
            if already_received := watashi_map.get('repeated_current_choice'):
                sections[0] = text.removesuffix('\n\n' + already_received)
            sections.append(watashi_map['text'])
        comparison = payload.get('kokoro_comparison')
        if ('graph' not in previously_received and (saved_tier or snapshot['tier']) in _KOKORO_REPLY_TIERS and comparison
                and comparison == snapshot.get('kokoro_comparison')):
            if payload.get('kokoro_reply'):
                sections[0] = payload['kokoro_reply']
            else:
                sections.append(comparison['text'])
        if show_map and len(sections) == 2:
            from cocolon_meaning_experience_engine.purchase_outlook import with_choice_context
            if grouped := with_choice_context(snapshot.get('original'), sections[0], sections[1]):
                return grouped
        return '\n\n'.join(sections)
    return payload["text"]


def _is_free_reply_on_paid_tier(snapshot, data, payload):
    # A paid upgrade can change freshness without making the old Free context
    # inaccessible. Require the saved observation's original-only binding.
    return (snapshot["tier"] in {"plus", "premium"}
            and data.get("evaluated_tier") == "free"
            and payload.get("context_guards") == []
            and payload.get("context_ref") == identity("context", "free", [], []))


def _is_bound_answer_reply_on_changed_tier(snapshot, observation):
    payload = observation['payload']
    source_prefix = payload.get('source_prefix_ref')
    context_ref = payload.get('context_ref')
    previous_tiers = {'plus', 'premium'} - {snapshot['tier']}
    if (payload.get('stage') != 'REFINED' or payload.get('context_guards') != []
            or source_prefix != snapshot['thread']['source_prefix_ref']
            or context_ref not in {identity('context', tier, [], []) for tier in previous_tiers}):
        return False
    artifact = payload['artifact']
    writer_hash = artifact.get('writer_messages_sha256')
    if not writer_hash or not observation.get('operation_id') or artifact.get('text') != payload.get('text'):
        return False
    # An exact saved writer receipt proves the reply used only the bound
    # original and answer. Keep the observation as history across a plan change.
    receipts = (event['payload'] for event in snapshot['events'] if event['kind'] == 'OPERATION'
                and event.get('operation_id') == observation['operation_id'])
    return any(receipt.get('stage') == 'NATURAL_REPLY_RECEIVED'
        and receipt.get('writer_context_version') == BOUND_ANSWER_FOLLOW_CONTEXT_VERSION
        and receipt.get('source_prefix_ref') == source_prefix and receipt.get('context_ref') == context_ref
        and receipt.get('writer_messages_sha256') == writer_hash
        and receipt.get('reply') == {'text': payload['text'], 'model': artifact.get('model'),
            'source_prefix_ref': source_prefix, 'schema_version': ARTIFACT_SCHEMA}
        for receipt in receipts)


def _natural_interpretive_frames(snapshot, material):
    """Reuse owned history frames without interpreting the model's reply.

    Only histories included by natural admission/Safety may contribute. Free
    form corrections remain outside the finite frame owner's capability.
    """
    t = snapshot["thread"]
    if (snapshot["tier"] != "premium" or t["data"].get("runtime_profile") != Q3_PROFILE
            or _corrections(snapshot)):
        return ()
    from cocolon_meaning_experience_engine.emlis_thread_history import derive_interpretive_frames
    try:
        admitted = admit_emlis_thread(_request(snapshot))
        included = {row["input_id"] for row in json.loads(material.material_json)["past_user_records"]}
        admitted = replace(admitted, control=replace(admitted.control,
            admitted_history=tuple(source for source in admitted.control.admitted_history
                if source.source_guard[0] in included)))
        return tuple(frame for frame in derive_interpretive_frames(admitted)
                     if frame.frame_key not in admitted.control.rejected_frame_keys)
    except ValueError:
        # Optional finite interpretation must not erase a valid natural reply.
        return ()


def _public_frames(snapshot):
    t = snapshot.get("thread")
    if not t or snapshot["tier"] != "premium" or t["data"].get("runtime_profile") != Q3_PROFILE:
        return []
    if t["data"].get("response_profile") == NATURAL_REPLY_PROFILE and _corrections(snapshot):
        return []
    body = _find(snapshot,t.get("last_observation_event_id"))
    if not body or not _context_current(snapshot,body["payload"].get("context_guards",[])):
        return []
    feedback = {f["frame_key"]:f for f in snapshot.get("context",{}).get("feedback",[])}
    rows = body["payload"].get("artifact",{}).get("interpretive_frames",[]) if body else []
    return [{**{k:row[k] for k in ("frame_key","frame_ref","trigger","received_meaning","input_id","recorded_at")},
        "frame_ref":identity("frame-view",row["frame_ref"],feedback[row["frame_key"]]["version"]) if row["frame_key"] in feedback else row["frame_ref"],
        "status":feedback.get(row["frame_key"],{}).get("status","TENTATIVE"),
        "correction_text":feedback.get(row["frame_key"],{}).get("correction_text")} for row in rows]


def _can_regenerate_initial(snapshot, *, reselect=False):
    """Only a concluded, unanswered initial call. Absence of a receipt alone
    is never evidence of failure. A retry interrupted before its own
    dispatch marker must have a matching terminal interruption event.
    """
    t, events = snapshot['thread'], snapshot['events']
    d = t['data']
    if (t['state'] != 'RESPONSE_FAILED' or d.get('failure_code') not in RETRYABLE_FAILURES | {'natural_reply_unavailable'}
            or d.get('runtime_profile') != Q3_PROFILE or d.get('response_profile') != NATURAL_REPLY_PROFILE
            or d.get('natural_response_stage') != 'FINAL' or d.get('body_state') != 'UNAVAILABLE'
            or snapshot['tier'] not in _APPLICATION_QUESTION_LIMITS
            or (not reselect and d.get('started_tier') != snapshot['tier'])
            or not d.get('operation_id') or not d.get('attempt_id') or t['issued_count'] != 0
            or len(events) < 3 or t['revision'] != len(events)
            or any(t.get(k) for k in ('active_attempt_id', 'active_operation_id', 'processing_deadline_at',
                                     'last_observation_event_id', 'latest_answer_event_id', 'current_meaning_event_id'))
            or not _in_material_window(snapshot, snapshot['original'])
            or (not reselect and not _generation_current(snapshot))):
        return False
    # A new plan selection ends the previous source binding. Validate every
    # call against the persisted binding in force for its own group of retries.
    binding = None
    seen = set()
    i = 0
    while i < len(events):
        begin = events[i]
        if i + 1 >= len(events):
            return False
        sent = events[i+1]['payload'].get('stage') == 'NATURAL_REPLY_CALL_STARTED'
        stop = i + (3 if sent else 2)
        if stop > len(events):
            return False
        end = events[stop-1]
        attempt = begin.get('attempt_id')
        if (not attempt or attempt in seen
                or any(e.get('kind') != 'OPERATION' or e.get('round_index') != 0
                       or e.get('operation_id') != d['operation_id'] or e.get('attempt_id') != attempt
                       for e in events[i:stop])):
            return False
        seen.add(attempt)
        if i == 0:
            if (begin.get('idempotency_key') != 'initial'
                    or begin['payload'] != {'stage': 'INITIAL', 'status': 'RUNNING'}):
                return False
        elif (begin['payload'].get('stage') != 'REGENERATE_INITIAL'
              or begin['payload'].get('status') != 'RUNNING' or not begin.get('idempotency_key')):
            return False
        previous = begin['payload'].get('previous_plan_binding')
        if previous is not None:
            if (not isinstance(previous, list) or len(previous) != 2 or not all(previous)
                    or (binding is not None and previous != binding)):
                return False
            binding = None
        failure = end['payload']
        if i == 0 and not sent:
            # A later explicit attempt may itself fail after dispatch. Its
            # preceding unsent operation must be the exact two-event hold.
            if failure not in ({'status': 'COMPLETED', 'failure_code': 'safe_state_answer_owner_required'},
                               {'status': 'COMPLETED', 'failure_code': 'separate_safety_owner_required'}):
                return False
            i = stop
            continue
        if failure.get('status') != 'RESPONSE_FAILED' or 'stage' in failure:
            return False
        if sent:
            marker = events[i+1]['payload']
            current = [marker.get('source_prefix_ref'), marker.get('context_ref')]
            if (marker.get('response_stage') != 'FINAL' or not all(current)
                    or (binding is not None and binding != current)
                    or failure.get('failure_code') != 'natural_reply_unavailable'):
                return False
            binding = current
        elif failure.get('failure_code') not in RETRYABLE_FAILURES:
            return False
        i = stop
    return (events[-1]['attempt_id'] == d['attempt_id']
            and events[-1]['payload']['failure_code'] == d['failure_code']
            and (binding is None or binding == [t['source_prefix_ref'], _context_ref(snapshot, tier=d['started_tier'])]))


def _regenerating(snapshot):
    """Only the new attempt, before its own durable call marker."""
    t, events = snapshot['thread'], snapshot['events']
    return bool(events and t.get('active_attempt_id') and events[-1]['kind'] == 'OPERATION'
                and events[-1]['payload'].get('stage') == 'REGENERATE_INITIAL'
                and events[-1]['attempt_id'] == t['active_attempt_id']
                and events[-1]['operation_id'] == t['active_operation_id'])


def _review_relay_and_sensation(material, candidate):
    from cocolon_meaning_experience_engine.diary_relay import review_relay
    from cocolon_meaning_experience_engine.natural_reply import validate_reply, NaturalReplyError
    from cocolon_meaning_experience_engine.reply_recomposition import recompose
    from emlis_cloud_events import reply_diagnostic

    # An explicit action (e.g. stretching tired legs) cannot establish pain.
    # Rebuild only when the new reading is independently supported.
    reason = 'reported_as_witnessed'
    revised = review_relay(material, candidate.text)
    if not revised and re.search(r'(?:足|脚|腰|背中|肩|体|全身)が(?:とても|少し)?痛(?:かった|く|い)', candidate.text):
        current = json.loads(material.material_json)['current']
        raw = (current.get('memo') or '') + (current.get('memo_action') or '')
        if not re.search(r'痛|いたい|いたかった|いたく|疼|ずきずき|ズキズキ', raw):
            reason = 'unwritten_pain'
            revised = recompose(material, reason)
    if revised and revised != candidate.text:
        try:
            checked = validate_reply(replace(candidate, text=revised), material,
                                     check_initial_availability=True, check_pre_question=True)
        except NaturalReplyError:
            return candidate, None
        return checked, reply_diagnostic('reply_validation', 200, reason, recovered=True)
    return candidate, None


def _recover_rejected_reply(error, source, material, initial_final, *, backend_model=None):
    """Keep rejected drafts out of receipts and rebuild only from admitted sources."""
    from cocolon_meaning_experience_engine.natural_reply import (
        NaturalReply, QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource,
        _NaturalReplyValidationError, validate_reply,
    )
    from emlis_cloud_events import reply_diagnostic

    status = getattr(error, 'provider_status', None)
    stage = getattr(error, 'provider_stage', 'internal')
    reason = None
    recovered = None
    if stage == 'answer_review':
        reason = 'answer_conflict'
    if isinstance(error, _NaturalReplyValidationError):
        stage, reason = 'reply_validation', error.reason
        if (type(source) is SelfHostedNaturalReplySource and source.model == QWEN_9B_NATURAL_ALIAS
                and material.polite_observation and reason != 'reply_binding'):
            try:
                from cocolon_meaning_experience_engine.reply_recomposition import recompose
                text = recompose(material, reason)
                if text:
                    rebuilt = NaturalReply(text, source.model, material.source_prefix_ref,
                        backend_model=getattr(error, 'backend_model', backend_model))
                    recovered = validate_reply(rebuilt, material, check_initial_availability=initial_final,
                                               check_pre_question=True)
            except (TypeError, KeyError, ValueError, AttributeError):
                # A rejected repair is never sent to the user.
                recovered = None
    elif isinstance(error, (asyncio.TimeoutError, httpx.TimeoutException)):
        stage = 'deadline' if isinstance(error, asyncio.TimeoutError) else 'transport_timeout'
    elif isinstance(error, httpx.TransportError):
        stage = 'transport'
    return recovered, reply_diagnostic(stage, status, reason, recovered=recovered is not None)


def _can_resume_unsent_initial(snapshot, *, reselect=False):
    """Recheck a closed, never-dispatched initial operation under current rules.

    A read can only expose the option. An authenticated retry must pass the
    checks again with the same source, operation, revision and live consent.
    Do not revive questions, updates, private receptions or uncertain sends.
    """
    t, events = snapshot["thread"], snapshot["events"]
    data = t["data"]
    reason = data.get("failure_code")
    if (t["state"] != "COMPLETED"
            or reason not in ("separate_safety_owner_required", "safe_state_answer_owner_required")
            or data.get("body_state") != "UNAVAILABLE" or data.get("runtime_profile") != Q3_PROFILE
            or data.get("response_profile") != NATURAL_REPLY_PROFILE
            or not data.get("operation_id") or not data.get("attempt_id")
            or t.get("revision") != 2 or len(events) != 2 or t.get("issued_count") != 0
            or any(t.get(key) for key in ("active_attempt_id", "active_operation_id", "processing_deadline_at",
                                          "last_observation_event_id", "current_meaning_event_id", "latest_answer_event_id"))
            or (not reselect and (data.get("started_tier") != snapshot["tier"] or not _generation_current(snapshot)))):
        return False
    first, last = events
    if (first.get("idempotency_key") != "initial"
            or first.get("payload") != {"stage": "INITIAL", "status": "RUNNING"}
            or last.get("payload") != {"status": "COMPLETED", "failure_code": reason}
            or any(e.get("kind") != "OPERATION" or e.get("round_index") != 0 or e.get("question_id")
                   or e.get("operation_id") != data["operation_id"]
                   or e.get("attempt_id") != data["attempt_id"] for e in events)):
        return False
    return _eligible_initial_source(snapshot, reselect=reselect)


def _eligible_initial_source(snapshot, *, reselect=False):
    from cocolon_meaning_experience_engine.natural_reply import prepare_natural_reply

    t = snapshot['thread']
    try:
        # A different plan must not read the previous attempt's paid material.
        material, safety = prepare_natural_reply(_request(snapshot, include_context=not reselect))
        if ((not reselect and material.source_prefix_ref != t["source_prefix_ref"])
                or safety.requires_separate_safety_surface or safety.requires_block):
            return False
        if safety.normal_observation_allowed:
            return True
        # Never offer a retry for an unresolved assessment. Only the local
        # protected response can handle one, without calling the model.
        return bool(t["data"].get("failure_code") == "safe_state_answer_owner_required"
                    and safety.safe_state_answer_allowed
                    and receive_self_appraisal(json.loads(material.material_json), safety))
    except (KeyError, TypeError, ValueError, ThreadStoreError):
        return False


def _can_reselect_initial(snapshot):
    """Only closed, provably empty attempts can be admitted under a different plan."""
    t = snapshot['thread']
    d = t['data']
    if (d.get('started_tier') not in _APPLICATION_QUESTION_LIMITS
            or d['started_tier'] == snapshot['tier'] or snapshot['tier'] not in _APPLICATION_QUESTION_LIMITS
            or d.get('natural_question_policy') != NATURAL_QUESTION_POLICY
            or not d.get('original_source_ref') or t['source_snapshot'] != snapshot['original']
            or not _in_material_window(snapshot, snapshot['original'])):
        return False
    if t['state'] == 'COMPLETED':
        return _can_resume_unsent_initial(snapshot, reselect=True)
    return (d.get('failure_code') == 'natural_reply_unavailable'
            and _can_regenerate_initial(snapshot, reselect=True)
            and _eligible_initial_source(snapshot, reselect=True))


def _reselected_initial(snapshot):
    operation = snapshot['thread'].get('active_operation_id')
    return operation and any(e.get('operation_id') == operation and e['kind'] == 'OPERATION'
                             and e['payload'].get('previous_plan_binding') for e in snapshot['events'])


async def _retry_sources_visible(user_id, snapshot):
    """The ordinary source snapshot omits privacy flags. Check IDs only."""
    from supabase_client import sb_get

    context = snapshot.get('context', {})
    ids = {snapshot['original']['id']}
    ids.update(item['original']['id'] for item in context.get('history', ()))
    ids.update(dep[2] for dep in context.get('frame_target_dependencies', ()))
    try:
        response = await sb_get('/rest/v1/emotions', params={
            'select': 'id', 'user_id': 'eq.' + user_id, 'is_secret': 'eq.false',
            'id': 'in.(' + ','.join(sorted(ids)) + ')', 'limit': str(len(ids)),
        }, read_retry_count=0, timeout=3.0)
        if response.status_code != 200:
            return False
        rows = response.json()
        return isinstance(rows, list) and len(rows) == len(ids) and {row['id'] for row in rows} == ids
    except (HTTPException, httpx.HTTPError, RuntimeError, TimeoutError, ValueError, TypeError, KeyError):
        return False


def _is_private_reception(snapshot, event, *, verified_saved=False):
    # A SAFETY marker alone does not authorize displaying a previous body.
    thread = snapshot["thread"]
    payload = event["payload"]
    return (thread["state"] == "COMPLETED" and thread["data"].get("body_state") == "SAFETY"
            and not thread["data"].get("failure_code") and event["kind"] == "OBSERVATION"
            and event["id"] == thread.get("last_observation_event_id")
            and payload.get("artifact", {}).get("schema_version") == SELF_APPRAISAL_SCHEMA
            and payload.get("source_prefix_ref") == thread["source_prefix_ref"]
            and (verified_saved or _observation_context_current(snapshot, payload)))


def thread_dto(snapshot, *, requested_attempt_id=None, can_write=True, application=False,
               viewing_history=False):
    t = _check(snapshot, viewing_history=viewing_history)
    if viewing_history:
        can_write = can_write and _in_material_window(snapshot, snapshot['original']) and all(
            _in_material_window(snapshot, item['original'])
            for item in snapshot.get('context', {}).get('history', []))
    original = {k: snapshot["original"].get(k) for k in ("id", "created_at", "memo", "memo_action")}
    if not t:
        return {"schema_version": DTO_SCHEMA, "state": "NOT_CREATED", "original": original,
                "thread_id": None, "timeline": [], "can_retry": False, "can_write": can_write}
    d = t["data"]
    expired = bool(t["active_attempt_id"] and parse_iso_utc(t["processing_deadline_at"]) <= _now(snapshot))
    state = "RESPONSE_FAILED" if expired else t["state"]
    body_state = d.get("body_state", "UNAVAILABLE")
    latest_body = _find(snapshot, t.get("last_observation_event_id"))
    target_visible = bool(latest_body and _observation_context_current(snapshot, latest_body['payload']))
    archived_initial = archived_initial_observation(snapshot)
    # A saved response can retain its original plan stamp while every source
    # it used is still readable on the current plan. This is a read-only path.
    archived_readable = bool(archived_initial and 'saved_reply_access' not in snapshot
                             and _saved_context_dependencies_current(snapshot))
    saved_tier = _verified_saved_tier(snapshot) if viewing_history else None
    # Never pass the display tier to mutations, new generation, or frame controls.
    def render(event):
        return _observation_text(snapshot, event['payload'], include_recipient_context=True,
                                 saved_tier=saved_tier if event is latest_body else None)

    current = _find(snapshot, t.get("last_observation_event_id")) if body_state in {
        "PRE_QUESTION", "FINAL", "REFINED", "PARTIALLY_REFINED", "UNCHANGED"} else None
    if body_state == "SAFETY" and latest_body and _is_private_reception(
            snapshot, latest_body, verified_saved=bool(saved_tier)):
        current = latest_body
    # Existing sessions may have saved an opening or an intermediate
    # interpretation. Keep the underlying events for replay and source checks.
    waiting_for_person = (application and d.get("response_profile") == NATURAL_REPLY_PROFILE
                          and state in {"AWAITING_ANSWER", "AWAITING_CONTINUE"})
    if waiting_for_person:
        current = None
    if current:
        is_natural = current['payload'].get('artifact', {}).get('schema_version') == ARTIFACT_SCHEMA
        if not saved_tier and not ((target_visible or archived_readable) if is_natural else _generation_current(snapshot)):
            current = None
            body_state = 'CONTEXT_CHANGED'
    timeline = []
    correction_events = [e for e in snapshot["events"] if e["kind"] == "OPERATION"
        and e["payload"].get("stage") == "INTERPRETATION_CORRECTION"]
    disputed = {e["payload"]["source"]["target_event_id"] for e in correction_events}
    for event in snapshot["events"]:
        p = event["payload"]
        common = {"event_id": event["id"], "kind": event["kind"], "recorded_at": event.get("recorded_at"),
                  "round_index": event["round_index"]}
        if event["kind"] == "OBSERVATION":
            if waiting_for_person:
                continue
            if p.get("artifact", {}).get("schema_version") == SELF_APPRAISAL_SCHEMA and not _is_private_reception(
                    snapshot, event, verified_saved=bool(saved_tier and event is latest_body)):
                continue
            if (p.get('artifact', {}).get('schema_version') == ARTIFACT_SCHEMA
                    and not (saved_tier and event is latest_body)
                    and not (archived_readable and event is archived_initial)
                    and not _observation_context_current(snapshot, p)
                    and not _is_free_reply_on_paid_tier(snapshot, d, p)
                    and not (event['id'] not in disputed and _is_bound_answer_reply_on_changed_tier(snapshot, event))):
                # A natural reply cannot be split into current/past sections.
                # Do not leak a stale paid/deleted source through the timeline.
                continue
            timeline.append({**common, "text": render(event), "stage": p["stage"],
                "is_current": bool(current and current["id"] == event["id"]),
                **({"is_disputed": True} if event["id"] in disputed else {})})
        elif event["kind"] == "QUESTION":
            timeline.append({**common, "question_id": event["question_id"], "text": p["prompt_private"]})
        elif event["kind"] == "ANSWER":
            timeline.append({**common, "text": p["source"]["answer_text_private"], "question_id": event["question_id"],
                **({"include_in_piece": p["include_in_piece"]} if type(p.get("include_in_piece")) is bool else {}),
                "authored_at": p["source"]["authored_at"]})
        elif event in correction_events:
            source = p["source"]
            timeline.append({**common, "kind": "CORRECTION", "text": source["explanation"],
                "target_event_id": source["target_event_id"], "target_text": source["target_text"],
                "assessment": p["assessment"], "operation_key": event["idempotency_key"]})
    q = next((e for e in reversed(timeline) if e["kind"] == "QUESTION"), None)
    failure = "save_result_unknown" if expired else d.get("failure_code")
    limit = question_limit(t, snapshot["tier"], application=application)
    started_limit = (question_limit(t, d.get("started_tier", snapshot["tier"]), application=True)
                     if application else t.get("started_question_limit", 1))
    return {"schema_version": DTO_SCHEMA, "thread_id": t["id"], "revision": t["revision"],
        "state": state, "original": original, "timeline": timeline, "can_write": can_write,
        "pending_question": q if state == "AWAITING_ANSWER" else None,
        "current_observation": {"event_id": current["id"],
            "text": render(current), **_saved_recipient(snapshot, current)} if current else None,
        "body_state": body_state, "answer_saved": bool(t.get("latest_answer_event_id")),
        "answer_assessment": d.get("answer_assessment", "NOT_APPLICABLE"),
        "meaning_updated": d.get("meaning_updated", False),
        "failure_code": failure,
        "operation_id": t.get("active_operation_id") or d.get("operation_id"),
        "attempt_id": t.get("active_attempt_id") or d.get("attempt_id"),
        "requested_attempt_id": requested_attempt_id,
        "can_retry": bool(can_write and state == "RESPONSE_FAILED" and not expired and failure in RETRYABLE_FAILURES and _generation_current(snapshot)),
        "can_continue": bool(can_write and state == "AWAITING_CONTINUE" and d.get("continuation_question")
            and t["issued_count"] < limit and _generation_current(snapshot)),
        "issued_count": t["issued_count"], "question_limit": limit,
        "started_question_limit": started_limit,
        "processing_deadline_at": t.get("processing_deadline_at"),
        **({"saved_original_piece_available": True} if archived_initial else {}),
        "correction_saved": bool(correction_events),
        "correction_assessment": correction_events[-1]["payload"]["assessment"] if correction_events else None,
        "can_correct": bool(can_write and (not application or snapshot["tier"] in {"plus", "premium"})
            and state == "COMPLETED" and body_state != "SAFETY" and not failure
            and d.get("response_profile") == NATURAL_REPLY_PROFILE and _generation_current(snapshot)
            and (current or body_state == "CORRECTION_UNREFLECTED" and target_visible)),
        "correction_target": ({"event_id": t["last_observation_event_id"],
            "text": _observation_text(snapshot, latest_body["payload"])}
            if body_state == "CORRECTION_UNREFLECTED" and target_visible
            and t.get("last_observation_event_id") else None),
        **({"interpretive_frames":_public_frames(snapshot)} if d["runtime_profile"] == Q3_PROFILE and not waiting_for_person else {})}


def _shared_reaction_before_feeling(memo):
    """A closing feeling alone loses what the writer and another person shared."""
    from cocolon_meaning_experience_engine.natural_reply import _INITIAL_BARE_FEELING

    lines = [s.strip() for s in re.split(r'[。！？\n]+', memo) if s.strip()]
    if len(lines) < 2 or not _INITIAL_BARE_FEELING.fullmatch(lines[-1]):
        return False
    # "I wasn't the only one" is the discovery. The last sentence
    # alone gives the writer no access to the scene or the other person.
    if re.search(r'(?:私|わたし|僕|ぼく|自分|俺)だけ(?:じゃ|では)なかった(?:んだ|んですね)?$', lines[-2]):
        return True
    if len(lines) < 3:
        return False
    other, own = lines[-3:-1]
    actor = re.search(r'(?:私|わたし|僕|ぼく|俺|おれ|自分)も', own)
    if not actor or not re.search('[がは]', other):
        return False
    # Do not decide the actor or event from shared words. Pass the whole
    # current entry to the usual reader, only for a new request.
    return any(verb in other for verb in re.findall(r'[一-龥々][ぁ-ん]{0,6}?[ただ]', own[actor.end():]))


def _result_beside_feeling(original):
    """Keep a separate outcome and a standalone reaction in the same new observation."""
    from cocolon_meaning_experience_engine.natural_reply import _INITIAL_BARE_FEELING
    from emlis_ai_grounded_observation_plan import _top_level_text

    details = original.get('emotion_details') or []
    if (original.get('is_secret') or original.get('emotions') != ['喜び']
            or details not in ([dict(type='喜び', strength=level)] for level in ('weak', 'medium', 'strong'))):
        return False
    memo = original.get('memo') or ''
    action = _top_level_text(original.get('memo_action') or '')
    if (not action or _top_level_text(memo) != memo
            or not re.search(r'(?:初めて|はじめて)[^。！？\n]{0,60}(?:できた|できました|成功した)(?:[。！!]|$)', action)):
        return False
    lines = [s.strip() for s in re.split(r'[。！？\n]+', memo) if s.strip()]
    if len(lines) != 2:
        return False
    reactions = [s for s in lines if _INITIAL_BARE_FEELING.fullmatch(s)]
    # Send both original fields to the existing reader. Do not infer
    # what caused the reaction, who acted or what the result meant.
    return (len(reactions) == 1 and bool(re.search('嬉し|うれし', reactions[0]))
            and any(s != reactions[0] and s.endswith(('た', 'てる', 'ている')) for s in lines))


def _split_degree_word(memo):
    # The final と of an adverb is not a scene boundary. Keep the
    # complete diary on a new request and replay old receipts unchanged.
    return bool(re.search(
        r'(?:^|[。！？\n])(?:私|わたし|僕|ぼく|俺|おれ)は[^、，,。！？\r\n]{0,200}'
        r'(?:ちょっと|ちょこっと|もっと|ずっと|やっと|ふと|ほっと|そっと|ぐっと|なんと)'
        r'[、，, ]*(?:嬉し|うれし|悲し|かなし|寂し|さびし|悔し|くやし|怖|こわ|苦し|くるし|楽し|たのし|つら|辛|懐かし|なつかし|安心し)',
        memo))


class EmlisThreadService:
    def __init__(self, store=None, engine=None, *, runtime_profile=RUNTIME_PROFILE, enforce_application_policy=False,
                 semantic_profile=None, offline_candidate_source=None, offline_model_attempt_seconds=None,
                 natural_reply_source=None, response_profile=None, natural_questions_enabled=True,
                 paid_question_policy=False,
                 recipient_display_name_source=None,
                 natural_meaning_profile=ACTIVE_MEANING_PROFILE, natural_context_update_enabled=True,
                 natural_context_update_paid_only=False, initial_observation_follow_enabled=False,
                 concise_free_initial_reply=False,
                 kokoro_comparison_source=None, watashi_map_source=None):
        if runtime_profile not in {RUNTIME_PROFILE, Q3_PROFILE}:
            raise ValueError("unsupported_thread_profile")
        if natural_reply_source is not None:
            if not callable(natural_reply_source) or semantic_profile is not None:
                raise ValueError("natural_reply_configuration_invalid")
            response_profile = NATURAL_REPLY_PROFILE
        if response_profile not in {None, NATURAL_REPLY_PROFILE}:
            raise ValueError("unsupported_response_profile")
        self.response_profile = response_profile
        self.natural_reply_source = natural_reply_source
        self.recipient_display_name_source = recipient_display_name_source
        self.kokoro_comparison_source = kokoro_comparison_source
        self.watashi_map_source = watashi_map_source
        if (type(natural_questions_enabled) is not bool or type(natural_context_update_enabled) is not bool
                or type(natural_context_update_paid_only) is not bool):
            raise ValueError("natural_question_setting_invalid")
        self.natural_questions_enabled = natural_questions_enabled
        self.paid_question_policy = paid_question_policy
        # API and worker share this default once the EIUS schema is deployed.
        # Leave offline/replay owners unchanged. Eligibility is checked per user.
        self.eius_enabled = os.getenv(
            "EMLIS_INTERPRETATION_UPDATES",
            "true" if enforce_application_policy and response_profile == NATURAL_REPLY_PROFILE else "false",
        ) == "true"
        self.natural_context_update_enabled = natural_context_update_enabled
        self.natural_context_update_paid_only = natural_context_update_paid_only
        if type(initial_observation_follow_enabled) is not bool:
            raise ValueError("initial_observation_follow_setting_invalid")
        self.initial_observation_follow_enabled = initial_observation_follow_enabled
        self.concise_free_initial_reply = concise_free_initial_reply
        if natural_meaning_profile not in {None, ACTIVE_MEANING_PROFILE}:
            raise ValueError('natural_reply_meaning_profile_invalid')
        self.natural_meaning_profile = natural_meaning_profile
        if semantic_profile is not None or offline_candidate_source is not None:
            from cocolon_meaning_experience_engine.emlis_semantic_admission import PROFILE, PROFILE_V2, MODEL_PROFILE
            if semantic_profile not in {PROFILE, PROFILE_V2, MODEL_PROFILE} or not callable(offline_candidate_source) or enforce_application_policy:
                raise ValueError("semantic_offline_configuration_required")
        if offline_model_attempt_seconds is not None:
            from cocolon_meaning_experience_engine.emlis_semantic_admission import MODEL_PROFILE
            if (type(offline_model_attempt_seconds) is not int or not 31 <= offline_model_attempt_seconds <= 180
                    or semantic_profile != MODEL_PROFILE or not callable(offline_candidate_source)
                    or enforce_application_policy):
                raise ValueError("offline_model_attempt_configuration_required")
        self.semantic_profile = semantic_profile
        self.offline_candidate_source = offline_candidate_source
        self.offline_model_attempt_seconds = offline_model_attempt_seconds
        self.enforce_application_policy = enforce_application_policy
        self.runtime_profile = runtime_profile
        self.store = store or EmlisThreadStore()
        self.engine = engine or MeaningExperienceEngine()

    def _writable(self):
        return not self.enforce_application_policy or writes_enabled()

    def _require_write(self):
        if not self._writable():
            raise ThreadStoreError("application_paused", 503)

    def _semantic_writable(self, snapshot):
        data = (snapshot.get("thread") or {}).get("data", {})
        response_profile = data.get("response_profile", self.response_profile if not snapshot.get("thread") else None)
        if response_profile is not None:
            return response_profile == NATURAL_REPLY_PROFILE and callable(self.natural_reply_source)
        profile = (snapshot.get("thread") or {}).get("data", {}).get("semantic_profile")
        return profile is None or (not self.enforce_application_policy and profile == self.semantic_profile
            and callable(self.offline_candidate_source))

    def _require_thread_write(self, snapshot):
        if not self._semantic_writable(snapshot):
            if (snapshot.get("thread") or {}).get("data", {}).get("response_profile"):
                raise ThreadStoreError("natural_reply_configuration_required", 503)
            raise ThreadStoreError("semantic_offline_configuration_required", 409)

    def _dto(self, snapshot, **kwargs):
        dto = thread_dto(snapshot, can_write=not withdrawal_limited() and self._writable() and self._semantic_writable(snapshot),
                         application=self.paid_question_policy, **kwargs)
        t = snapshot.get("thread")
        if t and t["data"].get("response_profile") == NATURAL_REPLY_PROFILE:
            # A saved receipt may resume without acquisition. An interrupted
            # source/update preparation with no call marker may also resume;
            # a started call without a receipt remains an unknown result.
            received = self._natural_receipt(snapshot, "NATURAL_REPLY_RECEIVED")
            started = self._natural_receipt(snapshot, "NATURAL_REPLY_CALL_STARTED")
            retry_scene = (dto['can_write'] and dto['state'] == 'RESPONSE_FAILED'
                           and dto['failure_code'] == 'meaning_or_body_unavailable'
                           and not started and not received and _retryable_received_scene_answer(snapshot))
            resume = (dto["can_write"] and dto["state"] == "COMPLETED"
                      and not received and not started and _can_resume_unsent_initial(snapshot))
            regenerate = (self.enforce_application_policy and self.paid_question_policy
                          and dto['can_write'] and started and not received and _can_regenerate_initial(snapshot))
            if (self.enforce_application_policy and self.paid_question_policy
                    and t["data"].get("started_tier") != snapshot["tier"] and not t["issued_count"]
                    and not t.get("latest_answer_event_id")):
                dto["can_retry"] = bool(dto["can_write"] and snapshot.get("reselect_initial"))
            else:
                dto["can_retry"] = bool(resume or regenerate
                                        or (dto.get("can_retry") or retry_scene) and (received or not started))
        return dto

    async def get(self, user_id, input_id):
        read_history = getattr(self.store, 'read_history', self.store.read)
        snapshot = await read_history(user_id, input_id=input_id)
        thread = snapshot.get('thread') or {}
        data = thread.get('data', {})
        if (saved_tier := _verified_saved_tier(snapshot)) and saved_tier != snapshot['tier']:
            # Only revalidate the saved optional sections and their exact witnesses.
            # No selection of new records or re-evaluation of an earlier decision.
            payload = _find(snapshot, thread['last_observation_event_id'])['payload']
            saved_map = payload.get('watashi_map_reception')
            if saved_tier == 'premium' and saved_map:
                snapshot['watashi_map_binding'] = await self._read_watashi_map(
                    user_id, snapshot, binding=saved_map['binding'], viewing_history=True)
            comparison = payload.get('kokoro_comparison')
            if saved_tier in _KOKORO_REPLY_TIERS and comparison and comparison.get('source_id'):
                snapshot['kokoro_comparison'] = await self._read_kokoro_comparison(
                    user_id, snapshot, source_id=comparison['source_id'], saved_version=comparison.get('version'),
                    previous_day_id=comparison.get('previous_day_id'), viewing_history=True)
        elif (snapshot['tier'] == data.get('started_tier') == data.get('evaluated_tier') == 'free'
                and thread.get('last_observation_event_id')
                and data.get('runtime_profile') == Q3_PROFILE and data.get('response_profile') == NATURAL_REPLY_PROFILE
                and all(data.get(key, []) == [] for key in (
                    'context_guards', 'context_feedback', 'frame_target_dependencies'))):
            # The saved read already verifies owner, tier and retention. The
            # related-context SQL returns these empty lists for Free readers.
            snapshot['context'] = {'history': [], 'feedback': [], 'frame_target_dependencies': []}
        else:
            snapshot = await self._hydrate(user_id, snapshot, viewing_history=True)
        return self._dto(snapshot, viewing_history=True)

    async def _hydrate(self, user_id, snapshot, *, fresh=False, viewing_history=False):
        snapshot = copy.deepcopy(snapshot)
        snapshot.pop('kokoro_comparison', None)
        snapshot.pop('watashi_map_binding', None)
        t = snapshot.get("thread")
        snapshot.pop("reselect_initial", None)
        if (t and not fresh and self.enforce_application_policy and self.paid_question_policy
                and t.get("user_id") == user_id and t["data"].get("response_profile") == NATURAL_REPLY_PROFILE
                and t["data"].get("started_tier") != snapshot["tier"]
                and not t.get("last_observation_event_id") and not t["issued_count"]
                and t["state"] in ("COMPLETED", "RESPONSE_FAILED")):
            snapshot["context"] = {"history": [], "feedback": [], "frame_target_dependencies": []}
            if (not withdrawal_limited() and self._writable() and self._semantic_writable(snapshot)
                    and _can_reselect_initial(snapshot) and await _retry_sources_visible(user_id, snapshot)):
                snapshot["reselect_initial"] = True
            return snapshot
        if viewing_history and t is None or (t["data"].get("runtime_profile") if t else self.runtime_profile) != Q3_PROFILE:
            return snapshot
        profile = t['data'].get('response_profile') if t is not None else self.response_profile
        if profile == NATURAL_REPLY_PROFILE:
            if snapshot['tier'] == 'premium':
                saved_map = next((event['payload']['watashi_map_reception'] for event in reversed(snapshot['events'])
                    if event['kind'] == 'OBSERVATION' and event['payload'].get('watashi_map_reception')), None)
                if saved_map:
                    snapshot['watashi_map_binding'] = await self._read_watashi_map(
                        user_id, snapshot, binding=saved_map['binding'])
            guards = None if fresh or t is None else t['data'].get('context_guards', [])
            context = snapshot.get('context') if viewing_history else None
            if t is None and snapshot['tier'] == 'free' and self.enforce_application_policy:
                # The owned initial snapshot establishes Free access. The
                # related-context RPC returns empty material for that tier,
                # and the initial commit rechecks source and access before generation.
                context = {'history': [], 'feedback': [], 'frame_target_dependencies': []}
            comparison = next((e['payload']['kokoro_comparison'] for e in snapshot['events']
                               if e['kind'] == 'OBSERVATION' and e['payload'].get('kokoro_comparison')), None)
            if snapshot['tier'] in _KOKORO_REPLY_TIERS and comparison and comparison.get('source_id'):
                comparison_read = self._read_kokoro_comparison(
                    user_id, snapshot, source_id=comparison['source_id'], saved_version=comparison.get('version'),
                    previous_day_id=comparison.get('previous_day_id'), viewing_history=viewing_history)
                if context is None:
                    context, comparison = await asyncio.gather(self.store.related_context(
                        user_id, snapshot['original']['id'], context_guards=guards), comparison_read)
                else:
                    comparison = await comparison_read
                snapshot['kokoro_comparison'] = comparison
            elif context is None:
                context = await self.store.related_context(user_id, snapshot['original']['id'], context_guards=guards)
            if guards is None and self.paid_question_policy and snapshot['tier'] in {'plus', 'premium'}:
                # The related query's UUID tie-breaker orders rows but does
                # not establish an earlier occasion. Pin only prior records.
                history = context['history']
                current_at = parse_iso_utc(snapshot['original']['created_at'])
                earlier_guards = [row['guard'] for row in history
                    if (recorded_at := parse_iso_utc(row['original']['created_at'])) is not None
                    and current_at is not None and recorded_at < current_at]
                if len(earlier_guards) != len(history):
                    context = await self.store.related_context(
                        user_id, snapshot['original']['id'], context_guards=earlier_guards)
        else:
            context = snapshot.get('context') if viewing_history else None
            if context is None:
                context = await self.store.context(user_id, snapshot['original']['id'])
        if (snapshot["tier"] in _KOKORO_REPLY_TIERS and not withdrawal_limited()
                and any(e["kind"] == "OBSERVATION" and e["payload"].get("eius_guards")
                        for e in snapshot["events"])):
            from emlis_interpretation_updates import guards as live_guards, read_context

            inputs = [h["original"]["id"] for h in context["history"]]
            context["eius_guards"] = live_guards(await read_context(user_id, inputs))
        snapshot["context"] = context
        if t and fresh:
            t["data"]["context_guards"] = [h["guard"] for h in context["history"]]
            t["data"]["context_feedback"] = [[f["frame_key"],f["version"]] for f in context["feedback"]]
            if profile == NATURAL_REPLY_PROFILE and 'frame_target_dependencies' in context:
                t['data']['frame_target_dependencies'] = context['frame_target_dependencies']
        return snapshot

    async def _read_watashi_map(self, user_id, snapshot, *, binding=None, answers=(), viewing_history=False):
        if self.watashi_map_source is None or (snapshot['tier'] != 'premium' and not (
                viewing_history and binding and _verified_saved_tier(snapshot) == 'premium')):
            return None
        try:
            kwargs = {'answers': answers} if answers else {}
            return await asyncio.wait_for(
                self.watashi_map_source(user_id, snapshot['original'], binding=binding, **kwargs),
                timeout=_WATASHI_MAP_READ_TIMEOUT)
        except (TimeoutError, HTTPException, httpx.TransportError, ValueError, KeyError, TypeError,
                AttributeError, RuntimeError):
            return None

    async def _read_kokoro_comparison(self, user_id, snapshot, *, source_id=None, saved_version=None,
                                      previous_day_id=None, viewing_history=False, selection_reply_memo=None,
                                      matching_only=False, current_reply=None, reply_history=(), initial=None):
        if self.kokoro_comparison_source is None or (snapshot['tier'] not in _KOKORO_REPLY_TIERS and not (
                viewing_history and source_id and _verified_saved_tier(snapshot) in _KOKORO_REPLY_TIERS)):
            return None
        original = snapshot['original']
        before = parse_iso_utc(original['created_at'])
        now = _now(snapshot)
        if before is None or before > now:
            return None
        history_start = None if viewing_history and source_id else history_material_window_utc(
            snapshot['tier'], now)['start_utc']
        exact_day = {'previous_day_id': previous_day_id, 'saved_version': saved_version} if previous_day_id else {}
        # Keep the prior selections that can inform the existing reception.
        # The chart reader also retains repeated selections of the current label.
        selection_scope = {}
        if matching_only:
            selection_scope['additional_reply_labels'] = frozenset()
        elif selection_reply_memo and original.get('emotions') == ['不安']:
            selection_scope['additional_reply_labels'] = _KOKORO_ANXIETY_CONTRAST
        elif selection_reply_memo and original.get('emotions') == ['喜び']:
            selection_scope['additional_reply_labels'] = _KOKORO_JOY_CONTRAST
        elif selection_reply_memo and original.get('emotions') == ['平穏']:
            selection_scope['additional_reply_labels'] = _KOKORO_RELIEF_CONTRAST
        try:
            comparison = await asyncio.wait_for(self.kokoro_comparison_source(
                user_id, before, current_record=original, history_start_utc=history_start,
                source_id=source_id, **exact_day, **selection_scope),
                timeout=_KOKORO_READ_TIMEOUT)
        except (TimeoutError, ValueError, RuntimeError, httpx.TransportError):
            return None
        if comparison:
            version, text = _kokoro_comparison_paragraph(comparison, saved_version)
            previous_day_id = comparison.get('previous_day_id')
            if previous_day_id:
                labels = 'と'.join(comparison['repeated_labels'])
                opening = f'前日の記録にも{labels}を残していましたね。'
                if saved_version in {None, _KOKORO_PREVIOUS_DAY_STRENGTH_VERSION,
                                     _KOKORO_DISTINCT_PREVIOUS_DAY_STRENGTH_VERSION}:
                    same_day, current = comparison['previous'], comparison['current']
                    yesterday = comparison.get('previous_day_selection', {})
                    prior_strengths = {label: strength for label, strength in yesterday.items() if label not in same_day}
                    # Equal same-day selections leave room for a distinct
                    # previous-day direction, while old saved wording still reopens.
                    distinct = {} if saved_version == _KOKORO_PREVIOUS_DAY_STRENGTH_VERSION else {
                        label: strength for label, strength in yesterday.items()
                        if label in same_day and same_day[label] == current.get(label) and strength != current[label]
                    }
                    directions = _kokoro_strength_directions({**prior_strengths, **distinct}, current)
                    if directions:
                        version = (_KOKORO_DISTINCT_PREVIOUS_DAY_STRENGTH_VERSION if distinct else
                                   _KOKORO_PREVIOUS_DAY_STRENGTH_VERSION)
                        opening = f'前日の記録にも{labels}があり、今回はその記録より{directions}記録していましたね。'
                text = f'{opening}{text}'
            evidence = {'version': version, 'revision': comparison['revision'],
                        'source_id': comparison['source_id'], 'text': text}
            if previous_day_id:
                evidence['previous_day_id'] = previous_day_id
            if selection_reply_memo:
                evidence['selection_reply'] = _kokoro_selection_reply(comparison, text, selection_reply_memo)
            elif current_reply and not reply_history and version == _KOKORO_STRENGTH_COMPARISON_VERSION:
                from cocolon_meaning_experience_engine.observation_voice import separate_concern
                evidence['selection_reply'] = separate_concern(original, current_reply, comparison=comparison)
            elif current_reply and not reply_history and version == _KOKORO_MIXED_STRENGTH_COMPARISON_VERSION:
                from cocolon_meaning_experience_engine.natural_reply import compared_distinct_reception
                evidence['selection_reply'] = compared_distinct_reception(original, current_reply, comparison)
            if (current_reply and not evidence.get('selection_reply') and version in (
                    _KOKORO_MIXED_STRENGTH_COMPARISON_VERSION, _KOKORO_COMBINED_STRENGTH_COMPARISON_VERSION)):
                from cocolon_meaning_experience_engine.natural_reply import receive_named_concern

                evidence['selection_reply'] = receive_named_concern(
                    original, current_reply, comparison=comparison, records=reply_history)
            if current_reply and not evidence.get('selection_reply') and version in (
                    _KOKORO_MIXED_STRENGTH_COMPARISON_VERSION, _KOKORO_COMBINED_STRENGTH_COMPARISON_VERSION):
                from cocolon_meaning_experience_engine.mixed_relief import chart
                evidence['selection_reply'] = chart(original, current_reply, comparison, STRENGTH_SCORE)
            if current_reply and reply_history and not evidence.get('selection_reply'):
                from cocolon_meaning_experience_engine.observation_voice import receive_joy, receive_timed_relief, receive_visit

                for receive in (receive_visit, receive_timed_relief, receive_joy):
                    received = receive(original, current_reply, reply_history, comparison=comparison)
                    if received:
                        evidence['selection_reply'] = received
                        break
                if initial and not evidence.get('selection_reply'):
                    from cocolon_meaning_experience_engine.kokoro_history import dated_concern, omit_graph_coda

                    if original.get('emotions') == ['不安']:
                        dated = dated_concern(evidence, comparison, *initial)
                        if dated is not evidence:
                            return dated
                    if omit_graph_coda(comparison, *initial):
                        return None
                if initial and original.get('emotions') == ['平穏']:
                    from cocolon_meaning_experience_engine.kokoro_history import declined_pair

                    # This observation already contrasts the stated reasons.
                    # Do not imply a causal link to an intensity difference.
                    if declined_pair(*initial) == initial[1]:
                        return None
            if (initial and original.get('emotions') == ['喜び'] and not evidence.get('selection_reply')
                    and version == _KOKORO_STRENGTH_COMPARISON_VERSION):
                from cocolon_meaning_experience_engine.kokoro_history import shared_joy_comparison

                evidence['selection_reply'] = shared_joy_comparison(comparison, *initial)
            return evidence
        return None

    async def _commit(self, user_id, snapshot, next_state, events, **kwargs):
        self._require_write()
        self._require_thread_write({"thread": next_state})
        result = await self.store.commit(user_id, snapshot, next_state, events, **kwargs)
        carried = {"context": snapshot["context"]} if "context" in snapshot else {}
        if result['tier'] == snapshot['tier']:
            carried.update({key: snapshot[key] for key in ('kokoro_comparison', 'watashi_map_binding') if key in snapshot})
        return {**result, **carried}


    async def start(self, user_id, input_id):
        self._require_write()
        snapshot = await self._hydrate(user_id, await self.store.read(user_id, input_id=input_id))
        if _check(snapshot):
            return self._dto(snapshot)
        return await self._admit_initial(user_id, input_id, snapshot)

    async def run_initial_job(self, user_id, input_id, *, lease_token, expected_attempt_id=None):
        """Internal worker only. The DB must check the lease on every commit.

        No implicit restart on an existing thread. Only an explicitly reclaimed
        attempt before a question or dispatch and before its original deadline can resume.
        """
        self._require_write()
        if (not self.enforce_application_policy or not self.paid_question_policy
                or self.runtime_profile != Q3_PROFILE or self.response_profile != NATURAL_REPLY_PROFILE
                or not callable(self.natural_reply_source)):
            raise ThreadStoreError("initial_worker_unavailable", 503)
        worker = copy.copy(self)
        worker.store = self.store.for_initial_job(lease_token)
        snapshot = await worker.store.read(user_id, input_id=input_id)
        t = _check(snapshot)
        if not t and expected_attempt_id is None:
            return await worker._admit_initial(user_id, input_id, await worker._hydrate(user_id, snapshot))

        paid = snapshot["tier"] in {"plus", "premium"}
        events = snapshot["events"]
        event = events[0] if len(events) == 1 else {}
        if (not t or not expected_attempt_id or t["active_attempt_id"] != expected_attempt_id
                or not t["active_operation_id"] or t["revision"] != 1 or t["state"] != "INITIALIZING"
                or t["issued_count"] or t.get("last_observation_event_id") or t.get("latest_answer_event_id")
                or t.get("current_meaning_event_id") or (not paid and snapshot["tier"] != "free")
                or t["data"].get("started_tier") != snapshot["tier"]
                or (paid and (t["data"].get("question_first") is not True
                    or t["data"].get("natural_questions_enabled") is not True
                    or t["data"].get("natural_question_policy") != NATURAL_QUESTION_POLICY))
                or t["data"].get("runtime_profile") != Q3_PROFILE
                or t["data"].get("response_profile") != NATURAL_REPLY_PROFILE
                or event.get("kind") != "OPERATION" or event.get("idempotency_key") != "initial"
                or event.get("payload") != {"status": "RUNNING", "stage": "INITIAL"}
                or event.get("attempt_id") != expected_attempt_id
                or event.get("operation_id") != t["active_operation_id"]
                or parse_iso_utc(t["processing_deadline_at"]) <= _now(snapshot) + timedelta(seconds=3)):
            raise ThreadStoreError("initial_resume_unavailable", 409)
        # _hydrate(fresh=True) works on a copy. Compare to the original
        # admission before allowing any newly selected history to be used.
        snapshot = await worker._hydrate(user_id, snapshot, fresh=paid)
        if paid and any(t["data"].get(field) != snapshot["thread"]["data"].get(field)
                        for field in ("context_guards", "context_feedback", "frame_target_dependencies")):
            raise ThreadStoreError("initial_resume_source_changed", 409)
        if (not _generation_current(snapshot)
                or admit_emlis_thread(_request(snapshot)).source_prefix_ref != t["source_prefix_ref"]):
            raise ThreadStoreError("initial_resume_source_changed", 409)
        return await worker._process(user_id, snapshot)

    def _initial_state(self, snapshot, *, thread_id=None, operation_id=None):
        t = {"id": thread_id or str(uuid4()), "state": "INITIALIZING", "issued_count": 0,
            "started_question_limit": 3 if self.runtime_profile == Q3_PROFILE and (
                snapshot["tier"] == "premium" or self.response_profile == NATURAL_REPLY_PROFILE) else 1,
            "data": {"runtime_profile": self.runtime_profile, "execution_mode": APPLICATION_EXECUTION_MODE,
                     "started_tier": snapshot["tier"],
                     "body_state": "UNAVAILABLE", "answer_assessment": "NOT_APPLICABLE"}}
        if self.semantic_profile:
            t["data"].update(semantic_profile=self.semantic_profile, execution_mode=ExecutionMode.OFFLINE_CANDIDATE.value)
        receive_questions = True
        if self.runtime_profile == Q3_PROFILE and not self.paid_question_policy:
            # The standalone/fixture runtime still supports the old policy.
            receive_questions = snapshot.get("receive_emlis_questions", True)
            if type(receive_questions) is not bool:
                raise ThreadStoreError("question_setting_unavailable")
            t["data"]["receive_emlis_questions"] = receive_questions
        if self.response_profile:
            t["data"].update(response_profile=self.response_profile, analysis_state="NOT_GENERATED")
            if self.natural_meaning_profile is not None:
                t['data']['natural_meaning_profile'] = self.natural_meaning_profile
            if self.runtime_profile == Q3_PROFILE:
                t["data"].update(natural_question_policy=NATURAL_QUESTION_POLICY,
                    natural_questions_enabled=self.paid_question_policy or (
                        self.natural_questions_enabled and receive_questions),
                    allow_current_feeling_question=True)
                if self.paid_question_policy and snapshot['tier'] in {'plus', 'premium'}:
                    # Pin the event layout. Never reinterpret a receipt from a
                    # generation that started under the earlier writer.
                    t['data']['question_first'] = True
                if (self.paid_question_policy and self.response_profile == NATURAL_REPLY_PROFILE
                        and snapshot['tier'] in {'plus', 'premium'}
                        and snapshot['original'].get('emotions') == ['自己理解']):
                    t['data']['natural_self_understanding_questions'] = True
                    t['data']['natural_self_understanding_independent_action'] = True
                if self.natural_context_update_enabled and (
                        not self.natural_context_update_paid_only or snapshot["tier"] in {"plus", "premium"}):
                    # Pin context at thread start so changing the deployment setting
                    # cannot change the prompt of an in-flight generation.
                    t["data"]["natural_context_update_enabled"] = True
        self._begin(t, snapshot, operation_id, new_sources=True)
        if self.runtime_profile == Q3_PROFILE:
            t["data"].update(context_guards=[h["guard"] for h in snapshot["context"]["history"]],
                context_feedback=[[f["frame_key"],f["version"]] for f in snapshot["context"]["feedback"]])
            if self.response_profile == NATURAL_REPLY_PROFILE and 'frame_target_dependencies' in snapshot['context']:
                t['data']['frame_target_dependencies'] = snapshot['context']['frame_target_dependencies']
        initial = {**snapshot, "thread": t}
        req = _request(initial)
        t["data"]["original_source_ref"] = req.emlis_thread.original_source_ref
        t["source_prefix_ref"] = admit_emlis_thread(req).source_prefix_ref
        return t

    async def _admit_initial(self, user_id, input_id, snapshot):
        t = self._initial_state(snapshot)
        event = _event("OPERATION", {"status": "RUNNING", "stage": "INITIAL"}, t, key="initial")
        try:
            snapshot = await self._commit(user_id, snapshot, t, [event])
        except ThreadStoreError as exc:
            if exc.code == "save_result_unknown" and t["data"].get("response_profile") == NATURAL_REPLY_PROFILE:
                # The background submit task can continue only the exact
                # initial attempt it saved, without issuing another write.
                fresh = await self.store.read(user_id, input_id=input_id)
                admitted = _check(fresh)
                saved_event = _find(fresh, event["id"])
                if (not admitted or fresh["tier"] != snapshot["tier"] or admitted["revision"] != 1
                        or any(admitted.get(key) != t[key] for key in (
                            "id", "state", "active_operation_id", "active_attempt_id", "source_prefix_ref"))
                        or not saved_event or any(saved_event.get(key) != value for key, value in event.items())):
                    raise
                snapshot = await self._hydrate(user_id, fresh)
            elif exc.status == 409:
                fresh = await self._hydrate(user_id, await self.store.read(user_id, input_id=input_id))
                if _check(fresh):
                    return self._dto(fresh)
                raise
            else:
                raise
        return await self._process(user_id, snapshot)

    def _attempt_seconds(self, t):
        if t.get("data", {}).get("response_profile") == NATURAL_REPLY_PROFILE:
            # Includes a bounded wait behind the existing Analysis GPU job.
            return 270
        if self.offline_model_attempt_seconds is None:
            return ATTEMPT_SECONDS
        from cocolon_meaning_experience_engine.emlis_semantic_admission import MODEL_PROFILE
        data = t.get("data", {})
        if (self.offline_model_attempt_seconds is not None and self.semantic_profile == MODEL_PROFILE
                and callable(self.offline_candidate_source) and not self.enforce_application_policy
                and data.get("semantic_profile") == MODEL_PROFILE
                and data.get("execution_mode") == ExecutionMode.OFFLINE_CANDIDATE.value):
            return self.offline_model_attempt_seconds
        return ATTEMPT_SECONDS

    def _begin(self, t, snapshot, operation_id=None, *, new_sources=False):
        t["active_operation_id"] = operation_id or str(uuid4())
        t["active_attempt_id"] = str(uuid4())
        t["processing_deadline_at"] = (_now(snapshot) + timedelta(seconds=self._attempt_seconds(t))).isoformat()
        t["data"].update(failure_code=None, operation_id=t["active_operation_id"], attempt_id=t["active_attempt_id"])
        if (operation_id is None or new_sources) and t['data'].get('natural_meaning_profile') == ACTIVE_MEANING_PROFILE:
            # A new generation fixes its source interpretation time. A retry
            # of the same operation keeps the original material identity.
            t['data']['natural_meaning_as_of'] = _now(snapshot).isoformat()
            t['data']['analysis_state'] = 'NOT_GENERATED'
            t['data'].pop('analysis_material', None)

    def _replay(self, snapshot, key, fingerprint):
        found = next((e for e in snapshot["events"] if e.get("idempotency_key") == key), None)
        if found:
            if found["payload"].get("request_fingerprint") != fingerprint:
                raise ThreadStoreError("idempotency_conflict", 409)
            dto = self._dto(snapshot, requested_attempt_id=found["attempt_id"])
            if snapshot["thread"]["data"]["runtime_profile"] == Q3_PROFILE:
                terminal = next((e for e in reversed(snapshot["events"]) if found["attempt_id"] and
                    e["attempt_id"] == found["attempt_id"] and e["kind"] == "OPERATION"), found)
                dto["requested_operation"] = {"idempotency_key":key, "event_id":found["id"],
                    "question_id":found["question_id"], "operation_id":found["operation_id"],
                    "attempt_id":found["attempt_id"], "status":terminal["payload"].get("status",terminal["payload"].get("reason","SAVED"))}
            return dto

    async def _process_question_admission(self, user_id, snapshot, next_state, command, *additional_events,
                                          on_answer_saved=None):
        events = [command, *additional_events]
        key = command['idempotency_key']
        fingerprint = command['payload']['request_fingerprint']

        def notify_saved(saved):
            if on_answer_saved is not None and saved['tier'] == 'plus' and command['kind'] == 'ANSWER':
                on_answer_saved(command['payload']['source']['recorded_at'])

        try:
            saved = await self._commit(user_id, snapshot, next_state, events)
        except ThreadStoreError as exc:
            recover = (exc.code == 'save_result_unknown'
                       and next_state['data'].get('response_profile') == NATURAL_REPLY_PROFILE)
            if exc.status != 409 and not recover:
                raise
            fresh = await self._hydrate(user_id, await self.store.read(user_id, thread_id=next_state['id']))
            current = _check(fresh)
            if recover:
                # A lost acknowledgment does not authorize another write.
                # Recover only the complete admission created by this call.
                for expected in events:
                    actual = _find(fresh, expected['id'])
                    if actual is None or any(actual.get(field) != value for field, value in expected.items()):
                        raise
                notify_saved(fresh)
                if (current and fresh['tier'] == snapshot['tier']
                        and current['revision'] == snapshot['thread']['revision'] + 1
                        and all(current.get(field) == next_state[field] for field in (
                            'active_operation_id', 'active_attempt_id', 'source_prefix_ref', 'state'))):
                    return await self._process(user_id, fresh)
            replay = self._replay(fresh, key, fingerprint)
            if replay:
                return replay
            raise
        notify_saved(saved)
        return await self._process(user_id, saved)

    async def answer(self, user_id, thread_id, *, question_id, expected_revision, idempotency_key,
                     answer_text, authored_at=None, on_answer_saved=None, include_in_piece=None):
        self._require_write()
        if not isinstance(answer_text, str) or len(answer_text) > MAX_ANSWER_CHARS or not has_user_text(answer_text):
            raise ThreadStoreError("answer_invalid", 422)
        snapshot = await self._hydrate(user_id, await self.store.read(user_id, thread_id=thread_id))
        t = _check(snapshot)
        self._require_thread_write(snapshot)
        # Keep old retry receipts intact. Choice is metadata on the same
        # immutable event, outside the material supplied to the model.
        choice = {}
        if include_in_piece is not None:
            if type(include_in_piece) is not bool:
                raise ThreadStoreError("invalid_piece_choice", 422)
            choice["include_in_piece"] = include_in_piece
        fingerprint = (identity("answer-request", question_id, answer_text, authored_at, choice)
                       if choice else identity("answer-request", question_id, answer_text, authored_at))
        replay = self._replay(snapshot, idempotency_key, fingerprint)
        if replay:
            return replay
        if t["revision"] != expected_revision or t["state"] != "AWAITING_ANSWER":
            raise ThreadStoreError("thread_conflict", 409)
        q = next(e for e in reversed(snapshot["events"]) if e["kind"] == "QUESTION")
        if q["question_id"] != question_id or any(e["kind"] == "ANSWER" and e["question_id"] == question_id for e in snapshot["events"]):
            raise ThreadStoreError("question_conflict", 409)
        snapshot = await self._hydrate(user_id, snapshot, fresh=True)
        t = copy.deepcopy(snapshot["thread"])
        t["state"] = "REFINING"
        self._begin(t, snapshot)
        answer_id = str(uuid4())
        t["latest_answer_event_id"] = answer_id
        source = SupplementalAnswerSource(answer_id, thread_id, question_id, q["round_index"],
            t["data"]["original_source_ref"], answer_text, _now(snapshot).isoformat(), authored_at)
        answer = _event("ANSWER", {"source": source, "request_fingerprint": fingerprint, **choice}, t,
                        key=idempotency_key, question_id=question_id, event_id=answer_id)
        t["data"].update(body_state="ANSWER_UNREFLECTED", answer_assessment="PENDING", meaning_updated=False)
        proposed = {**snapshot, "thread": t, "events": snapshot["events"] + [answer]}
        t["source_prefix_ref"] = admit_emlis_thread(_request(proposed)).source_prefix_ref
        operation = _event("OPERATION", {"status": "RUNNING", "stage": "ANSWER"}, t)
        return await self._process_question_admission(user_id, snapshot, t, answer, operation,
                                                      on_answer_saved=on_answer_saved)

    async def correct_interpretation(self, user_id, thread_id, *, target_event_id, target_text,
                                     explanation, expected_revision, idempotency_key, paid_only=False):
        self._require_write()
        if any(not isinstance(value, str) or not value.strip() or len(value) > 2000
               for value in (target_text, explanation)):
            raise ThreadStoreError("correction_fields_required", 422)
        snapshot = await self._hydrate(user_id, await self.store.read(user_id, thread_id=thread_id))
        t = _check(snapshot)
        self._require_thread_write(snapshot)
        if (paid_only or self.enforce_application_policy) and snapshot["tier"] not in _KOKORO_REPLY_TIERS:
            raise ThreadStoreError("eius_access_required", 403)
        fingerprint = identity("interpretation-correction-request", target_event_id, target_text, explanation)
        replay = self._replay(snapshot, idempotency_key, fingerprint)
        if replay:
            return replay
        dto = self._dto(snapshot)
        target = dto.get("current_observation") or dto.get("correction_target")
        if (t["revision"] != expected_revision or not dto.get("can_correct")
                or t["active_attempt_id"] or not target or target["event_id"] != target_event_id):
            raise ThreadStoreError("correction_target_changed", 409)
        base = _observation_text(snapshot, _find(snapshot, target_event_id)['payload'])
        first = base.find(target_text)
        if first < 0 or base.find(target_text, first + 1) >= 0:
            raise ThreadStoreError("correction_target_must_be_unique_excerpt", 422)
        # Recheck the saved cohort rather than selecting different history for
        # a correction of this exact reply. A changed source cannot reappear
        # through the target preview while the normal timeline hides it.
        snapshot = await self._hydrate(user_id, snapshot)
        refreshed = self._dto(snapshot)
        refreshed_target = refreshed.get('current_observation') or refreshed.get('correction_target')
        if (not refreshed_target or refreshed_target['event_id'] != target_event_id
                or _observation_text(snapshot, _find(snapshot, target_event_id)['payload']) != base):
            raise ThreadStoreError("correction_target_changed", 409)
        t = copy.deepcopy(snapshot["thread"])
        if self.natural_meaning_profile is not None:
            # A new correction is a new source/generation. Existing receipts
            # and checkpoints keep the profile with which they were created.
            t['data']['natural_meaning_profile'] = self.natural_meaning_profile
        detail_needed = _needs_correction_detail(explanation)
        t["state"] = "COMPLETED" if detail_needed else "REFINING"
        if not detail_needed:
            self._begin(t, snapshot)
        correction_id = str(uuid4())
        source = InterpretationCorrectionSource(correction_id, thread_id, t["data"]["original_source_ref"],
            target_event_id, target_text, explanation, _now(snapshot).isoformat())
        payload = {"stage": "INTERPRETATION_CORRECTION", "status": "SAVED",
            "source": source, "assessment": "NEEDS_DETAIL" if detail_needed else "UNASSESSED",
            "request_fingerprint": fingerprint}
        original = snapshot['original']
        if (t['data'].get('natural_meaning_profile') == ACTIVE_MEANING_PROFILE
                and not detail_needed and t['issued_count'] == 0 and not _corrections(snapshot)
                and target == refreshed.get('current_observation')):
            from cocolon_meaning_experience_engine.emlis_answer_update import _REPLACEMENT
            from cocolon_meaning_experience_engine.emlis_question import standalone_feeling_match
            memo = (original.get('memo') or '').strip()
            revised = _REPLACEMENT.fullmatch(explanation.strip().rstrip('。．.'))
            if (revised and revised['old'] == target_text == memo.rstrip('。．.')
                    and standalone_feeling_match(memo, original.get('memo_action') or '')):
                # Keep the policy outside the authored source whose identity
                # Emlis and Piece already share.
                payload['analysis_correction_policy'] = DIRECT_FEELING_CORRECTION_POLICY
        event = _event("OPERATION", payload, t, key=idempotency_key, event_id=correction_id)
        t["data"].update(body_state="CORRECTION_UNREFLECTED", meaning_updated=False,
            natural_response_stage="FINAL", failure_code=None,
            context_guards=[h["guard"] for h in snapshot["context"]["history"]],
            context_feedback=[[f["frame_key"], f["version"]] for f in snapshot["context"]["feedback"]])
        t['data']['analysis_state'] = 'NOT_GENERATED'
        t['data'].pop('analysis_material', None)
        t["data"].pop("continuation_question", None)
        t["current_meaning_event_id"] = None
        t["evaluated_prefix_ref"] = None
        proposed = {**snapshot, "thread": t, "events": snapshot["events"] + [event]}
        t["source_prefix_ref"] = admit_emlis_thread(_request(proposed)).source_prefix_ref
        try:
            saved = await self._commit(user_id, snapshot, t, [event])
        except ThreadStoreError as exc:
            if exc.code == "save_result_unknown":
                # A lost admission ACK is not permission to repeat the write
                # or acquire the provider twice. Read the exact saved command.
                fresh = await self._hydrate(user_id, await self.store.read(user_id, thread_id=thread_id))
                admitted = _find(fresh, correction_id)
                if not admitted or admitted["payload"] != _json(event["payload"]):
                    raise
                if (fresh["thread"].get("active_attempt_id") != t.get("active_attempt_id")
                        or fresh["thread"]["source_prefix_ref"] != t["source_prefix_ref"]):
                    return self._replay(fresh, idempotency_key, fingerprint)
                saved = fresh
            elif exc.status == 409:
                replay = self._replay(await self._hydrate(user_id, await self.store.read(
                    user_id, thread_id=thread_id)), idempotency_key, fingerprint)
                if replay:
                    return replay
                raise
            else:
                raise
        return self._dto(saved) if detail_needed else await self._process(user_id, saved)

    async def frame_feedback(self,user_id,thread_id,*,frame_ref,status,correction_text,
                             expected_revision,idempotency_key):
        self._require_write()
        if (status not in {"CONFIRMED","REJECTED","REVISED"} or (status == "REVISED") != bool(correction_text)
                or correction_text is not None and (not isinstance(correction_text,str) or not correction_text.strip() or len(correction_text)>2000)):
            raise ThreadStoreError("frame_feedback_invalid",422)
        snapshot = await self._hydrate(user_id,await self.store.read(user_id,thread_id=thread_id))
        t = _check(snapshot)
        self._require_thread_write(snapshot)
        fingerprint = identity("frame-feedback-request",frame_ref,status,correction_text)
        replay = self._replay(snapshot,idempotency_key,fingerprint)
        if replay:
            return replay
        if t["revision"] != expected_revision or t["active_attempt_id"]:
            raise ThreadStoreError("thread_conflict",409)
        frame = next((f for f in _public_frames(snapshot) if f["frame_ref"] == frame_ref),None)
        if frame is None or (status == "CONFIRMED" and frame["status"] in {"REVISED","REJECTED"}):
            raise ThreadStoreError("frame_not_available",409)
        snapshot = await self._hydrate(user_id,snapshot)
        if not _context_current(snapshot) or not any(f["frame_ref"] == frame_ref for f in _public_frames(snapshot)):
            raise ThreadStoreError("frame_source_changed",409)
        t = copy.deepcopy(snapshot["thread"])
        t["data"]["context_feedback"] = [[f["frame_key"],f["version"]] for f in snapshot["context"]["feedback"]]
        t["data"]["frame_feedback_write"] = {"frame_key":frame["frame_key"],"frame_ref":frame_ref,
            "source_emotion_id":frame["input_id"],"status":status,"correction_text":correction_text}
        payload = {"status":"FRAME_"+status,"request_fingerprint":fingerprint}
        if t['data'].get('response_profile') == NATURAL_REPLY_PROFILE:
            body = _find(snapshot, t.get('last_observation_event_id'))
            artifacts = body['payload'].get('artifact', {}).get('interpretive_frames', []) if body else []
            source = next((h for h in snapshot['context']['history']
                           if h['guard'][0] == frame['input_id']), None)
            prior = next((f for f in snapshot['context']['feedback']
                          if f['frame_key'] == frame['frame_key']), None)
            targets = [row for row in artifacts if row['frame_key'] == frame['frame_key']
                       and row['input_id'] == frame['input_id']
                       and (identity('frame-view', row['frame_ref'], prior['version'])
                            if prior else row['frame_ref']) == frame_ref]
            if source and len(targets) == 1 and targets[0].get('evidence_refs'):
                # This is exactly the text shown by FrameEditor, including a
                # previous user revision, rather than the old AI wording.
                payload['frame_feedback_target'] = dict(
                    frame_key=frame['frame_key'], frame_ref=frame_ref, input_id=frame['input_id'],
                    feedback_version=(prior['version'] if prior else 0) + 1,
                    source_guard=source['guard'], trigger=frame['trigger'],
                    received_meaning=frame['correction_text'] if frame['status'] == 'REVISED' else frame['received_meaning'],
                    displayed_status=frame['status'], evidence_refs=targets[0]['evidence_refs'])
        event = _event("OPERATION",payload,t,key=idempotency_key)
        saved = await self._commit(user_id,snapshot,t,[event])
        return self._dto(await self._hydrate(user_id,saved))

    async def action(self, user_id, thread_id, *, action, expected_revision, idempotency_key,
                     question_id=None, operation_id=None):
        self._require_write()
        snapshot = await self._hydrate(user_id, await self.store.read(user_id, thread_id=thread_id))
        t = _check(snapshot)
        self._require_thread_write(snapshot)
        fingerprint = identity("action-request", action, question_id, operation_id)
        replay = self._replay(snapshot, idempotency_key, fingerprint)
        if replay:
            return replay
        if t["revision"] != expected_revision:
            raise ThreadStoreError("thread_conflict", 409)
        t = copy.deepcopy(t)
        if action in {"skip", "stop"}:
            q = next((e for e in reversed(snapshot["events"]) if e["kind"] == "QUESTION"), None)
            if not (t["state"] == "AWAITING_CONTINUE" and action == "stop") and (
                    t["state"] != "AWAITING_ANSWER" or not q or q["question_id"] != question_id):
                raise ThreadStoreError("question_conflict", 409)
            if (t["data"].get("response_profile") == NATURAL_REPLY_PROFILE
                    and t["data"].get("natural_question_policy") == NATURAL_QUESTION_POLICY):
                snapshot = await self._hydrate(user_id, snapshot, fresh=True)
                t = copy.deepcopy(snapshot["thread"])
                body = _find(snapshot, t.get("last_observation_event_id"))
                payload = body["payload"] if body else {}
                artifact = payload.get("artifact", {})
                reuse_refined = (action == "stop" and t["state"] == "AWAITING_CONTINUE"
                    and t["data"].get("body_state") == "REFINED" and t.get("latest_answer_event_id")
                    and body and body["kind"] == "OBSERVATION" and payload.get("stage") == "REFINED"
                    and artifact.get("schema_version") == "cocolon.emlis.recipient_reply.v1"
                    and artifact.get("text") == payload.get("text")
                    and payload.get("source_prefix_ref") == t["source_prefix_ref"]
                    and payload.get("context_ref") == _context_ref(snapshot)
                    and _generation_current(snapshot)
                    and _context_current(snapshot, payload.get("context_guards", []))
                    and admit_emlis_thread(_request(snapshot)).source_prefix_ref == t["source_prefix_ref"])
                if reuse_refined:
                    # The complete answer-based reply already covers the same
                    # live sources. End the questions without reacquiring it.
                    t["data"]["natural_question_stop"] = action
                    t["data"].pop("continuation_question", None)
                else:
                    # An initial acknowledgement or stale reply still needs a
                    # final response over the currently admitted sources.
                    answered = t["data"].get("question_first") is True and t.get("latest_answer_event_id")
                    t["data"].update(natural_question_stop=action,
                                     natural_response_stage="REFINED" if answered else "FINAL")
                    t["data"].pop("continuation_question", None)
                    t["state"] = "REFINING" if t.get("latest_answer_event_id") else "INITIALIZING"
                    self._begin(t, snapshot)
                    proposed = {**snapshot, "thread": t}
                    t["source_prefix_ref"] = admit_emlis_thread(_request(proposed)).source_prefix_ref
                    event = _event("OPERATION", {"status": "RUNNING", "stage": "NATURAL_FINAL_REQUESTED",
                        "question_ending": action, "request_fingerprint": fingerprint}, t, key=idempotency_key)
                    return await self._process_question_admission(user_id, snapshot, t, event)
            t["state"] = "COMPLETED"
            if t["data"]["body_state"] == "PRE_QUESTION":
                t["data"]["body_state"] = "FINAL"
            event = _event("TERMINAL", {"reason": action, "request_fingerprint": fingerprint}, t, key=idempotency_key)
            try:
                return self._dto(await self._commit(user_id, snapshot, t, [event]))
            except ThreadStoreError as exc:
                if exc.status == 409:
                    replay = self._replay(await self._hydrate(user_id, await self.store.read(user_id, thread_id=thread_id)), idempotency_key, fingerprint)
                    if replay:
                        return replay
                raise
        if action == "continue":
            if not self._dto(snapshot)["can_continue"] or t["data"]["runtime_profile"] != Q3_PROFILE:
                raise ThreadStoreError("continue_not_available", 409)
            if not _generation_current(snapshot) or admit_emlis_thread(_request(snapshot)).source_prefix_ref != t["source_prefix_ref"]:
                raise ThreadStoreError("continue_source_changed",409)
            q = t["data"].pop("continuation_question")
            question = _event("QUESTION", q, t, question_id=q["question_id"])
            t["issued_count"] += 1
            event = _event("OPERATION", {"status": "CONTINUED", "request_fingerprint": fingerprint}, t, key=idempotency_key)
            t["state"] = "AWAITING_ANSWER"
            try:
                return self._dto(await self._commit(user_id, snapshot, t, [question, event]))
            except ThreadStoreError as exc:
                if exc.status == 409:
                    replay = self._replay(await self._hydrate(user_id, await self.store.read(user_id, thread_id=thread_id)), idempotency_key, fingerprint)
                    if replay:
                        return replay
                raise
        if action != "retry_response" or not self._dto(snapshot)["can_retry"] or operation_id != t["data"].get("operation_id"):
            raise ThreadStoreError("retry_not_available", 409)
        previous = None
        if snapshot.get("reselect_initial"):
            if question_id is not None or not _can_reselect_initial(snapshot):
                raise ThreadStoreError("retry_not_available", 409)
            previous = [t["source_prefix_ref"], _context_ref(snapshot, tier=t["data"]["started_tier"])]
            # Select the current plan's sources from scratch. No old tier,
            # source selection, writer material or previous map is carried in.
            fresh = await self._hydrate(user_id, {**snapshot, "thread": None, "events": []})
            if not await _retry_sources_visible(user_id, fresh):
                raise ThreadStoreError("retry_source_changed", 409)
            try:
                t = self._initial_state(fresh, thread_id=thread_id, operation_id=operation_id)
            except (KeyError, ValueError, TypeError) as exc:
                raise ThreadStoreError("retry_source_changed", 409) from exc
            snapshot["context"] = fresh["context"]
        elif not _generation_current(snapshot) or admit_emlis_thread(_request(snapshot)).source_prefix_ref != t["source_prefix_ref"]:
            raise ThreadStoreError("retry_source_changed",409)
        # A previously withheld self-appraisal has no earlier observation
        # or question. Its explicit retry should deliver a reply directly.
        resume_assessment = (t['state'] == 'COMPLETED'
                             and t['data'].get('failure_code') == 'safe_state_answer_owner_required')
        regenerate = previous is not None or resume_assessment or bool(self.enforce_application_policy and self.paid_question_policy
                          and t['data'].get('response_profile') == NATURAL_REPLY_PROFILE
                          and _can_regenerate_initial(snapshot))
        if regenerate and question_id is not None:
            raise ThreadStoreError("retry_not_available", 409)
        t["state"] = "REFINING" if t.get("latest_answer_event_id") else "INITIALIZING"
        if previous is None:
            self._begin(t, snapshot, operation_id)
        event = _event("OPERATION", {"status": "RUNNING", "request_fingerprint": fingerprint,
            **({"stage": "REGENERATE_INITIAL"} if regenerate else {}),
            **({"previous_plan_binding": previous} if previous else {})}, t, key=idempotency_key)
        try:
            snapshot = await self._commit(user_id, snapshot, t, [event])
        except ThreadStoreError as exc:
            if exc.status == 409:
                replay = self._replay(await self._hydrate(user_id, await self.store.read(user_id, thread_id=thread_id)), idempotency_key, fingerprint)
                if replay:
                    return replay
            raise
        return await self._process(user_id, snapshot)

    async def _semantic_candidate(self, user_id, snapshot):
        """Persist acquisition and receipt separately; interrupted acquisition is not retried."""
        from cocolon_meaning_experience_engine.preparation import CandidateReceipt
        t = snapshot["thread"]
        prefix = t["source_prefix_ref"]
        previous = [e for e in snapshot["events"] if e["kind"] == "OPERATION"
            and e["payload"].get("attempted_source_prefix_ref") == prefix]
        evaluation = next((e for e in reversed(previous) if e["payload"].get("stage") == "SEMANTIC_NOT_ADOPTED"), None)
        if evaluation:
            return snapshot, None, None, evaluation
        saved = next((e for e in reversed(previous) if e["payload"].get("stage") == "SEMANTIC_CANDIDATE_RECEIVED"), None)
        prior_event = _find(snapshot, t.get("current_meaning_event_id"))
        prior = prior_event["payload"].get("semantic_snapshot") if prior_event else None
        if saved:
            return snapshot, CandidateReceipt(**saved["payload"]["candidate_receipt"]), prior, None
        if previous:
            raise ThreadStoreError("semantic_candidate_acquisition_incomplete")
        if self.semantic_profile != t["data"].get("semantic_profile") or not self.offline_candidate_source:
            raise ThreadStoreError("semantic_candidate_source_unavailable")
        started = _event("OPERATION", {"stage":"SEMANTIC_CANDIDATE_STARTED",
            "attempted_source_prefix_ref":prefix}, t)
        snapshot = await self._commit(user_id, snapshot, copy.deepcopy(t), [started], finishing_attempt=t["active_attempt_id"])
        import inspect
        wait_seconds = None
        attempt_seconds = self._attempt_seconds(t)
        if attempt_seconds != ATTEMPT_SECONDS:
            # Only the explicit private model profile gets a longer attempt.
            # Leave 30 seconds for receipt, meaning and body commits. The
            # server-returned clock also accounts for the STARTED commit.
            wait_seconds = min(attempt_seconds - 30,
                (parse_iso_utc(t["processing_deadline_at"]) - _now(snapshot)).total_seconds() - 30)
            if wait_seconds <= 0:
                raise ThreadStoreError("semantic_candidate_acquisition_incomplete")
        candidate = self.offline_candidate_source(_request(snapshot), prior)
        if inspect.isawaitable(candidate):
            if wait_seconds is None:
                candidate = await candidate
            else:
                try:
                    candidate = await asyncio.wait_for(candidate, timeout=wait_seconds)
                except TimeoutError:
                    # STARTED remains authoritative: an absent response does
                    # not permit another provider acquisition. External
                    # CancelledError still reaches the existing worker path.
                    raise ThreadStoreError("semantic_candidate_acquisition_incomplete") from None
        # A synchronous source keeps its existing behavior; it cannot be
        # interrupted by wait_for. SQL still rejects every expired commit.
        if type(candidate) is not CandidateReceipt:
            raise ValueError("semantic_candidate_receipt_required")
        t = snapshot["thread"]
        event = _event("OPERATION", {"stage":"SEMANTIC_CANDIDATE_RECEIVED",
            "attempted_source_prefix_ref":prefix, "candidate_receipt":asdict(candidate)}, t)
        snapshot = await self._commit(user_id, snapshot, copy.deepcopy(t), [event], finishing_attempt=t["active_attempt_id"])
        return snapshot, candidate, prior, None

    async def _semantic_unadopted(self, user_id, snapshot, decision, code, receipt):
        t = copy.deepcopy(snapshot["thread"])
        prior = _find(snapshot, t.get("current_meaning_event_id"))
        event = _event("OPERATION", {"stage":"SEMANTIC_NOT_ADOPTED", "semantic_profile":t["data"]["semantic_profile"],
            "attempted_source_prefix_ref":t["source_prefix_ref"],
            "prior_active_snapshot_ref":prior["payload"].get("snapshot_ref") if prior else None,
            "decision":decision, "reason_codes":[code], "candidate_receipt":asdict(receipt) if receipt else None}, t)
        t["data"].update(semantic_evaluation_ref=event["id"], answer_assessment="UNRESOLVED" if t.get("latest_answer_event_id") else "NOT_APPLICABLE", meaning_updated=False)
        snapshot = await self._commit(user_id, snapshot, t, [event], finishing_attempt=t["active_attempt_id"])
        return await self._finish(user_id, snapshot, body_state="ANSWER_UNREFLECTED" if t.get("latest_answer_event_id") else "UNAVAILABLE",
            state="COMPLETED")

    @staticmethod
    def _natural_receipt(snapshot, stage):
        t = snapshot["thread"]
        purpose = t["data"].get("natural_response_stage", "FINAL")
        return next((e for e in reversed(snapshot["events"]) if e["kind"] == "OPERATION"
            and e["payload"].get("stage") == stage
            and e["payload"].get("source_prefix_ref") == t["source_prefix_ref"]
            and e["payload"].get("context_ref") == _context_ref(snapshot)
            and e["payload"].get("response_stage", "FINAL") == purpose), None)

    async def _prepare_natural_question(self, user_id, snapshot):
        """Reuse the source-bound question/update owners, without an old author.

        Unsupported initial prose remains a natural reply, not a compulsory
        finite checkpoint or an invented question. A persisted answer, on the
        other hand, is rebound to its actual issued question by the existing
        update owner before a new meaning checkpoint is committed.
        """
        t = snapshot["thread"]
        if t["data"].get("natural_question_policy") != NATURAL_QUESTION_POLICY:
            return snapshot, None, None
        from cocolon_meaning_experience_engine.emlis_question import (
            original_meaning_plan, question_candidate)
        request = _request(snapshot)
        admitted = admit_emlis_thread(request)

        def can_ask_question():
            return (t["data"].get("natural_questions_enabled", True)
                    and not t["data"].get("natural_question_stop")
                    and t["issued_count"] < question_limit(t, snapshot["tier"],
                                                          application=self.paid_question_policy))

        prepared = None
        if admitted.answers:
            from cocolon_meaning_experience_engine.emlis_answer_update import (
                prepare_emlis_meaning, build_updated_grounded_plan)
            saved = _find(snapshot, t.get("current_meaning_event_id"))
            checkpoint_ref = (saved["payload"]["checkpoint_id"] if saved and
                t.get("evaluated_prefix_ref") == t["source_prefix_ref"] else None)
            prepared = await asyncio.to_thread(prepare_emlis_meaning,
                _request(snapshot, checkpoint_ref=checkpoint_ref))
            checkpoint = _json(prepared.checkpoint)
            if checkpoint_ref is not None:
                if saved["payload"] != checkpoint:
                    raise ValueError("natural_answer_checkpoint_changed")
            else:
                next_thread = copy.deepcopy(t)
                event = _event("MEANING_UPDATE", checkpoint, next_thread)
                update = prepared.checkpoint.answer_update
                next_thread.update(current_meaning_event_id=event["id"],
                    evaluated_prefix_ref=prepared.checkpoint.source_prefix_ref)
                next_thread["data"].update(evaluated_tier=snapshot["tier"],
                    answer_assessment=prepared.checkpoint.assessment_status,
                    meaning_updated=bool(update and update.updates),
                    body_state="MEANING_UPDATED_BODY_UNAVAILABLE" if update and update.updates
                        else "ANSWER_UNREFLECTED")
                snapshot = await self._commit(user_id, snapshot, next_thread, [event],
                    finishing_attempt=t["active_attempt_id"])
                t = snapshot["thread"]
            if prepared.checkpoint.assessment_status != "RESOLVED":
                return snapshot, None, prepared
            plan = await asyncio.to_thread(build_updated_grounded_plan, prepared)
        else:
            if not can_ask_question():
                return snapshot, None, None
            # Source/Safety admission has already succeeded in the caller.
            # This optional old finite adapter cannot manufacture a missing
            # dimension from a parser failure or block ordinary free prose.
            try:
                plan = await asyncio.to_thread(original_meaning_plan, admitted)
            except Exception:
                return snapshot, None, None
        if not can_ask_question():
            return snapshot, None, prepared
        try:
            decision, question = await asyncio.to_thread(question_candidate,
                prepared.thread if prepared is not None else admitted, plan,
                parent_request_id=request.request_id,
                # New threads can read the current feeling on any plan. Keep
                # the original decision for a thread already in progress.
                allow_affect_question=t["data"].get("allow_current_feeling_question",
                    t["data"].get("natural_context_update_enabled") is True),
                allow_unspecified_concern=t["data"].get("natural_response_stage") != "FINAL",
                allow_self_understanding=t['data'].get('natural_self_understanding_questions') is True,
                # An already acquired final reply was not written to open a question.
                allow_independent_self_understanding_action=(t['data'].get('natural_self_understanding_independent_action') is True
                    and t['data'].get('natural_response_stage') != 'FINAL'),
                allow_earlier_self_understanding_quote=t["data"].get("natural_response_stage") != "FINAL")
        except Exception:
            if prepared is not None:
                raise
            return snapshot, None, None
        return snapshot, question if decision.disposition == "ASK" else None, prepared

    async def _process_natural(self, user_id, snapshot):
        from cocolon_meaning_experience_engine.natural_reply import (
            ARTIFACT_SCHEMA, NaturalReply, NaturalReplyError, prepare_natural_reply, validate_reply,
            preserve_bound_answer_attendance, preserve_bound_answer_concern, preserve_bound_answer_frequency,
            preserve_bound_invitation_sadness_answer,
            preserve_bound_answer_obstruction,
            preserve_bound_answer_route_observation,
            preserve_bound_answer_sign_removal, preserve_bound_distress_answer,
            preserve_answered_contrast_follow, preserve_bound_received_answer_reception,
            receive_initial_observation, receive_initial_separate_appraisals, receive_plus_practice_steps, repeated_initial_choice_in_map,
            preserve_distinct_received_answer_occasions,
            receive_distinct_appraisal_reason,
            preserve_plus_initial_separate_action,
            preserve_plus_open_experience_reason,
            premium_decision_text, preserve_premium_decision, preserve_received_answer_reason,
            preserve_received_answers_with_separate_action, preserve_received_contrast_pairs,
            preserve_received_choice_with_history, preserve_received_opening_with_separate_action, _receive_answered_feelings_in_scope,
            preserve_standalone_feeling_reception,
            preserve_unspecified_concern_opening,
            CORRECTED_SOURCE_CONTEXT_VERSION, DIRECT_FEELING_CORRECTION_CONTEXT_VERSION,
            DIRECT_FEELING_CORRECTION_CONTEXT_VERSIONS, INITIAL_STANDALONE_FEELING_CONTEXT_VERSION,
            FIRST_SKIPPED_DISTRESS_CONTEXT_VERSION,
            INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION, INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSIONS,
            ISSUED_ANSWER_RECEPTION_VERSION,
            QWEN_9B_NATURAL_ALIAS,
            CURRENT_RECEPTION_VOICE_VERSION, FREE_SOURCE_BOUND_VOICE_VERSION, RECIPIENT_VOICE_VERSION, RECIPIENT_VOICE_VERSIONS,
            compact_free_initial_source, standard_free_initial_pair_source,
            DISTINCT_FIELDS_PROJECTION, project_distinct_feeling_fields,
            PAID_RECEIVED_ANSWER_CONTEXT_VERSION,
            RECEIVED_ANSWER_CONTEXT_VERSION, SCOPED_FEELING_ANSWER_CONTEXT_VERSION,
            SCOPED_FEELING_ANSWER_CIRCUMSTANCE_CONTEXT_VERSION, SCOPED_FEELING_ANSWER_HISTORY_CONTEXT_VERSION,
            SCOPED_FEELING_ANSWER_TOPIC_CONTEXT_VERSION, SCOPED_FEELING_ANSWER_OBSERVATION_CONTEXT_VERSION,
            SCOPED_INITIAL_HISTORY_CONTEXT_VERSIONS, SCOPED_INITIAL_HISTORY_FOLLOW_CONTEXT_VERSION,
            SCOPED_INITIAL_HISTORY_DECISION_CONTEXT_VERSION, SCOPED_INITIAL_HISTORY_CAUSAL_CONTEXT_VERSION,
            FREE_SELF_UNDERSTANDING_CONTEXT_VERSION, PLUS_SELF_UNDERSTANDING_OPENING_CONTEXT_VERSION,
            SCOPED_SELF_UNDERSTANDING_CONTEXT_VERSIONS,
            SELF_UNDERSTANDING_CONTEXT_VERSION, SELF_UNDERSTANDING_CONTEXT_VERSIONS,
            SOURCE_CONTEXT_VERSION, UNSPECIFIED_CONCERN_CONTEXT_VERSION,
            build_natural_reply_messages, prepare_self_understanding_question_recovery,
            preserve_self_understanding_after_skip, preserve_self_understanding_answer_condition,
            preserve_self_understanding_opening_time)
        from cocolon_meaning_experience_engine.emlis_question import (
            PERSONAL_EXPERIENCE_REASON, PERSONAL_FEELING_CIRCUMSTANCE, PERSONAL_SELF_UNDERSTANDING_FOCUS,
            PERSONAL_UNSPECIFIED_CONCERN, unspecified_concern_focus,
        )
        from cocolon_meaning_experience_engine.natural_reply_meaning import (
            SCHEMA as MEANING_REVIEW_SCHEMA, compare_reply_meaning)
        t = snapshot["thread"]
        correcting = bool(_corrections(snapshot))
        current_only = (t['data'].get('natural_question_stop') == 'skip' and t['issued_count'] == 1
                        and not t.get('latest_answer_event_id') and not correcting)
        if current_only:
            # An in-flight skip from an older version must retain its original
            # writer identity. New skips confine both triage and writing.
            skip_receipt = (self._natural_receipt(snapshot, 'NATURAL_REPLY_RECEIVED')
                            or self._natural_receipt(snapshot, 'NATURAL_REPLY_CALL_STARTED'))
            current_only = skip_receipt is None or skip_receipt['payload'].get('first_skip_current_only') is True
        # Admit and triage before consulting the optional question adapter.
        material, safety = prepare_natural_reply(_request(snapshot), current_only=current_only)
        if material.source_prefix_ref != t["source_prefix_ref"]:
            raise ValueError("natural_reply_source_changed")
        if not safety.normal_observation_allowed:
            # Non-emergency self-denial has its own owner, distinct from
            # support/emergency. Neither is sent to the ordinary provider.
            if safety.safe_state_answer_allowed:
                text = receive_self_appraisal(json.loads(material.material_json), safety)
                if text:
                    # Keep the existing SAFETY exclusion from Piece and analysis.
                    # This is an authored-source reception, not a model receipt.
                    observation = _event("OBSERVATION", {
                        "text": text, "artifact": {"schema_version": SELF_APPRAISAL_SCHEMA},
                        "stage": "CORRECTED" if correcting else "REFINED" if t.get("latest_answer_event_id") else "INITIAL",
                        "source_prefix_ref": t["source_prefix_ref"], "context_ref": _context_ref(snapshot),
                        "context_guards": t["data"].get("context_guards", []),
                    }, t)
                    if t.get("latest_answer_event_id"):
                        snapshot = copy.deepcopy(snapshot)
                        snapshot["thread"]["data"].update(answer_assessment="NOT_APPLICABLE", meaning_updated=False)
                    return await self._finish(user_id, snapshot, body_state="SAFETY", state="COMPLETED",
                                              observation=observation)
            code = "safe_state_answer_owner_required" if safety.safe_state_answer_allowed else "separate_safety_owner_required"
            return await self._finish(user_id, snapshot, body_state="UNAVAILABLE", state="COMPLETED", failure=code)
        regenerating = _regenerating(snapshot)
        if correcting or regenerating:
            # A retry of a failed FINAL must not introduce a new question.
            # Free-form correction is not a finite answer checkpoint or a new question.
            next_question, prepared_meaning = None, None
        else:
            snapshot, next_question, prepared_meaning = await self._prepare_natural_question(user_id, snapshot)
        t = snapshot["thread"]
        question_first = t["data"].get("question_first") is True
        if next_question is not None and question_first:
            # The safety, evidence and answer checkpoint checks above are
            # required even when no writer is invoked. Publish the question
            # atomically, without a provisional observation or model receipt.
            if t.get("latest_answer_event_id"):
                pending = copy.deepcopy(snapshot)
                pending["thread"]["data"]["continuation_question"] = _json(next_question)
                return await self._finish(user_id, pending, body_state="PRE_QUESTION",
                                          state="AWAITING_CONTINUE")
            question = _event("QUESTION", next_question, t, question_id=next_question.question_id)
            return await self._finish(user_id, snapshot, body_state="PRE_QUESTION",
                                      state="AWAITING_ANSWER", question=question)
        response_stage = ("FINAL" if correcting or (t["data"].get("natural_question_stop") and not question_first) else
            "REFINED" if t.get("latest_answer_event_id") else
            "PRE_QUESTION" if next_question else "FINAL")
        if (self.paid_question_policy and response_stage == "FINAL"
                and t["data"].get("natural_response_stage") == "PRE_QUESTION"
                and (self._natural_receipt(snapshot, "NATURAL_REPLY_RECEIVED")
                     or self._natural_receipt(snapshot, "NATURAL_REPLY_CALL_STARTED"))):
            # Finish a previously started writer operation under its saved
            # stage without issuing a question outside today's plan budget.
            response_stage = "PRE_QUESTION"
        snapshot = copy.deepcopy(snapshot)
        snapshot["thread"]["data"]["natural_response_stage"] = response_stage
        t = snapshot["thread"]
        received = self._natural_receipt(snapshot, "NATURAL_REPLY_RECEIVED")
        started = None if regenerating else self._natural_receipt(snapshot, "NATURAL_REPLY_CALL_STARTED")
        prior = received or started
        thread_request = _request(snapshot)
        # A later skip keeps the full issued timeline, but the single reply
        # must have the same source and scope as stopping after the last answer.
        # Preserve the previous writer's identity for already open legacy turns.
        reply_rounds = len(thread_request.emlis_thread.answers) if question_first else t['issued_count']
        if question_first and response_stage == 'REFINED' and 0 < reply_rounds < t['issued_count']:
            from cocolon_meaning_experience_engine.emlis_answer_update import q3_answer_prefix_control
            thread_request = replace(thread_request,
                emlis_thread=q3_answer_prefix_control(thread_request.emlis_thread, reply_rounds))
        scope = _ObservationScope.admitted(snapshot)
        premium_self_understanding = (
            scope.premium
            and t['data'].get('natural_self_understanding_questions') is True
            and ((next_question is not None and next_question.decision.target_kind == PERSONAL_SELF_UNDERSTANDING_FOCUS)
                 or any(question.decision.target_kind == PERSONAL_SELF_UNDERSTANDING_FOCUS for question in
                        thread_request.emlis_thread.question_control_context.issued_questions)))
        if prior is not None:
            context_version = prior["payload"].get("writer_context_version")
        elif (not correcting and self.paid_question_policy
              and scope.tier
              and t['data'].get('natural_meaning_profile') == ACTIVE_MEANING_PROFILE
              and snapshot['original'].get('emotions') == ['自己理解']):
            free_initial = (scope.tier == 'free'
                            and response_stage == 'FINAL' and not t['issued_count']
                            and not t.get('latest_answer_event_id') and not t['data'].get('natural_question_stop'))
            if free_initial:
                context_version = FREE_SELF_UNDERSTANDING_CONTEXT_VERSION
            elif (response_stage == 'PRE_QUESTION' and next_question is not None
                    and next_question.decision.target_kind == PERSONAL_SELF_UNDERSTANDING_FOCUS
                    and scope.paid and (not scope.premium or not snapshot['context']['history'])
                    and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS):
                context_version = PLUS_SELF_UNDERSTANDING_OPENING_CONTEXT_VERSION
            else:
                context_version = SELF_UNDERSTANDING_CONTEXT_VERSION
        elif not correcting and unspecified_concern_focus(snapshot["original"]):
            context_version = UNSPECIFIED_CONCERN_CONTEXT_VERSION
        elif t["data"].get("natural_context_update_enabled") is True:
            context_version = (CORRECTED_SOURCE_CONTEXT_VERSION if correcting
                               else PAID_RECEIVED_ANSWER_CONTEXT_VERSION)
        else:
            context_version = None
        if context_version not in {None, SOURCE_CONTEXT_VERSION, CORRECTED_SOURCE_CONTEXT_VERSION,
                                   *SELF_UNDERSTANDING_CONTEXT_VERSIONS,
                                   RECEIVED_ANSWER_CONTEXT_VERSION, PAID_RECEIVED_ANSWER_CONTEXT_VERSION,
                                   ISSUED_ANSWER_RECEPTION_VERSION, BOUND_ANSWER_FOLLOW_CONTEXT_VERSION,
                                   UNSPECIFIED_CONCERN_CONTEXT_VERSION, SCOPED_FEELING_ANSWER_CONTEXT_VERSION,
                                   SCOPED_FEELING_ANSWER_HISTORY_CONTEXT_VERSION,
                                   SCOPED_FEELING_ANSWER_CIRCUMSTANCE_CONTEXT_VERSION,
                                   SCOPED_FEELING_ANSWER_TOPIC_CONTEXT_VERSION,
                                   SCOPED_FEELING_ANSWER_OBSERVATION_CONTEXT_VERSION,
                                   *SCOPED_INITIAL_HISTORY_CONTEXT_VERSIONS,
                                   FIRST_SKIPPED_DISTRESS_CONTEXT_VERSION,
                                   INITIAL_STANDALONE_FEELING_CONTEXT_VERSION, *INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSIONS,
                                   *DIRECT_FEELING_CORRECTION_CONTEXT_VERSIONS}:
            raise NaturalReplyError('natural_reply_writer_identity_changed')
        direct_version = (context_version if context_version in DIRECT_FEELING_CORRECTION_CONTEXT_VERSIONS
                          else DIRECT_FEELING_CORRECTION_CONTEXT_VERSION)
        initial_follow_version = None
        if context_version in INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSIONS:
            initial_follow_version = context_version
        # One isolated feeling cannot stand for another selected emotion.
        # Previously dispatched receipts still use their saved version above.
        elif (prior is None and self.initial_observation_follow_enabled
                and len(snapshot['original'].get('emotions') or ()) == 1
                and not _split_degree_word(snapshot['original'].get('memo') or '')
                and not _shared_reaction_before_feeling(snapshot['original'].get('memo') or '')
                and not (snapshot['tier'] == 'free' and response_stage == 'FINAL'
                         and _result_beside_feeling(snapshot['original']))
                and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS):
            initial_follow_version = INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION
        # Old follow-ups could rely on an observation already shown to the
        # user. A first and only reply must receive the original fields and
        # the answered question(s) together, even for a very short answer.
        full_reply = question_first and response_stage == 'REFINED'
        use_issued_answer_reception = (context_version == ISSUED_ANSWER_RECEPTION_VERSION
            or (not full_reply and prior is None and context_version == PAID_RECEIVED_ANSWER_CONTEXT_VERSION
                and t['data'].get('started_tier') in {'plus', 'premium'}
                and t.get('latest_answer_event_id') and not correcting
                and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS))
        use_first_skipped_distress = (context_version == FIRST_SKIPPED_DISTRESS_CONTEXT_VERSION
            or (prior is None and t['data'].get('natural_question_stop') == 'skip'
                and scope.paid
                and t['issued_count'] == 1 and not t.get('latest_answer_event_id') and not correcting
                and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS))
        # The opening receives the current feeling while the question asks for its circumstance.
        paid_question_opening = (self.paid_question_policy and response_stage == 'PRE_QUESTION'
            and scope.paid
            and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS)
        new_paid_answer = (prior is None and context_version == PAID_RECEIVED_ANSWER_CONTEXT_VERSION
            and self.paid_question_policy and response_stage == 'REFINED'
            and reply_rounds == 1 and scope.paid
            and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS)
        material, safety = prepare_natural_reply(thread_request, response_stage=response_stage,
            bind_writer_context=context_version is not None,
            self_understanding_context_version=(context_version
                if context_version in SELF_UNDERSTANDING_CONTEXT_VERSIONS else None),
            include_corrected_circumstance=context_version == CORRECTED_SOURCE_CONTEXT_VERSION,
            include_received_answer=not full_reply and context_version in {
                RECEIVED_ANSWER_CONTEXT_VERSION, PAID_RECEIVED_ANSWER_CONTEXT_VERSION},
            include_paid_received_answer=context_version == PAID_RECEIVED_ANSWER_CONTEXT_VERSION,
            include_direct_feeling_correction=(context_version in DIRECT_FEELING_CORRECTION_CONTEXT_VERSIONS
                or (prior is None and context_version == CORRECTED_SOURCE_CONTEXT_VERSION)),
            include_initial_standalone_feeling=(context_version == INITIAL_STANDALONE_FEELING_CONTEXT_VERSION
                or (prior is None and context_version == PAID_RECEIVED_ANSWER_CONTEXT_VERSION
                    and (paid_question_opening or (response_stage == 'FINAL'
                        and t['data'].get('started_tier') in {'plus', 'premium'})))),
            initial_observation_follow_context_version=initial_follow_version,
            use_issued_answer_reception=use_issued_answer_reception,
            use_first_skipped_distress=use_first_skipped_distress,
            scope_unspecified_concern=context_version == UNSPECIFIED_CONCERN_CONTEXT_VERSION,
            scope_feeling_answer=(new_paid_answer or context_version in {
                SCOPED_FEELING_ANSWER_CONTEXT_VERSION, SCOPED_FEELING_ANSWER_HISTORY_CONTEXT_VERSION,
                SCOPED_FEELING_ANSWER_CIRCUMSTANCE_CONTEXT_VERSION, SCOPED_FEELING_ANSWER_TOPIC_CONTEXT_VERSION,
                SCOPED_FEELING_ANSWER_OBSERVATION_CONTEXT_VERSION}),
            scope_feeling_answer_history=(new_paid_answer or context_version in {
                SCOPED_FEELING_ANSWER_HISTORY_CONTEXT_VERSION, SCOPED_FEELING_ANSWER_CIRCUMSTANCE_CONTEXT_VERSION,
                SCOPED_FEELING_ANSWER_TOPIC_CONTEXT_VERSION, SCOPED_FEELING_ANSWER_OBSERVATION_CONTEXT_VERSION}),
            scope_feeling_answer_circumstance=(new_paid_answer or context_version in {
                SCOPED_FEELING_ANSWER_CIRCUMSTANCE_CONTEXT_VERSION, SCOPED_FEELING_ANSWER_TOPIC_CONTEXT_VERSION,
                SCOPED_FEELING_ANSWER_OBSERVATION_CONTEXT_VERSION}),
            scope_feeling_answer_topic=(new_paid_answer or context_version in {
                SCOPED_FEELING_ANSWER_TOPIC_CONTEXT_VERSION, SCOPED_FEELING_ANSWER_OBSERVATION_CONTEXT_VERSION}),
            scope_feeling_answer_observation=(new_paid_answer
                or context_version == SCOPED_FEELING_ANSWER_OBSERVATION_CONTEXT_VERSION),
            scope_initial_history=(context_version if context_version in SCOPED_INITIAL_HISTORY_CONTEXT_VERSIONS
                else SCOPED_INITIAL_HISTORY_CAUSAL_CONTEXT_VERSION if (
                    prior is None and context_version == PAID_RECEIVED_ANSWER_CONTEXT_VERSION
                    and self.paid_question_policy and response_stage == 'FINAL' and t['issued_count'] == 0
                    and not t.get('latest_answer_event_id') and not t['data'].get('natural_question_stop')
                    and scope.paid
                    and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS) else None),
            current_only=current_only,
            bind_answer_follow=(context_version == BOUND_ANSWER_FOLLOW_CONTEXT_VERSION
                or (not full_reply and prior is None and t.get('latest_answer_event_id') is not None and not correcting
                    and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS)),
            direct_feeling_correction_context_version=direct_version,
            prepared_meaning=prepared_meaning,
            meaning_profile=t['data'].get('natural_meaning_profile'), owner_scope=user_id,
            original_record=snapshot['original'], as_of=t['data'].get('natural_meaning_as_of'))
        writer_material = json.loads(material.writer_material_json) if material.writer_material_json else {}
        writer_context = writer_material.get('source_context_version')
        voice_version = prior["payload"].get("recipient_voice_version") if prior else RECIPIENT_VOICE_VERSION
        free_reception = (writer_context is None and snapshot['tier'] == 'free' and response_stage == 'FINAL'
            and not t['issued_count'] and not t.get('latest_answer_event_id') and not t['data'].get('natural_question_stop'))
        concern_reception = (writer_context == UNSPECIFIED_CONCERN_CONTEXT_VERSION and scope.paid
            and response_stage in {'PRE_QUESTION', 'REFINED'})
        if (prior is None and self.paid_question_policy and material.meaning_profile is not None and not correcting
                and scope.tier and (free_reception or concern_reception)
                and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS):
            voice_version = CURRENT_RECEPTION_VOICE_VERSION
            if (free_reception and self.concise_free_initial_reply
                    and compact_free_initial_source(snapshot['original'])):
                voice_version = FREE_SOURCE_BOUND_VOICE_VERSION
        if voice_version is not None and voice_version not in RECIPIENT_VOICE_VERSIONS:
            raise NaturalReplyError("natural_reply_writer_identity_changed")
        name_call = ""
        if voice_version:
            if prior:
                name_call = prior["payload"].get("recipient_display_name_call", "")
            elif self.recipient_display_name_source is not None:
                try:
                    name = await asyncio.wait_for(self.recipient_display_name_source(user_id), timeout=2.0)
                    name_call = display_name_call(name, honorific="さん")
                    if any(mark in name_call for mark in ("?", "？", "<think>", "</think>", "```")):
                        name_call = ""
                except (TimeoutError, ValueError):
                    pass
        concern_anchor = None
        if (prior is None and concern_reception and voice_version == CURRENT_RECEPTION_VOICE_VERSION
                and response_stage == 'PRE_QUESTION' and next_question is not None
                and next_question.decision.target_kind == PERSONAL_UNSPECIFIED_CONCERN):
            concern = unspecified_concern_focus(snapshot['original'])
            if concern and concern[2] == next_question.prompt_private:
                concern_anchor = concern[0]
        paid_feeling_opening = (prior is None and paid_question_opening and next_question is not None
            and next_question.decision.target_kind == PERSONAL_FEELING_CIRCUMSTANCE)
        if (writer_context in SCOPED_SELF_UNDERSTANDING_CONTEXT_VERSIONS
                or writer_context in SCOPED_INITIAL_HISTORY_CONTEXT_VERSIONS):
            # The writer can exclude a retrieved record whose only overlap is
            # a common ending or appraisal. Use the records it actually saw.
            has_reply_history = any(record['scope'] == 'PAST_RECORD' for record in writer_material['records'])
        else:
            has_reply_history = bool(json.loads(material.material_json)['past_user_records'])
        paid_initial_reply = (
            self.paid_question_policy and not correcting
            and scope.paid
            and response_stage == 'FINAL' and not t['issued_count']
            and not t.get('latest_answer_event_id') and not t['data'].get('natural_question_stop')
        )
        self_understanding_recovery = None
        if (prior is None and self.paid_question_policy and not correcting
                and scope.paid
                and writer_context in {SELF_UNDERSTANDING_CONTEXT_VERSION, PLUS_SELF_UNDERSTANDING_OPENING_CONTEXT_VERSION}
                and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS
                and ((response_stage == 'FINAL' and not t['issued_count'] and has_reply_history)
                     or (response_stage == 'PRE_QUESTION' and next_question is not None)
                     or (response_stage == 'REFINED' and prepared_meaning is not None) or current_only)):
            self_understanding_recovery = prepare_self_understanding_question_recovery(
                material, pending_question=next_question if response_stage == 'PRE_QUESTION' else None,
                prepared_answer=prepared_meaning, first_skip=current_only)
        # Premium can keep a refined body after Stop. Check it at acquisition,
        # when the only allowed question is the separately issued one.
        premium_question_recovery = (prior is None and self.paid_question_policy and not correcting
            and scope.premium
            and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS)
        # An extra question inside the provider text can invalidate the draft
        # before the normal decision renderer sees it. Only prepare a replacement
        # for a full sequence of bound answers, never for a skipped question.
        decision_recovery = None
        if (premium_question_recovery and response_stage == 'REFINED' and writer_context == SOURCE_CONTEXT_VERSION
                and not writer_material.get('history_line') and prepared_meaning is not None
                and reply_rounds in (2, 3) and len(prepared_meaning.thread.answers) == reply_rounds):
            decision_recovery = premium_decision_text(material, prepared_meaning)
        paid_answer_question_recovery = (prior is None and self.paid_question_policy and not correcting
            and scope.paid and response_stage == 'REFINED'
            and reply_rounds == 1 and t.get('latest_answer_event_id')
            # Self-understanding uses its own recovery to keep a reported
            # wish attached to the speaker of the answer.
            and snapshot['original'].get('emotions') != ['自己理解']
            and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS)
        material = replace(material, recipient_voice_version=voice_version, recipient_display_name_call=name_call,
            standard_free_initial_pair=(prior is None and free_reception and not current_only
                and not correcting and not has_reply_history and voice_version == CURRENT_RECEPTION_VOICE_VERSION
                and standard_free_initial_pair_source(snapshot['original'])),
            # Scheduling flags belong to the GPU transport, not to the shared writing rules.
            plus_initial_pair=(prior is None and scope.tier == 'plus' and (paid_initial_reply or paid_question_opening)
                and not correcting and not t['issued_count'] and not t.get('latest_answer_event_id')
                and not t['data'].get('natural_question_stop')
                and writer_context in {SOURCE_CONTEXT_VERSION, SCOPED_INITIAL_HISTORY_FOLLOW_CONTEXT_VERSION}
                and '自己理解' not in (snapshot['original'].get('emotions') or ())),
            pre_question_concern_anchor=concern_anchor,
            pre_question_standalone_feeling=(paid_feeling_opening
                and writer_context == INITIAL_STANDALONE_FEELING_CONTEXT_VERSION),
            recover_trailing_question=((paid_initial_reply and not has_reply_history)
                or (prior is None and paid_question_opening and next_question is not None)
                or paid_answer_question_recovery),
            self_understanding_question_recovery=self_understanding_recovery,
            premium_decision_question_recovery=decision_recovery,
            recover_question_in_final_reply=(premium_question_recovery or (prior is None and response_stage == 'FINAL'
                and (paid_initial_reply or current_only)
                and self.paid_question_policy and scope.paid
                and (snapshot['original'].get('emotions') != ['自己理解']
                     or (current_only and self_understanding_recovery is not None))
                and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS)))
        writer_identity = ({"recipient_voice_version": voice_version, "recipient_display_name_call": name_call}
                           if voice_version else {})
        # A receipt in progress must replay its exact original writer messages.
        if prior is None or prior['payload'].get('observation_style') == 'polite.v1':
            material = replace(material, polite_observation=True)
            writer_identity['observation_style'] = 'polite.v1'
        # The standard writer also handles Free. Keep already dispatched
        # requests byte-for-byte stable, including when a receipt is resumed.
        if (prior is not None and prior['payload'].get('free_turn') == 'brief.v1') or (
                prior is None and free_reception and not current_only and not correcting
                and not has_reply_history and voice_version == CURRENT_RECEPTION_VOICE_VERSION
                and snapshot['original'].get('emotions') != ['自己理解']):
            material = replace(material, brief_free_turn=True)
            writer_identity['free_turn'] = 'brief.v1'
        # The message digest covers serialized key order. Old operations have
        # no projection version and must reconstruct the original wire bytes.
        saved_projection = prior is not None and 'writer_projection_version' in prior['payload']
        if saved_projection and prior['payload']['writer_projection_version'] != DISTINCT_FIELDS_PROJECTION:
            raise NaturalReplyError('natural_reply_writer_identity_changed')
        if saved_projection or (prior is None and response_stage == 'FINAL'
                and (material.standard_free_initial_pair or (material.plus_initial_pair and has_reply_history))
                and len(snapshot['original'].get('emotions') or ()) == 2
                and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS):
            projected = project_distinct_feeling_fields(material)
            if projected is not None:
                material = projected
                writer_identity['writer_projection_version'] = DISTINCT_FIELDS_PROJECTION
            elif saved_projection:
                raise NaturalReplyError('natural_reply_writer_identity_changed')
        if current_only:
            writer_identity['first_skip_current_only'] = True
        eius_guards = []
        use_eius = self.eius_enabled if prior is None else bool(prior["payload"].get("eius_guards"))
        if (use_eius and scope.paid and not current_only and not correcting
                and response_stage in {"FINAL", "REFINED"} and has_reply_history):
            from emlis_interpretation_updates import attach, guards, read_context, select_explanations, writer_inputs

            history = writer_inputs(material)
            inputs = [row["input_id"] for row in history]
            explanations = select_explanations(snapshot["original"], history, await read_context(user_id, inputs))
            if explanations:
                material = attach(material, explanations)
                eius_guards = guards(explanations)
                writer_identity["eius_guards"] = eius_guards
        if prior and prior["payload"].get("eius_guards", []) != eius_guards:
            raise NaturalReplyError("natural_reply_writer_identity_changed")
        # An in-flight observation must resume with exactly the original messages.
        # Persist the version only if this projection actually won over other readers.
        saved_diary = prior is not None and 'diary_attention' in prior['payload']
        saved_reader = prior['payload'].get('diary_attention') if saved_diary else None
        if saved_diary and saved_reader not in ('v1', 'accounts.v1'):
            raise NaturalReplyError('natural_reply_writer_identity_changed')
        if saved_diary or (prior is None and response_stage == 'FINAL' and not correcting
                and not current_only and not has_reply_history and not t['issued_count']
                and not t.get('latest_answer_event_id') and not t['data'].get('natural_question_stop')
                and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS
                and material.meaning_profile and material.writer_material_json):
            from cocolon_meaning_experience_engine.diary_attention import is_diary
            from cocolon_meaning_experience_engine.diary_accounts import project
            # A receipt pins the actual reading. Never upgrade an interrupted
            # v1 call to a different prompt, or reinterpret a corrected input.
            account = saved_reader == 'accounts.v1' or (
                prior is None and not regenerating and project(material) is not None)
            proposed = replace(material, diary_attention=True, account_scope=account)
            if account or is_diary(build_natural_reply_messages(proposed)):
                writer_identity['diary_attention'] = 'accounts.v1' if account else 'v1'
                material = proposed
            elif saved_diary:
                raise NaturalReplyError('natural_reply_writer_identity_changed')
        if regenerating or (prior and prior['payload'].get('regenerate_initial') == 'v1'):
            material = replace(material, regenerate_initial=True)
            writer_identity['regenerate_initial'] = 'v1'
        # Preserve the exact messages of previously dispatched calls, including
        # those resumed after an interruption during a version change.
        saved_long = prior is not None and 'long_entry' in prior['payload']
        if saved_long or (prior is None and not correcting
                and response_stage in ('FINAL', 'REFINED') and material.meaning_profile
                and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS):
            from cocolon_meaning_experience_engine import long_entry
            if long_entry.eligible(material):
                if saved_long and prior['payload']['long_entry'] != long_entry.VERSION:
                    raise NaturalReplyError('natural_reply_writer_identity_changed')
                material = replace(material, long_entry=True)
                writer_identity['long_entry'] = long_entry.VERSION
            elif saved_long:
                raise NaturalReplyError('natural_reply_writer_identity_changed')
        history_line = None
        if material.meaning_profile is not None:
            writer_identity.update({'meaning_profile': material.meaning_profile,
                'writer_messages_sha256': hashlib.sha256(json.dumps(build_natural_reply_messages(material),
                    ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()})
            history_line = writer_material.get('history_line')
            if writer_context is not None:
                writer_identity['writer_context_version'] = writer_context
            if history_line:
                writer_identity['writer_history_sha256'] = hashlib.sha256(history_line.encode('utf-8')).hexdigest()

        def check_writer_identity(event):
            payload = event['payload']
            if ({key: payload[key] for key in writer_identity if key in payload} != writer_identity
                    or payload.get('long_entry') != writer_identity.get('long_entry')
                    or payload.get('diary_attention') != writer_identity.get('diary_attention')
                    or payload.get('meaning_profile') != material.meaning_profile
                    or payload.get('writer_history_sha256') != writer_identity.get('writer_history_sha256')):
                raise NaturalReplyError('natural_reply_writer_identity_changed')

        def address_recipient(reply):
            from cocolon_meaning_experience_engine.observation_voice import respectful_observation

            text = respectful_observation(reply.text, material, initial=(
                response_stage in ('PRE_QUESTION', 'FINAL') and not t.get('latest_answer_event_id')
                and not correcting and (not current_only or question_first)))
            if text == reply.text:
                return reply
            return validate_reply(replace(reply, text=text), material)

        def with_history(reply):
            try:
                line = history_line
                if material.polite_observation:
                    from cocolon_meaning_experience_engine.observation_voice import polite_text

                    line = polite_text(history_line)
                    if not line:
                        return reply
                return validate_reply(replace(reply, text=f'{reply.text}\n\n{line}'), material)
            except NaturalReplyError:
                # Keep the current reply if the optional paragraph cannot fit.
                return reply

        initial_original_only = bool(received and received['payload'].get('initial_original_only') is True)
        if received:
            check_writer_identity(received)
            if started and (saved_projection or 'writer_projection_version' in started['payload']
                            or saved_long or 'long_entry' in started['payload']
                            or saved_diary or 'diary_attention' in started['payload']):
                check_writer_identity(started)
                if not saved_projection and 'writer_projection_version' in started['payload']:
                    raise NaturalReplyError('natural_reply_writer_identity_changed')
            saved_reply = received["payload"]["reply"]
            if 'backend_model' in saved_reply:
                raise NaturalReplyError('natural_reply_writer_identity_changed')
            candidate = validate_reply(NaturalReply(**saved_reply), material)
            if history_line:
                provider_reply = replace(candidate, text=received['payload'].get('provider_reply_text'))
                base = validate_reply(provider_reply, material)
                if material.polite_observation:
                    base = address_recipient(base)
                if with_history(base) != candidate:
                    raise NaturalReplyError('natural_reply_writer_identity_changed')
            if not material.polite_observation:
                # An old, unfinished receipt must first pass its original
                # identity check. Only the still unpublished reply changes.
                candidate = address_recipient(candidate)
        else:
            if started:
                check_writer_identity(started)
                return await self._finish(user_id, snapshot, body_state="UNAVAILABLE", state="RESPONSE_FAILED",
                                          failure="natural_reply_result_unknown")
            event = _event("OPERATION", {"stage": "NATURAL_REPLY_CALL_STARTED",
                "source_prefix_ref": t["source_prefix_ref"], "context_ref": _context_ref(snapshot),
                "response_stage": response_stage, **writer_identity}, t)
            snapshot = await self._commit(user_id, snapshot, copy.deepcopy(t), [event], finishing_attempt=t["active_attempt_id"])
            t = snapshot["thread"]
            remaining = (parse_iso_utc(t["processing_deadline_at"]) - _now(snapshot)).total_seconds() - 3
            if remaining <= 0:
                raise NaturalReplyError("natural_reply_deadline")
            if _reselected_initial(snapshot) and not await _retry_sources_visible(user_id, snapshot):
                return await self._finish(user_id, snapshot, body_state="UNAVAILABLE", state="RESPONSE_FAILED",
                                          failure="retry_source_changed")
            self._require_write()
            diagnostic = None
            backend_model = None
            initial_final = (response_stage == 'FINAL' and not t['issued_count']
                             and not t['data'].get('natural_question_stop'))
            try:
                acquired = await asyncio.wait_for(self.natural_reply_source(material),
                    timeout=min(240.0, remaining))
                if type(acquired) is NaturalReply:
                    backend_model = acquired.backend_model
                candidate = validate_reply(acquired, material, check_initial_availability=initial_final)
                if t.get("latest_answer_event_id") and material.analysis_material_json:
                    answer_review = compare_reply_meaning(material.material_json, candidate.text,
                        material.source_prefix_ref, active_answer_analysis=json.loads(material.analysis_material_json))
                    if answer_review.verdict == "CONFLICT":
                        conflict = NaturalReplyError("natural_reply_current_answer_conflict")
                        conflict.provider_stage = "answer_review"
                        raise conflict
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                candidate, diagnostic = _recover_rejected_reply(
                    exc, self.natural_reply_source, material, initial_final, backend_model=backend_model)
                if candidate is None:
                    return await self._finish(user_id, snapshot, body_state="UNAVAILABLE", state="RESPONSE_FAILED",
                                              failure="natural_reply_unavailable", diagnostic=diagnostic)
            if (diagnostic is None and initial_final and not correcting and not history_line
                    and not has_reply_history and candidate.model == QWEN_9B_NATURAL_ALIAS
                    and material.polite_observation and material.meaning_profile and material.writer_material_json):
                candidate, diagnostic = _review_relay_and_sensation(material, candidate)
            # All writers cross the same text and source checks before the receipt.
            provider_evidence = {}
            if self.paid_question_policy and response_stage == 'REFINED' and not history_line:
                preserved = preserve_bound_distress_answer(candidate, material, prepared_meaning)
                if scope.premium:
                    preserved = preserve_bound_received_answer_reception(preserved, material)
                    preserved = preserve_distinct_received_answer_occasions(preserved, material, prepared_meaning)
                    preserved = preserve_received_answers_with_separate_action(
                        preserved, material, prepared_meaning, thread_request)
                    preserved = preserve_received_choice_with_history(
                        preserved, material, prepared_meaning, thread_request)
                # A multi-answer reply must keep every bound answer. Only apply
                # single-answer repairs to the first round, whatever the paid tier.
                if scope.paid and reply_rounds == 1:
                    preserved = preserve_received_answer_reason(preserved, material, prepared_meaning, combined=full_reply)
                    preserved = preserve_bound_answer_frequency(preserved, material, prepared_meaning)
                    preserved = preserve_bound_answer_sign_removal(preserved, material, prepared_meaning)
                    preserved = preserve_bound_answer_route_observation(preserved, material, prepared_meaning)
                    preserved = preserve_bound_answer_obstruction(preserved, material, prepared_meaning)
                    preserved = preserve_bound_answer_concern(preserved, material, prepared_meaning)
                    preserved = preserve_bound_answer_attendance(preserved, material, prepared_meaning)
                    preserved = preserve_bound_invitation_sadness_answer(preserved, material, prepared_meaning)
                if scope.tier:
                    preserved = preserve_answered_contrast_follow(preserved, material,
                        combined_meaning=prepared_meaning if full_reply and reply_rounds == 1 else None)
                    scoped = _receive_answered_feelings_in_scope(preserved, material, final_answer=next_question is None)
                    if full_reply and scope.paid and not correcting and reply_rounds and next_question is None:
                        from cocolon_meaning_experience_engine.answered_observation_scope import complete_answered_scenes
                        combined = complete_answered_scenes(scoped, material)
                        if combined != scoped:
                            try:
                                scoped = validate_reply(combined, material)
                            except NaturalReplyError:
                                # The original validated receipt remains available.
                                pass
                    if scoped != preserved:
                        preserved = validate_reply(scoped, material)
                if preserved == candidate and self_understanding_recovery:
                    repaired = preserve_self_understanding_answer_condition(
                        candidate, material, self_understanding_recovery)
                    if repaired != candidate:
                        try:
                            preserved = validate_reply(repaired, material)
                        except NaturalReplyError:
                            pass
                if preserved != candidate:
                    provider_evidence['provider_reply_text'] = candidate.text
                    candidate = preserved
            elif initial_final and scope.tier and not history_line:
                preserved = receive_initial_observation(
                    candidate, material, thread_request, paid=scope.paid,
                    writer_context=writer_context, has_history=has_reply_history)
                if preserved != candidate:
                    provider_evidence['provider_reply_text'] = candidate.text
                    candidate = preserved
            elif (scope.tier and not history_line
                    and (response_stage == 'PRE_QUESTION' or current_only)):
                if paid_feeling_opening or (
                        current_only and self.paid_question_policy and scope.paid
                        and candidate.model == QWEN_9B_NATURAL_ALIAS
                        and any(question.decision.target_kind == PERSONAL_FEELING_CIRCUMSTANCE for question in
                                thread_request.emlis_thread.question_control_context.issued_questions)):
                    preserved = preserve_standalone_feeling_reception(candidate, snapshot['original'])
                elif next_question and next_question.decision.target_kind == PERSONAL_EXPERIENCE_REASON:
                    preserved = preserve_plus_open_experience_reason(candidate, material)
                elif concern_anchor:
                    preserved = preserve_unspecified_concern_opening(candidate, snapshot['original'], concern_anchor)
                elif writer_context == PLUS_SELF_UNDERSTANDING_OPENING_CONTEXT_VERSION:
                    preserved = preserve_self_understanding_opening_time(candidate, material)
                else:
                    preserved = preserve_received_contrast_pairs(candidate, material, _request(snapshot),
                                                                 first_skip=current_only)
                    if (preserved == candidate and current_only
                            and scope.paid
                            and writer_context == SELF_UNDERSTANDING_CONTEXT_VERSION
                            and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS):
                        preserved = preserve_self_understanding_opening_time(candidate, material)
                        if preserved == candidate:
                            preserved = preserve_self_understanding_after_skip(candidate, material)
                if preserved != candidate:
                    try:
                        preserved = validate_reply(preserved, material)
                    except NaturalReplyError:
                        # The already validated reply remains available if
                        # the optional source repair fails final validation.
                        pass
                    else:
                        provider_evidence['provider_reply_text'] = candidate.text
                        candidate = preserved
            if (self.paid_question_policy and scope.premium and not history_line and not correcting
                    and response_stage in ('REFINED', 'FINAL') and prepared_meaning is not None):
                preserved = preserve_premium_decision(candidate, material, prepared_meaning)
                if preserved != candidate:
                    provider_evidence.setdefault('provider_reply_text', candidate.text)
                    candidate = preserved
            if (self.paid_question_policy and response_stage == 'PRE_QUESTION' and not history_line
                    and scope.premium and not premium_self_understanding):
                preserved = preserve_received_opening_with_separate_action(candidate, material, thread_request)
                preserved = preserve_received_choice_with_history(preserved, material, None, thread_request)
                if preserved != candidate:
                    provider_evidence.setdefault('provider_reply_text', candidate.text)
                    candidate = preserved
            # A first skip is also an initial reading of the current record.
            # Separate its scenes without importing a comparison from history.
            if (not history_line and scope.tier
                    and (response_stage == 'PRE_QUESTION' or initial_final or (question_first and current_only))):
                recovered = receive_initial_separate_appraisals(candidate, material, thread_request)
                if scope.paid and not current_only:
                    recovered = receive_plus_practice_steps(recovered, material, separate_appraisals=recovered != candidate)
                    recovered = preserve_plus_initial_separate_action(recovered, material)
                if recovered != candidate:
                    try:
                        recovered = validate_reply(recovered, material)
                    except NaturalReplyError:
                        pass
                    else:
                        provider_evidence.setdefault('provider_reply_text', candidate.text)
                        candidate = recovered
            if not history_line and (response_stage == 'PRE_QUESTION' or (question_first and current_only)):
                received = receive_distinct_appraisal_reason(candidate, material)
                if received != candidate:
                    provider_evidence.setdefault('provider_reply_text', candidate.text)
                    candidate = validate_reply(received, material)
            respectful = address_recipient(candidate)
            if (initial_final and not history_line and not correcting and not current_only
                    and not has_reply_history and not t.get('latest_answer_event_id')
                    and (material.diary_attention or material.brief_free_turn or (
                        not t['issued_count'] and not t['data'].get('natural_question_stop')
                        and material.meaning_profile and material.writer_material_json
                        and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS))):
                from cocolon_meaning_experience_engine.diary_follow import aligned, review, suggest
                reader = suggest if material.diary_attention or material.brief_free_turn else review
                reflection = None
                alternative = reader(material, respectful.text)
                if (not t['issued_count'] and not t['data'].get('natural_question_stop')
                        and material.meaning_profile and material.writer_material_json
                        and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS):
                    from cocolon_meaning_experience_engine.diary_resonance import receive as receive_reflection

                    alternative = alternative or aligned(material, respectful.text)
                    # A single-record repair can still amount to a bare echo.
                    # Never discard a previously accepted reply on validation failure.
                    reflection = receive_reflection(material, alternative or respectful.text)
                for proposed in (reflection, alternative):
                    if not proposed or proposed == respectful.text:
                        continue
                    try:
                        respectful = validate_reply(replace(respectful, text=proposed), material,
                                                    check_initial_availability=True)
                    except NaturalReplyError:
                        continue
                    break
            # Review only the new candidate. A saved receipt, comparison
            # paragraph or ongoing recovery retains its original identity.
            if (not history_line and not has_reply_history and not correcting
                    and diagnostic is None and material.polite_observation
                    and getattr(self.natural_reply_source, 'model', None) == QWEN_9B_NATURAL_ALIAS):
                from cocolon_meaning_experience_engine.diary_attribution import review as check_attribution
                if grounded := check_attribution(material, respectful.text):
                    try:
                        proposed = validate_reply(replace(respectful, text=grounded), material,
                                                  check_initial_availability=initial_final)
                        if (not t.get('latest_answer_event_id') or not material.analysis_material_json
                                or compare_reply_meaning(material.material_json, proposed.text, material.source_prefix_ref,
                                    active_answer_analysis=json.loads(material.analysis_material_json)).verdict != 'CONFLICT'):
                            respectful = proposed
                    except NaturalReplyError:
                        pass
            if (initial_final and scope.paid and not correcting and not current_only and has_reply_history
                    and not history_line and snapshot['original'].get('emotions') == ['不安']):
                from cocolon_meaning_experience_engine.kokoro_history import separate_action

                respectful = separate_action(material, respectful)
            elif (initial_final and scope.paid and not correcting and not current_only and has_reply_history
                    and not history_line and snapshot['original'].get('emotions') == ['平穏']):
                from cocolon_meaning_experience_engine.kokoro_history import declined_pair

                respectful = declined_pair(material, respectful) or respectful
            if (initial_final and scope.paid and not correcting and not current_only and has_reply_history
                    and not history_line and not diagnostic):
                from cocolon_meaning_experience_engine.kokoro_history import keep_past_qualifiers

                respectful = keep_past_qualifiers(material, respectful)
            if history_line or respectful != candidate:
                provider_evidence.setdefault('provider_reply_text', candidate.text)
                candidate = with_history(respectful) if history_line else respectful
            if provider_evidence.get('provider_reply_text') is not None:
                candidate = validate_reply(candidate, material)
            # The provider must have seen just this original, and no later
            # renderer can have added to the confirmed text. Keep the proof
            # with the receipt so a response-save retry has the same scope.
            initial_original_only = (initial_final and not correcting and not current_only and not next_question
                and t['data'].get('started_tier') == snapshot['tier'] == 'plus'
                and writer_context in {SCOPED_INITIAL_HISTORY_DECISION_CONTEXT_VERSION,
                                       SCOPED_INITIAL_HISTORY_CAUSAL_CONTEXT_VERSION}
                and [row['scope'] for row in writer_material['records']] == ['CURRENT_INPUT']
                and not writer_material['user_frame_feedback'] and not history_line
                and not t['data'].get('context_feedback') and not t['data'].get('frame_target_dependencies')
                and 'provider_reply_text' not in provider_evidence)
            event = _event("OPERATION", {"stage": "NATURAL_REPLY_RECEIVED",
                "source_prefix_ref": t["source_prefix_ref"], "context_ref": _context_ref(snapshot),
                "response_stage": response_stage, "reply": candidate.stored_reply(),
                **({'initial_original_only': True} if initial_original_only else {}),
                **({'reply_diagnostic': diagnostic} if diagnostic else {}),
                **provider_evidence, **writer_identity}, t)
            try:
                snapshot = await self._commit(user_id, snapshot, copy.deepcopy(t), [event], finishing_attempt=t["active_attempt_id"])
            except ThreadStoreError as exc:
                if exc.code != "save_result_unknown":
                    raise
                # Resolve an unknown receipt ACK by reading the actual row.
                # Do not resend the HTTP request or repeat the receipt write.
                fresh = await self._hydrate(user_id, await self.store.read(user_id, thread_id=t["id"]))
                _check(fresh)
                saved = self._natural_receipt(fresh, "NATURAL_REPLY_RECEIVED")
                if (fresh["thread"]["active_attempt_id"] != t["active_attempt_id"]
                        or not saved or saved["payload"] != event["payload"]):
                    raise exc
                snapshot = fresh
            t = snapshot["thread"]
        try:
            meaning_review = compare_reply_meaning(material.material_json, candidate.text,
                                                   material.source_prefix_ref).as_private_dict()
        except ValueError:
            # Invalid admitted material is not an unsupported construction.
            raise
        except Exception:
            # Initial application observes this finite reader; a reader bug
            # never certifies a reply, repeats the provider call, or replaces it.
            meaning_review = {"schema_version": MEANING_REVIEW_SCHEMA,
                "source_prefix_ref": material.source_prefix_ref, "verdict": "UNASSESSED",
                "material_sha256": hashlib.sha256(material.material_json.encode("utf-8")).hexdigest(),
                "reply_sha256": hashlib.sha256(candidate.text.encode("utf-8")).hexdigest(),
                "reason_codes": ["CHECKER_ERROR"],
                "full_reply_semantic_coverage": False}
        frames = await asyncio.to_thread(_natural_interpretive_frames, snapshot, material)
        analysis_material = (json.loads(material.analysis_material_json)
            if material.analysis_material_json is not None else None)
        analysis_state = analysis_material['state'] if analysis_material is not None else 'NOT_GENERATED'
        if analysis_state not in {'GENERATED', 'NOT_GENERATED'}:
            raise NaturalReplyError('natural_reply_analysis_material_invalid')
        t['data']['analysis_state'] = analysis_state
        if analysis_material is not None:
            t['data']['analysis_material'] = analysis_material
            t['data']['evaluated_tier'] = snapshot['tier']
        comparison = None
        kokoro_reply = None
        selection_reply_memo = _kokoro_reply_memo(snapshot['original']) if not has_reply_history else None
        graph_stage = response_stage == 'FINAL' or (response_stage == 'PRE_QUESTION' and selection_reply_memo)
        if (graph_stage and not correcting and t['issued_count'] == 0
                and not t.get('latest_answer_event_id') and not t['data'].get('natural_question_stop')
                and t['data'].get('started_tier') in _KOKORO_REPLY_TIERS):
            deadline = parse_iso_utc(t['processing_deadline_at'])
            now = max(_now(snapshot), datetime.now(timezone.utc))
            if (deadline - now).total_seconds() > _KOKORO_READ_TIMEOUT + 3:
                history = (json.loads(material.material_json).get('past_user_records') or ()) if has_reply_history else ()
                comparison = await self._read_kokoro_comparison(
                    user_id, snapshot, selection_reply_memo=selection_reply_memo,
                    current_reply=candidate.text, reply_history=history,
                    initial=(material, candidate) if scope.paid and response_stage == 'FINAL' else None)
                if comparison and has_reply_history and snapshot['original'].get('emotions') == ['喜び']:
                    from cocolon_meaning_experience_engine.observation_voice import different_joy_events

                    # Only the exact earlier record used for this comparison
                    # can establish that the writer named a different event.
                    if different_joy_events(snapshot['original'], history, comparison):
                        comparison = None
                if comparison:
                    kokoro_reply = comparison.pop('selection_reply', None)
                    if response_stage == 'PRE_QUESTION' and not kokoro_reply:
                        comparison = None
                    else:
                        snapshot['kokoro_comparison'] = comparison
        watashi_map = None
        answered_id = t.get('latest_answer_event_id')
        same_paid_tier = scope.paid
        if (answered_id and not correcting and not current_only and same_paid_tier
                and (response_stage == 'REFINED' or snapshot['tier'] == 'premium')):
            # Keep the reply to the person's answer. If the opening had no comparison,
            # Plus can still use an earlier recording of the same emotion.
            comparison = snapshot.get('kokoro_comparison')
            deadline = parse_iso_utc(t['processing_deadline_at'])
            now = max(_now(snapshot), datetime.now(timezone.utc))
            if (comparison is None and (deadline - now).total_seconds() > _KOKORO_READ_TIMEOUT + 3
                    and not any(event['payload'].get('kokoro_comparison')
                                for event in snapshot['events'] if event['kind'] == 'OBSERVATION')):
                from cocolon_meaning_experience_engine.mixed_relief import read as ending
                ending_reply = candidate.text if response_stage == 'REFINED' and ending(snapshot['original']) else None
                comparison = await self._read_kokoro_comparison(
                    user_id, snapshot, matching_only=snapshot['tier'] == 'plus', current_reply=ending_reply)
                if comparison:
                    if ending_reply:
                        kokoro_reply = comparison.pop('selection_reply', None)
                    snapshot['kokoro_comparison'] = comparison
        if (answered_id and not correcting and not current_only and same_paid_tier
                and response_stage == 'REFINED' and comparison and not kokoro_reply):
            kokoro_reply = _open_choice_with_chart(snapshot['original'], candidate.text, comparison)
            # The same permission and revocation rules apply to the first
            # answer. The earlier graph point need not share today's cause.
            if not kokoro_reply and question_first and reply_rounds in (1, 2, 3):
                kokoro_reply = _answered_feeling_comparison(snapshot['original'], candidate.text, comparison)
        if (not correcting and not current_only and (not t['issued_count'] or answered_id)
                and scope.premium):
            deadline = parse_iso_utc(t['processing_deadline_at'])
            now = max(_now(snapshot), datetime.now(timezone.utc))
            if (deadline - now).total_seconds() > 2 * _WATASHI_MAP_READ_TIMEOUT + 3:
                if not answered_id:
                    watashi_map = await self._read_watashi_map(user_id, snapshot)
                    if watashi_map and (repeated := repeated_initial_choice_in_map(
                            candidate.text, snapshot['original'], watashi_map['text'])):
                        watashi_map['repeated_current_choice'] = repeated
                elif answer_refs := _watashi_map_answer_refs(snapshot, answered_id):
                    answers = tuple(answer.answer_text_private for answer in thread_request.emlis_thread.answers)
                    watashi_map = await self._read_watashi_map(user_id, snapshot, answers=answers)
                    if watashi_map:
                        watashi_map['answer_refs'] = answer_refs
        previously_received = []
        if (response_stage == 'REFINED' and scope.premium
                and reply_rounds >= 2 and not correcting and (comparison or watashi_map)):
            previously_received = _previously_received_sections(snapshot, json.loads(material.material_json),
                candidate.text, watashi_map, comparison)
        if eius_guards:
            live = guards(await read_context(user_id, inputs))
            if not all(g in live for g in eius_guards):
                raise NaturalReplyError("natural_reply_writer_identity_changed")
            snapshot["context"]["eius_guards"] = live
        observation = _event("OBSERVATION", {"text": candidate.text,
            **({"eius_guards": eius_guards} if eius_guards else {}),
            "stage": "CORRECTED" if correcting else "REFINED" if t.get("latest_answer_event_id") else "INITIAL",
            "source_prefix_ref": t["source_prefix_ref"], "context_ref": _context_ref(snapshot),
            "context_guards": t["data"].get("context_guards", []),
            **({'first_skip_current_only': True} if current_only else {}),
            **({'initial_original_only': True} if initial_original_only else {}),
            **({'kokoro_comparison': comparison} if comparison else {}),
            **({'kokoro_reply': kokoro_reply} if kokoro_reply else {}),
            **({'previously_received_sections': previously_received} if previously_received else {}),
            **({'watashi_map_reception': watashi_map} if watashi_map else {}),
            "artifact": {"schema_version": ARTIFACT_SCHEMA, "text": candidate.text,
                         "model": candidate.stored_model, "analysis_state": analysis_state,
                         **({'analysis_material': analysis_material,
                             'meaning_profile': material.meaning_profile,
                             'writer_messages_sha256': writer_identity['writer_messages_sha256']}
                            if analysis_material is not None else {}),
                         "meaning_comparison": meaning_review,
                         **({"interpretive_frames": _json(frames)} if frames else {})}}, t)
        followup = bool(next_question and t.get("latest_answer_event_id"))
        question = (_event("QUESTION", next_question, t, question_id=next_question.question_id)
                    if next_question and not followup else None)
        if followup:
            snapshot = copy.deepcopy(snapshot)
            snapshot["thread"]["data"]["continuation_question"] = _json(next_question)
        body_state = ("FINAL" if correcting else "PRE_QUESTION" if question else
            "REFINED" if t.get("latest_answer_event_id") and t["data"].get("meaning_updated") else "FINAL")
        return await self._finish(user_id, snapshot, body_state=body_state,
            state="AWAITING_ANSWER" if question else "AWAITING_CONTINUE" if followup else "COMPLETED",
            observation=observation, question=question)

    async def _process(self, user_id, snapshot):
        t, attempt = snapshot["thread"], snapshot["thread"]["active_attempt_id"]
        try:
            self._require_write()
            self._require_thread_write(snapshot)
            if t["data"].get("response_profile") == NATURAL_REPLY_PROFILE:
                remaining = (parse_iso_utc(t["processing_deadline_at"]) - _now(snapshot)).total_seconds()
                return await asyncio.wait_for(self._process_natural(user_id, snapshot), timeout=max(0, remaining))
            semantic_input = None
            semantic = t["data"].get("semantic_profile")
            if semantic:
                from cocolon_meaning_experience_engine.emlis_semantic_admission import (
                    PROFILE, PROFILE_V2, MODEL_PROFILE, CHECKPOINT_SCHEMA, CHECKPOINT_SCHEMA_V3,
                    MODEL_CHECKPOINT_SCHEMA, SemanticInput, SemanticNotAdopted)
                if semantic not in {PROFILE, PROFILE_V2, MODEL_PROFILE} or t["data"].get("execution_mode") != ExecutionMode.OFFLINE_CANDIDATE.value:
                    raise ValueError("semantic_profile_invalid")
            checkpoint = _find(snapshot, t.get("current_meaning_event_id"))
            if t.get("evaluated_prefix_ref") != t["source_prefix_ref"]:
                if semantic:
                    snapshot, candidate, prior, evaluation = await self._semantic_candidate(user_id, snapshot)
                    t = snapshot["thread"]
                    if evaluation:
                        return await self._finish(user_id, snapshot,
                            body_state="ANSWER_UNREFLECTED" if t.get("latest_answer_event_id") else "UNAVAILABLE", state="COMPLETED")
                    semantic_input = SemanticInput("FRESH_CANDIDATE", candidate, prior_snapshot_json=prior, semantic_profile=semantic)
                    try:
                        cp = await asyncio.to_thread(self.engine.prepare_emlis_update, _request(snapshot), semantic_input=semantic_input)
                    except SemanticNotAdopted as exc:
                        return await self._semantic_unadopted(user_id, snapshot, exc.decision, exc.reason_code, candidate)
                else:
                    cp = await asyncio.to_thread(self.engine.prepare_emlis_update, _request(snapshot))
                t = copy.deepcopy(t)
                checkpoint = _event("MEANING_UPDATE", cp, t)
                t["current_meaning_event_id"] = checkpoint["id"]
                t["evaluated_prefix_ref"] = cp.source_prefix_ref
                update = cp.answer_update
                t["data"].update(evaluated_tier=snapshot["tier"], answer_assessment=cp.assessment_status if update else "NOT_APPLICABLE",
                    meaning_updated=bool(update and update.updates))
                if update:
                    t["data"]["body_state"] = "MEANING_UPDATED_BODY_UNAVAILABLE" if update.updates else "ANSWER_UNREFLECTED"
                snapshot = await self._commit(user_id, snapshot, t, [checkpoint], finishing_attempt=attempt)
                t = snapshot["thread"]
                checkpoint = _find(snapshot, t["current_meaning_event_id"])
            cp = checkpoint["payload"]
            expected_schema = (MODEL_CHECKPOINT_SCHEMA if semantic == MODEL_PROFILE else
                CHECKPOINT_SCHEMA_V3 if semantic == PROFILE_V2 else CHECKPOINT_SCHEMA) if semantic else SEMANTIC_SCHEMA
            if cp["semantic_schema_version"] != expected_schema or cp["source_prefix_ref"] != t["source_prefix_ref"]:
                raise ValueError("checkpoint_contract_changed")
            if semantic:
                if cp.get("semantic_profile") != semantic or not cp.get("semantic_snapshot"):
                    raise ValueError("semantic_saved_snapshot_required")
                semantic_input = SemanticInput("RESUME_ADOPTED", snapshot_json=cp["semantic_snapshot"], semantic_profile=semantic)
                restored = await asyncio.to_thread(self.engine.prepare_emlis_update,
                    _request(snapshot, checkpoint_ref=cp["checkpoint_id"]), semantic_input=semantic_input)
                if _json(restored) != cp:
                    raise ValueError("semantic_saved_checkpoint_mismatch")
            update = cp.get("answer_update")
            if update and update["disposition"] == "NO_MATERIAL_UPDATE":
                previous = _find(snapshot, t.get("last_observation_event_id"))
                valid = previous and (t["data"]["runtime_profile"] == RUNTIME_PROFILE or (
                    previous["payload"].get("effective_plan_ref") == cp["base_meaning_ref"]
                    and previous["payload"].get("context_ref") == _context_ref(snapshot)))
                return await self._finish(user_id, snapshot, body_state="UNCHANGED" if valid else "UNAVAILABLE", state="COMPLETED")
            if update and update["disposition"] == "UNRESOLVED":
                return await self._finish(user_id, snapshot, body_state="ANSWER_UNREFLECTED", state="COMPLETED")
            self._require_write()
            outcome = await asyncio.to_thread(self.engine.generate, _request(snapshot, checkpoint_ref=cp["checkpoint_id"]),
                **({"semantic_input":semantic_input} if semantic else {}))
            if _json(outcome.meaning_checkpoint) != cp:
                raise ValueError("checkpoint_body_mismatch")
            if outcome.artifact is None:
                safety = outcome.status is EngineStatus.SEPARATE_SAFETY
                return await self._finish(user_id, snapshot, body_state=outcome.body_state,
                    state="COMPLETED" if safety else "RESPONSE_FAILED",
                    failure="separate_safety_owner_required" if safety else "body_not_validated")
            artifact = outcome.artifact
            from cocolon_meaning_experience_engine.emlis_answer_update import prepare_emlis_meaning, build_updated_grounded_plan, _base_ref
            prepared = prepare_emlis_meaning(_request(snapshot, checkpoint_ref=cp["checkpoint_id"]),
                **({"semantic_input":semantic_input} if semantic else {}))
            effective_ref = cp["base_meaning_ref"] if semantic and semantic == MODEL_PROFILE else _base_ref(prepared.thread, build_updated_grounded_plan(prepared))
            observation = _event("OBSERVATION", {"text": artifact.text,
                "effective_plan_ref":effective_ref, "context_guards":t["data"].get("context_guards", []), "context_ref":_context_ref(snapshot),
                "stage": "REFINED" if t.get("latest_answer_event_id") else "INITIAL",
                "meaning_checkpoint_ref": cp["checkpoint_id"], "source_prefix_ref": cp["source_prefix_ref"],
                "artifact": artifact, "meaning_graph": outcome.meaning_graph}, t)
            can_issue = (t["data"].get("receive_emlis_questions", True)
                         and t["issued_count"] < question_limit(t, snapshot["tier"],
                                                                application=self.paid_question_policy))
            next_question = outcome.question if can_issue else None
            followup = bool(next_question and t.get("latest_answer_event_id"))
            question = _event("QUESTION", next_question, t, question_id=next_question.question_id) if next_question and not followup else None
            if followup:
                snapshot = copy.deepcopy(snapshot)
                snapshot["thread"]["data"]["continuation_question"] = _json(next_question)
            body_state = ("FINAL" if outcome.body_state == "PRE_QUESTION" and next_question is None
                else outcome.body_state)
            return await self._finish(user_id, snapshot, body_state=body_state,
                state="AWAITING_ANSWER" if question else "AWAITING_CONTINUE" if followup else "COMPLETED", observation=observation, question=question)
        except asyncio.CancelledError:
            # Cancellation confirms the worker stopped before a further commit.
            # Only the active, unexpired attempt may record this fact.
            try:
                await asyncio.shield(self._record_failure(user_id, snapshot, attempt, "worker_interrupted", paused=not self._writable()))
            except Exception:
                pass
            raise
        except ThreadStoreError as exc:
            if exc.code in {"semantic_candidate_acquisition_incomplete", "semantic_candidate_source_unavailable"}:
                # STARTED may already have advanced the revision inside the
                # acquisition call. Close only this still-current attempt,
                # using its saved revision rather than the caller's snapshot.
                fresh = await self._hydrate(user_id, await self.store.read(user_id, thread_id=t["id"]))
                _check(fresh)
                if fresh["thread"]["active_attempt_id"] != attempt:
                    return self._dto(fresh)
                return await self._semantic_unadopted(user_id, fresh, "HOLD", exc.code, None)
            if exc.code == "application_paused":
                return await self._record_failure(user_id, snapshot, attempt, "worker_interrupted", paused=True)
            if exc.transient:
                return await self._record_failure(user_id, snapshot, attempt, exc.code)
            raise
        except ValueError as exc:
            if str(exc) == "separate_safety_owner_required":
                return await self._finish(user_id, snapshot, body_state="ANSWER_UNREFLECTED",
                    state="COMPLETED", failure="separate_safety_owner_required")
            if str(exc) in {'natural_reply_writer_identity_changed', 'natural_reply_meaning_profile_invalid'}:
                # An old receipt is neither a new-source candidate nor a
                # transient acquisition failure. Preserve it without offering
                # an automatic attempt over different author material.
                return await self._record_failure(user_id, snapshot, attempt, str(exc))
            return await self._record_failure(user_id, snapshot, attempt, "meaning_or_body_unavailable")
        except Exception:
            return await self._record_failure(user_id, snapshot, attempt, "meaning_or_body_unavailable")

    async def _record_failure(self, user_id, snapshot, attempt, reason, *, paused=False):
        fresh = await self.store.read(user_id, thread_id=snapshot["thread"]["id"])
        _check(fresh)
        if fresh["thread"]["active_attempt_id"] != attempt:
            return self._dto(await self._hydrate(user_id, fresh))
        await self._finish(user_id, fresh, body_state=fresh["thread"]["data"]["body_state"],
                                  state="RESPONSE_FAILED", failure=reason, paused=paused or not self._writable())
        # Save failure before refreshing optional paid context, so context outages
        # cannot leave an otherwise finished attempt running.
        return await self.get(user_id, fresh["original"]["id"])

    async def _finish(self, user_id, snapshot, *, body_state, state, failure=None, observation=None,
                      question=None, paused=False, diagnostic=None):
        t = copy.deepcopy(snapshot["thread"])
        attempt = t["active_attempt_id"]
        if observation and _reselected_initial(snapshot) and not await _retry_sources_visible(user_id, snapshot):
            observation, question, diagnostic = None, None, None
            body_state, state, failure = "UNAVAILABLE", "RESPONSE_FAILED", "retry_source_changed"
        events = [e for e in (observation, question) if e]
        if observation:
            t["last_observation_event_id"] = observation["id"]
        if question:
            t["issued_count"] += 1
        events.append(_event("OPERATION", {"status": state, "failure_code": failure,
            **({"reply_diagnostic": diagnostic} if diagnostic else {})}, t))
        t.update(state=state, active_operation_id=None, active_attempt_id=None, processing_deadline_at=None)
        t["data"].update(body_state=body_state, failure_code=failure)
        if paused:
            # Sole policy exception: close the already admitted attempt. No new
            # answer, meaning, body, question, context or frame write is allowed.
            if (observation or question or failure not in {"worker_interrupted", "storage_temporarily_unavailable", "meaning_or_body_unavailable"}
                    or state != "RESPONSE_FAILED" or body_state != snapshot["thread"]["data"]["body_state"]):
                raise ValueError("invalid_pause_receipt")
            saved = await self.store.commit(user_id, snapshot, t, events, finishing_attempt=attempt)
            return self._dto(saved)
        saved = await self._commit(user_id, snapshot, t, events, finishing_attempt=attempt)
        if observation and observation["payload"].get("eius_guards"):
            saved = await self._hydrate(user_id, saved)
        if observation and (watashi_map := observation['payload'].get('watashi_map_reception')):
            saved['watashi_map_binding'] = await self._read_watashi_map(user_id, saved, binding=watashi_map['binding'])
        if (observation
                and t['data'].get('started_tier') in _KOKORO_REPLY_TIERS
                and (comparison := observation['payload'].get('kokoro_comparison'))):
            saved['kokoro_comparison'] = await self._read_kokoro_comparison(
                user_id, saved, source_id=comparison['source_id'], saved_version=comparison.get('version'),
                previous_day_id=comparison.get('previous_day_id'))
        return self._dto(saved)

