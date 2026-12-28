"""Bounded private refined Piece sources through the existing author.

This slice composes an original, its effective prior replacement fragments,
and one explicitly selected real answer. Saved-source admission owns the
shared update proof; this module retains source-qualified complete-clause
ranges without resolving another target or rewriting the source envelopes.
It does not authenticate a caller or issue a preview.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
import base64
import hashlib
import json
import re
from typing import TYPE_CHECKING

from piece_v2_content_policy import (
    check_existing_detectors, choose_format, unavailable,
    validate_candidate_text, validate_source_meaning_preservation,
)
from piece_v2_contract import canonical_json_bytes
from .contracts import EngineStatus
from .emlis_thread_contracts import SupplementalAnswerSource, InterpretationCorrectionSource
from .emlis_thread_source import FrozenSupplementalAnswer, freeze_supplemental_answer
from .piece_source import (
    PieceSourceMeaning, SAVED_PIECE_PARAGRAPH_BREAK, bound_future_concern_source_topics, build_piece_source_meaning,
)
from .emlis_answer_update import BoundFeelingCircumstance

if TYPE_CHECKING:
    from .cores.analysis.source_adapter import AnalysisCircumstanceControl
    from .piece_deep_insight import PieceDeepInsightAnswerMeaning, PieceDeepInsightSourceSnapshot


@dataclass(frozen=True, slots=True)
class PieceRelativeFeelingAnchor:
    """Exact saved QUESTION_FOCUS evidence for one selected answer."""
    question_id: str
    answer_id: str
    event_range: tuple[int, int]


@dataclass(frozen=True, slots=True, repr=False)
class PieceAnsweredSelfUnderstanding:
    """Private provenance of the exact original clauses behind an issued question."""
    question_id: str
    original_sentences: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class PieceRefinedSourceSnapshot:
    original: object
    supplemental: SupplementalAnswerSource
    supplemental_owner_id: str
    question_need_decision_identity: str
    refined_result_identity: str
    original_commitment: str
    supplemental_commitment: str
    opted_in: bool
    supplemental_update_operation: str
    # Populated only by the saved answer-update source owner. These are
    # exact scalar ranges of the unchanged original fields and real answer.
    original_active_ranges: tuple[tuple[str, int, int], ...] = ()
    supplemental_active_range: tuple[int, int] | None = None
    # Current, source-bound replacement fragments from preceding rounds.
    # Independent unselected ADD answers are not included here.
    prior_revisions: tuple[tuple[SupplementalAnswerSource, tuple[int, int]], ...] = ()
    effective_round_sources: bool = False
    feeling_question_id: str | None = None
    feeling_circumstance: BoundFeelingCircumstance | None = None
    relative_feeling_anchor: PieceRelativeFeelingAnchor | None = None
    answered_self_understanding: PieceAnsweredSelfUnderstanding | None = None
    received_reason_question_id: str | None = None
    compared_reply_question_id: str | None = None


@dataclass(frozen=True, slots=True, repr=False)
class _CorrectionBinding:
    """Only identities and verified ranges survive the saved-row check."""
    original_ref: str
    projected_ref: str
    context: str
    corrections: tuple[str, ...]
    circumstance_ranges: tuple[tuple[int, int], tuple[int, int]] | None


@dataclass(frozen=True, slots=True, repr=False)
class PieceCorrectedSourceSnapshot:
    original: object
    correction: InterpretationCorrectionSource
    original_commitment: str
    correction_commitment: str
    corrected_result_identity: str
    opted_in: bool
    original_active_ranges: tuple[tuple[str, int, int], ...]
    correction_active_range: tuple[int, int] | None
    correction_update_operation: str
    as_of: str
    prior_corrections: tuple[InterpretationCorrectionSource, ...] = ()
    answer_sources: tuple[SupplementalAnswerSource, ...] = ()
    selected_answer_id: str | None = None
    question_need_decision_identity: str | None = None
    circumstance_control: AnalysisCircumstanceControl | None = None
    direct_feeling_correction_ids: tuple[str, ...] = ()
    correction_binding: _CorrectionBinding | None = None


@dataclass(frozen=True, slots=True, repr=False)
class PieceCorrectionMeaning(PieceSourceMeaning):
    source_snapshot: PieceCorrectedSourceSnapshot | None = None
    frozen_correction: object | None = None
    active_range: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True, repr=False)
class PieceSupplementalMeaning(PieceSourceMeaning):
    # A real answer envelope, never an original-input identity. Local grammar
    # coordinates address answer_text_private; UTF-8 evidence addresses this
    # metadata-framed envelope from the existing answer-source owner.
    frozen_answer: FrozenSupplementalAnswer | None = None
    grammar_owner_id: str = ''
    feeling_question_id: str | None = None
    active_range: tuple[int, int] | None = None
    witnessed_concern: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class PieceActiveOriginalMeaning(PieceSourceMeaning):
    active_ranges: tuple[tuple[str, int, int], ...] = ()
    effective_round_sources: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class PieceRefinedMeaning:
    source: PieceRefinedSourceSnapshot | PieceCorrectedSourceSnapshot | PieceDeepInsightSourceSnapshot
    source_ref: str
    original: PieceSourceMeaning | None
    supplemental: PieceSupplementalMeaning | PieceCorrectionMeaning | PieceDeepInsightAnswerMeaning | None
    prior_revisions: tuple[PieceSupplementalMeaning, ...] = ()


@dataclass(frozen=True, slots=True, repr=False)
class PieceRefinedPlan:
    source_ref: str
    original_plan: object | None
    supplemental_plan: object
    # No relation is invented across sources. Preserve the original blocks,
    # then the answer blocks, with explicit source boundaries in private state.
    source_roles: tuple[str, ...] = ('ORIGINAL_USER_INPUT', 'SUPPLEMENTAL_ANSWER')
    eligible_formats: tuple[str, ...] = ('short_essay',)
    prior_revision_plans: tuple[object, ...] = ()


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _require(value, code='piece_refined_source_binding'):
    if not value:
        raise unavailable(code)


def _source_payload(source):
    from piece_v2_generation import PieceSourceSnapshot
    _require(type(source) in (PieceRefinedSourceSnapshot, PieceCorrectedSourceSnapshot))
    _require(type(source.original) is PieceSourceSnapshot)
    original = asdict(source.original)
    raw = original.pop('saved_original_json')
    _require(type(raw) is bytes)
    original['saved_original_base64'] = base64.b64encode(raw).decode('ascii')
    result = asdict(source)
    result['original'] = original
    if type(source) is PieceCorrectedSourceSnapshot:
        # The binding is rechecked on each read. The actual recorded
        # correction and answer envelopes remain the identity of the work.
        del result['correction_binding']
        if not source.direct_feeling_correction_ids:
            del result['direct_feeling_correction_ids']
        else:
            result['direct_feeling_correction_ids'] = list(source.direct_feeling_correction_ids)
        if source.circumstance_control is None:
            del result['circumstance_control']
        else:
            result['circumstance_control'] = json.loads(json.dumps(result['circumstance_control']))
        if not source.prior_corrections:
            del result['prior_corrections']
        else:
            result['prior_corrections'] = [asdict(c) for c in source.prior_corrections]
        if source.answer_sources:
            result['answer_sources'] = [asdict(a) for a in source.answer_sources]
        else:
            for key in ('answer_sources', 'selected_answer_id', 'question_need_decision_identity'):
                del result[key]
        result['source_kind'] = 'USER_INTERPRETATION_CORRECTION'
        result['original_active_ranges'] = [list(row) for row in source.original_active_ranges]
        result['correction_active_range'] = (None if source.correction_active_range is None
                                             else list(source.correction_active_range))
        return result
    # Existing ADD source identities and private saved bytes remain exact.
    if source.feeling_question_id is None:
        del result['feeling_question_id']
    if source.compared_reply_question_id is None:
        del result['compared_reply_question_id']
    if source.received_reason_question_id is None:
        del result['received_reason_question_id']
    if source.feeling_circumstance is None:
        del result['feeling_circumstance']
    else:
        for key in ('feeling_range', 'circumstance_range'):
            result['feeling_circumstance'][key] = list(result['feeling_circumstance'][key])
    if source.relative_feeling_anchor is None:
        del result['relative_feeling_anchor']
    else:
        result['relative_feeling_anchor']['event_range'] = list(source.relative_feeling_anchor.event_range)
    if source.answered_self_understanding is None:
        del result['answered_self_understanding']
    else:
        result['answered_self_understanding']['original_sentences'] = list(
            source.answered_self_understanding.original_sentences)
    if not source.original_active_ranges and source.supplemental_active_range is None:
        del result['original_active_ranges']
        del result['supplemental_active_range']
    if source.original_active_ranges:
        result['original_active_ranges'] = [list(row) for row in source.original_active_ranges]
    if source.supplemental_active_range is not None:
        result['supplemental_active_range'] = list(source.supplemental_active_range)
    if not source.effective_round_sources:
        _require(not source.prior_revisions, 'piece_refined_active_range_binding')
        del result['prior_revisions']
        del result['effective_round_sources']
    else:
        result['prior_revisions'] = [dict(answer=asdict(answer), active_range=list(active_range))
                                     for answer, active_range in source.prior_revisions]
    return result


def refined_source_ref(source) -> str:
    from .piece_deep_insight import PieceDeepInsightSourceSnapshot, deep_insight_source_ref
    if type(source) is PieceDeepInsightSourceSnapshot:
        return deep_insight_source_ref(source)
    prefix = 'piece-corrected:' if type(source) is PieceCorrectedSourceSnapshot else 'piece-refined:'
    payload = _source_payload(source)
    if type(source) is PieceCorrectedSourceSnapshot:
        # Qualification is checked at each read; a moving read clock is not
        # a new source or a new author request. Actual source dates stay bound.
        del payload['as_of']
    return prefix + _sha(canonical_json_bytes(payload))


def _correction_context(original, answers, circumstance, direct_ids, refs, ranges):
    from .cores.analysis.source_adapter import commitment
    return commitment([original.owner_id, original.saved_input_id, original.source_version,
        _sha(original.saved_original_json), [asdict(a) for a in answers],
        asdict(circumstance) if circumstance else None, list(direct_ids), refs, ranges])


def bind_saved_correction(original, saved_json, correction, *, as_of, prior_corrections=(),
                          answer_sources=(), circumstance_control=None, direct_feeling_correction_ids=()):
    """Verify Emlis against all seven fields before discarding the action.

    The private verifier alone sees the full row. No projected reference
    can stand in for a missing or stale original reference here.
    """
    from emlis_ai_current_input_bundle import build_emlis_current_input_bundle
    from .contracts import GenerationRequest
    from .source_kernel import freeze_text_source
    from .cores.analysis.source_adapter import _time, commitment

    _require(type(saved_json) is bytes, 'piece_correction_source_binding')
    saved = json.loads(saved_json)
    _require(type(saved) is dict and 'memo_action' in saved and canonical_json_bytes(saved) == saved_json,
             'piece_correction_source_binding')
    view = dict(saved, memo_action=None)
    _require(canonical_json_bytes(view) == original.saved_original_json
             and original.original_text == view['memo'], 'piece_correction_source_binding')
    if not saved.get('memo_action'):
        # The existing freezer checks the identical Emlis input directly.
        return None
    verified = _corrected_source_set(replace(original, saved_original_json=saved_json), correction,
        as_of=as_of, prior_corrections=prior_corrections, answer_sources=answer_sources,
        circumstance_control=circumstance_control, direct_feeling_correction_ids=direct_feeling_correction_ids)
    ranges = next((v.feeling_circumstance_ranges for v in verified.sources
                   if v.envelope.source_role == 'SUPPLEMENTAL_ANSWER'), None)
    _require(circumstance_control is None or ranges is not None, 'piece_feeling_circumstance_source_binding')
    adapted = dict(view, created_at=_time(view['created_at'], saved_utc=True).isoformat(), memo_action='')
    projected_ref = freeze_text_source(GenerationRequest('piece-correction-memo',
        build_emlis_current_input_bundle(adapted), original.saved_input_id)).envelope.envelope_id
    corrections = tuple(commitment(asdict(c)) for c in (*prior_corrections, correction))
    refs = (correction.original_source_ref, projected_ref, corrections)
    context = _correction_context(original, answer_sources, circumstance_control,
                                  direct_feeling_correction_ids, refs, ranges)
    return _CorrectionBinding(correction.original_source_ref, projected_ref, context, corrections, ranges)


def _corrected_source_set(original, correction, *, as_of, prior_corrections=(), answer_sources=(),
                          circumstance_control=None, direct_feeling_correction_ids=(), correction_binding=None):
    """Reuse the shared source freezer; no Analysis graph or AI text is read."""
    from piece_v2_generation import PieceSourceSnapshot
    from .cores.analysis.source_adapter import (
        AnalysisCircumstanceControl, AnalysisSavedRecord, AnalysisSupplement, AnalysisObservedMapRequest, freeze_analysis_sources,
        commitment, _time,
    )
    _require(type(original) is PieceSourceSnapshot
        and type(original.saved_original_json) is bytes
        and type(correction) is InterpretationCorrectionSource,
        'piece_correction_source_binding')
    raw = json.loads(original.saved_original_json)
    _require(type(raw) is dict and raw.get('id') == original.saved_input_id
        and correction.source_role == 'USER_INTERPRETATION_CORRECTION'
        and correction.correction_id != original.saved_input_id
        and all(type(value) is str and bool(value.strip()) for value in (
            correction.thread_id, correction.target_event_id, correction.correction_id,
            correction.original_source_ref, correction.target_text, correction.explanation,
            correction.recorded_at, as_of)), 'piece_correction_source_binding')
    start, end, stamp = _time(raw['created_at'], saved_utc=True), _time(as_of), _time(correction.recorded_at)
    _require(start < end and start <= stamp <= end, 'piece_correction_source_clock')
    _require(circumstance_control is None or (type(circumstance_control) is AnalysisCircumstanceControl
        and answer_sources == (circumstance_control.answer,)), 'piece_correction_answer_binding')
    _require(type(direct_feeling_correction_ids) is tuple and (
        not direct_feeling_correction_ids or (
            direct_feeling_correction_ids == (correction.correction_id,) and not prior_corrections
            and not answer_sources and circumstance_control is None
            and not (raw['memo_action'] or '').strip()
            and correction.target_text == (raw['memo'] or '').strip().rstrip('。．.'))),
        'piece_correction_source_binding')
    history = (*prior_corrections, correction)
    if correction_binding is not None:
        binding = correction_binding
        _require(type(binding) is _CorrectionBinding and raw['memo_action'] is None
            and binding.context == _correction_context(original, answer_sources, circumstance_control,
                direct_feeling_correction_ids, (binding.original_ref, binding.projected_ref, binding.corrections),
                binding.circumstance_ranges)
            and all(c.original_source_ref == binding.original_ref for c in (*history, *answer_sources))
            and tuple(commitment(asdict(c)) for c in history) == binding.corrections[:len(history)],
            'piece_correction_source_binding')
        # A local copy is used only to freeze the memo evidence. Preserve
        # the original question, answer, correction and SQL lineage.
        history = tuple(replace(c, original_source_ref=binding.projected_ref) for c in history)
    member = AnalysisSavedRecord(original.owner_id, original.saved_input_id,
        commitment(raw), original.saved_original_json.decode('utf-8'),
        supplements=tuple(AnalysisSupplement(a.answer_id, original.owner_id, original.saved_input_id,
            commitment(raw), a.answer_text_private, commitment(a.answer_text_private),
            circumstance_control=None if correction_binding else circumstance_control) for a in answer_sources),
        interpretation_corrections=history,
        direct_feeling_correction_ids=direct_feeling_correction_ids)
    request = AnalysisObservedMapRequest('piece-corrected-source', original.owner_id,
        start.isoformat(), end.isoformat(), (member,))
    frozen = freeze_analysis_sources(request)
    if correction_binding and circumstance_control:
        # The original question anchors only a memo span and an answer
        # span, already proven against the issued Emlis question above.
        frozen = replace(frozen, sources=tuple(
            replace(v, feeling_circumstance_ranges=correction_binding.circumstance_ranges)
            if v.envelope.source_role == 'SUPPLEMENTAL_ANSWER' else v for v in frozen.sources))
    return frozen


def _corrected_projection(original, correction, *, as_of, prior_corrections=(), answer_sources=(),
                          circumstance_control=None, direct_feeling_correction_ids=(), correction_binding=None):
    """Apply the shared original-clause updates without selecting every ADD."""
    from .cores.analysis.intent_compiler import (
        _active_sources, _REPLACEMENT, _WITHDRAWAL, _self_propositions, _corrected_feeling_answer,
    )
    from .cores.analysis.source_adapter import _time, source_field_text
    _require(type(prior_corrections) is tuple
        and all(type(c) is InterpretationCorrectionSource for c in prior_corrections),
        'piece_correction_source_binding')
    history = (*prior_corrections, correction)
    _require(len({c.correction_id for c in history}) == len(history)
        and all(c.thread_id == correction.thread_id and c.original_source_ref == correction.original_source_ref
            for c in history), 'piece_correction_source_binding')
    stamps = [_time(c.recorded_at) for c in history]
    raw_original = json.loads(original.saved_original_json)
    start = _time(raw_original['created_at'], saved_utc=True)
    _require(stamps == sorted(stamps) and start <= stamps[0]
        and stamps[-1] <= _time(as_of), 'piece_correction_source_clock')
    _require(type(answer_sources) is tuple and len(answer_sources) <= 3
        and all(type(a) is SupplementalAnswerSource for a in answer_sources),
        'piece_correction_answer_binding')
    if answer_sources:
        _require([a.round_index for a in answer_sources] == list(range(1,len(answer_sources)+1))
            and len({a.answer_id for a in answer_sources}) == len(answer_sources)
            and all(a.thread_id == correction.thread_id and a.original_source_ref == correction.original_source_ref
                and a.answer_id not in {original.saved_input_id, *[c.correction_id for c in history]}
                for a in answer_sources), 'piece_correction_answer_binding')
        astamps = [_time(a.recorded_at) for a in answer_sources]
        _require(start <= astamps[0] and astamps == sorted(astamps) and astamps[-1] <= stamps[0],
            'piece_correction_source_clock')
        for a in answer_sources:
            freeze_supplemental_answer(a)
    frozen = _corrected_source_set(original, correction, as_of=as_of,
        prior_corrections=prior_corrections, answer_sources=answer_sources, circumstance_control=circumstance_control,
        direct_feeling_correction_ids=direct_feeling_correction_ids, correction_binding=correction_binding)
    # The full freezer retains every real answer. Fully read ADD claims
    # participate in the existing compatibility checks. An unselected,
    # unread prior ADD qualifies history only; it cannot supply a new claim.
    ordinary_answer_ids = {a.answer_id for a in answer_sources if not (
        _REPLACEMENT.fullmatch(a.answer_text_private.strip().rstrip('。．.'))
        or _WITHDRAWAL.fullmatch(a.answer_text_private.strip().rstrip('。．.')))}
    opaque_ids=set()
    from .cores.analysis.source_adapter import AnalysisSourceError
    bound_feeling = None
    for view in frozen.sources:
        if view.envelope.source_record_id not in ordinary_answer_ids:
            continue
        if view.feeling_circumstance_ranges is not None:
            bound_feeling, (start, end) = view.feeling_circumstance_ranges
            literal = source_field_text(view, 'memo')
            _require(0 <= start < end <= len(literal) and not literal[:start].strip()
                and literal[end:].strip() in ('', '。', '！', '!')
                and not re.search(r'[\r\n?？「」『』]', literal), 'piece_feeling_circumstance_source_binding')
            continue
        try:
            _self_propositions(view,require_complete=True)
        except AnalysisSourceError as exc:
            if str(exc) != 'analysis_supplement_interpretation_pending':
                raise
            if not _corrected_feeling_answer(view, frozen.sources):
                opaque_ids.add(view.envelope.source_record_id)
    _require(circumstance_control is None or bound_feeling is not None,
        'piece_feeling_circumstance_source_binding')
    _require(not answer_sources or answer_sources[-1].answer_id not in opaque_ids,
        'piece_correction_selected_answer_pending')
    update_view = replace(frozen,sources=tuple(v for v in frozen.sources
        if v.envelope.source_record_id not in opaque_ids)) if opaque_ids else frozen
    active, excluded, updates, _ = _active_sources(update_view)
    by_id = {s.envelope.source_record_id:s for s in frozen.sources}
    original_source = next(s for s in frozen.sources if s.envelope.source_role == 'ORIGINAL_INPUT')
    removed = [e for e in original_source.evidence
        if e.source_span_id in excluded.get(original_source.envelope.envelope_id, set())]
    # A correction can replace a whole, uniquely identified answer. Its
    # offsets are relative to that answer, never to the original memo.
    removed_answers = {}
    for view in update_view.sources:
        env = view.envelope
        if env.source_role != 'SUPPLEMENTAL_ANSWER' or not excluded.get(env.envelope_id):
            continue
        withdrawn = [e for e in view.evidence if e.source_span_id in excluded[env.envelope_id]]
        literal = source_field_text(view, 'memo')
        _require(env.source_record_id in ordinary_answer_ids and len(withdrawn) == 1
            and withdrawn[0].field_path == 'memo' and not literal[:withdrawn[0].scalar_start].strip()
            and literal[withdrawn[0].scalar_end:].strip() in ('', '。', '．', '.'),
            'piece_correction_active_range_binding')
        removed_answers[env.envelope_id] = view
    _require(len(removed) + len(removed_answers) == len(updates), 'piece_correction_active_range_binding')
    full = build_piece_source_meaning(original, expected_owner_id=original.owner_id,
        expected_saved_input_id=original.saved_input_id, expected_source_version=original.source_version,
        bound_complete_clause=bound_feeling is not None or bool(direct_feeling_correction_ids))
    removed_refs = []
    for target in removed:
        matches = [ref for ref in full.evidence if ref.field_path == target.field_path
            and ref.scalar_start == target.scalar_start
            and raw_original[ref.field_path][ref.scalar_start:ref.scalar_end].rstrip('。．.!！?？')
                == raw_original[target.field_path][target.scalar_start:target.scalar_end].rstrip('。．.!！?？')]
        _require(len(matches) == 1, 'piece_correction_active_range_binding')
        removed_refs.extend(matches)
    ranges = tuple((r.field_path, r.scalar_start, r.scalar_end) for r in full.evidence if r not in removed_refs)
    if direct_feeling_correction_ids:
        _require(not ranges and len(removed) == 1 and removed[0].field_path == 'memo'
            and updates[0].operation == 'REVISE', 'piece_correction_active_range_binding')
    else:
        _require(bool(ranges) or (bound_feeling is not None and len(removed) == 1
            and removed[0].field_path == 'memo'
            and (removed[0].scalar_start, removed[0].scalar_end) == bound_feeling
            and updates[0].operation == 'REVISE'), 'piece_correction_active_range_binding')
    if answer_sources:
        # A quote cannot silently choose ORIGINAL when an active answer says
        # the same thing. AI target excerpts are not person-source selectors.
        for update in updates:
            ref = update.target_evidence
            target = removed_answers.get(ref.source_envelope_id)
            field = source_field_text(target, 'memo') if target else raw_original[ref.field_path]
            literal = field[ref.scalar_start:ref.scalar_end].strip().rstrip('。．.')
            if target:
                _require(not any(literal in (raw_original.get(name) or '') for name in ('memo', 'memo_action')),
                    'piece_correction_ambiguous_person_source')
            _require(all(literal not in a.answer_text_private for a in answer_sources
                if a.answer_id in ordinary_answer_ids and (not target or a.answer_id != target.envelope.source_record_id)),
                'piece_correction_ambiguous_person_source')
            for view in active:
                if (view.envelope.source_role != 'SUPPLEMENTAL_ANSWER'
                        or view.envelope.envelope_id == ref.source_envelope_id):
                    continue
                text = source_field_text(view, 'memo')
                if view.scoped_memo_range is not None:
                    text = text[slice(*view.scoped_memo_range)]
                _require(literal not in text, 'piece_correction_ambiguous_person_source')
    def row(proper, *, correction_role):
        fs = by_id.get(proper.correction_id if correction_role else proper.answer_id)
        _require(fs is not None, 'piece_correction_source_binding')
        changes = [u for u in updates if u.answer_evidence_refs
            and u.answer_evidence_refs[0].source_envelope_id == fs.envelope.envelope_id]
        _require(len(changes) <= 1 and (not correction_role or len(changes) == 1),
            'piece_correction_update_not_supported')
        views = [v for v in active if v.envelope.envelope_id == fs.envelope.envelope_id]
        operation = changes[0].operation if changes else 'ADD'
        if not correction_role and fs.envelope.envelope_id in removed_answers:
            # Exclude the obsolete answer from both the model selection and
            # the artifact. The new words come from the correction itself.
            _require(not changes, 'piece_correction_active_range_binding')
            operation, active_range = 'WITHDRAW', None
        elif not correction_role and proper.answer_id in opaque_ids:
            _require(not changes and not views, 'piece_correction_active_range_binding'); active_range = None
        elif operation == 'WITHDRAW':
            _require(not views, 'piece_correction_active_range_binding'); active_range = None
        else:
            _require(len(views) == 1, 'piece_correction_active_range_binding')
            active_range = views[0].scoped_memo_range
            _require((operation == 'REVISE') == (active_range is not None),
                'piece_correction_active_range_binding')
        return proper,operation,active_range,'sha256:'+fs.envelope.raw_sha256,fs
    return ranges,tuple(row(c,correction_role=True) for c in history),tuple(
        row(a,correction_role=False) for a in answer_sources)


def corrected_history_ranges(original, correction, *, as_of, prior_corrections=(), answer_sources=(),
                             circumstance_control=None, direct_feeling_correction_ids=(), correction_binding=None):
    ranges, rows, _ = _corrected_projection(original,correction,as_of=as_of,
        prior_corrections=prior_corrections,answer_sources=answer_sources,circumstance_control=circumstance_control,
        direct_feeling_correction_ids=direct_feeling_correction_ids, correction_binding=correction_binding)
    return ranges,rows


def corrected_answer_ranges(source):
    _,_,rows = _corrected_projection(source.original,source.correction,as_of=source.as_of,
        prior_corrections=source.prior_corrections,answer_sources=source.answer_sources,
        circumstance_control=source.circumstance_control,
        direct_feeling_correction_ids=source.direct_feeling_correction_ids, correction_binding=source.correction_binding)
    return rows


def corrected_active_ranges(original, correction, *, as_of, prior_corrections=(), answer_sources=(),
                            circumstance_control=None, direct_feeling_correction_ids=(), correction_binding=None):
    ranges, rows = corrected_history_ranges(original, correction, as_of=as_of,
        prior_corrections=prior_corrections, answer_sources=answer_sources, circumstance_control=circumstance_control,
        direct_feeling_correction_ids=direct_feeling_correction_ids, correction_binding=correction_binding)
    _, operation, active_range, commitment, _ = rows[-1]
    return operation, ranges, active_range, commitment


def _validate_corrected_source(source):
    _require(type(source) is PieceCorrectedSourceSnapshot and source.opted_in is True,
        'piece_correction_opt_in_required')
    _require(source.original_commitment == 'sha256:' + _sha(source.original.saved_original_json)
        and type(source.corrected_result_identity) is str and bool(source.corrected_result_identity.strip())
        and source.corrected_result_identity not in {
            source.original.saved_input_id, source.correction.correction_id, source.correction.target_event_id},
        'piece_correction_source_binding')
    _require((not source.answer_sources and source.selected_answer_id is None
            and source.question_need_decision_identity is None)
        or (bool(source.answer_sources) and source.selected_answer_id == source.answer_sources[-1].answer_id
            and type(source.question_need_decision_identity) is str
            and bool(source.question_need_decision_identity.strip())), 'piece_correction_answer_opt_in')
    expected = corrected_active_ranges(source.original, source.correction, as_of=source.as_of,
        prior_corrections=source.prior_corrections, answer_sources=source.answer_sources,
        circumstance_control=source.circumstance_control,
        direct_feeling_correction_ids=source.direct_feeling_correction_ids, correction_binding=source.correction_binding)
    _require(expected == (source.correction_update_operation, source.original_active_ranges,
        source.correction_active_range, source.correction_commitment), 'piece_correction_active_range_binding')
    return next(s for s in _corrected_source_set(source.original, source.correction, as_of=source.as_of,
            prior_corrections=source.prior_corrections, answer_sources=source.answer_sources,
            circumstance_control=source.circumstance_control,
            direct_feeling_correction_ids=source.direct_feeling_correction_ids, correction_binding=source.correction_binding).sources
        if s.envelope.source_role == 'USER_INTERPRETATION_CORRECTION'
        and s.envelope.source_record_id == source.correction.correction_id)


def _correction_meaning(source):
    """Bind the qualified replacement to its real correction envelope."""
    from piece_v2_generation import PieceSourceSnapshot
    from .source_kernel import _evidence_id
    frozen = _validate_corrected_source(source)
    start, end = source.correction_active_range
    raw, owner = source.correction.explanation, source.original.owner_id
    literal = raw[start:end]
    from .piece_source import _qualified_self_topic, _literal_self_account
    from .cores.analysis.intent_compiler import _finite_feeling_proposition, _REPLACEMENT
    statement = literal if literal.endswith(tuple('。！？!?')) else literal + '。'
    # Resolving the exact whole-answer target above also permits a new
    # self-authored feeling. The old question is not a premise for that feeling.
    edit = _REPLACEMENT.fullmatch(raw.strip().rstrip('。．.'))
    replaces_answer = edit is not None and any(
        a.answer_text_private.strip().rstrip('。．.') == edit['old'].rstrip('。．.')
        for a in source.answer_sources)
    feeling = (_finite_feeling_proposition(statement[:-1])
        if source.circumstance_control is not None or source.direct_feeling_correction_ids or replaces_answer
        else None)
    bound_feeling = ((feeling is not None and feeling.actor == 'SELF')
                     or (replaces_answer and _supplemental_feeling_prefix_end(statement) == 0))
    _require(_qualified_self_topic(statement) is not None
        and (bound_feeling or (not source.direct_feeling_correction_ids and _literal_self_account(statement))),
        'piece_correction_replacement_not_self_contained')
    parsed = build_piece_source_meaning(PieceSourceSnapshot(owner, source.correction.correction_id,
        frozen.envelope.source_schema_version, statement), expected_owner_id=owner,
        expected_saved_input_id=source.correction.correction_id,
        expected_source_version=frozen.envelope.source_schema_version, bound_complete_clause=bound_feeling)
    _require(len(parsed.graph.nodes) == 1 and not parsed.role_bindings
        and not parsed.nominal_references and not parsed.personal_evaluations and not parsed.expression_scopes,
        'piece_correction_replacement_not_self_contained')
    field = next(e for e in frozen.evidence if e.field_path == 'memo')
    refs, ids = [], {}
    for local in parsed.evidence:
        a, b = start + local.scalar_start, start + min(local.scalar_end, len(literal))
        values = dict(source_span_id=local.source_span_id, field_path=field.field_path,
            element_index=field.element_index, field_utf8_start=field.field_utf8_start,
            field_utf8_end=field.field_utf8_end, scalar_start=a, scalar_end=b,
            utf8_start=field.field_utf8_start + len(raw[:a].encode('utf-8')),
            utf8_end=field.field_utf8_start + len(raw[:b].encode('utf-8')),
            field_sha256=field.field_sha256, literal_sha256=_sha(raw[a:b].encode('utf-8')))
        eid = _evidence_id(envelope_id=frozen.envelope.envelope_id, **values)
        ids[local.evidence_id] = eid
        refs.append(replace(local, evidence_id=eid, source_envelope_id=frozen.envelope.envelope_id, **values))
    graph = replace(parsed.graph, source_envelope_id=frozen.envelope.envelope_id,
        graph_id='piece-graph:' + _sha(canonical_json_bytes([frozen.envelope.envelope_id,
            parsed.graph.graph_id, list(source.correction_active_range)])),
        nodes=tuple(replace(n, value=literal, evidence_ids=tuple(ids[e] for e in n.evidence_ids))
            for n in parsed.graph.nodes),
        edges=tuple(replace(e, evidence_ids=tuple(ids[r] for r in e.evidence_ids)) for e in parsed.graph.edges),
        owner_dispositions=tuple(replace(o, evidence_refs=tuple(ids[e] for e in o.evidence_refs))
            for o in parsed.graph.owner_dispositions))
    values = {f.name: getattr(parsed, f.name) for f in fields(PieceSourceMeaning)}
    values.update(envelope=frozen.envelope, graph=graph, evidence=tuple(refs),
        sentences=tuple(replace(s, evidence_id=ids[s.evidence_id], source_start=start+s.source_start,
            source_end=start+min(s.source_end, len(literal))) for s in parsed.sentences))
    return PieceCorrectionMeaning(**values, source_snapshot=source, frozen_correction=frozen,
        active_range=source.correction_active_range)


def validate_correction_meaning(meaning):
    _require(type(meaning) is PieceCorrectionMeaning and meaning == _correction_meaning(meaning.source_snapshot),
        'piece_correction_evidence_binding')


def _supplemental_meaning(answer, owner_id, active_range=None, *, feeling_question_id=None,
                          bound_complete_clause=False, witnessed_concern=False):
    """Adapt existing finite grammar, then bind every node to its answer source.

    The temporary text view is only a parser input. It is not retained as
    semantic source or saved original, nor joined to the actual original.
    The returned graph and all evidence use the answer owner's real envelope.
    """
    from piece_v2_generation import PieceSourceSnapshot
    from .source_kernel import _evidence_id
    frozen = freeze_supplemental_answer(answer)
    _require(feeling_question_id is None or (feeling_question_id == answer.question_id and active_range is None),
             'piece_refined_question_binding')
    raw = answer.answer_text_private
    start, end = (0, len(raw)) if active_range is None else active_range
    _require(type(start) is int and type(end) is int and 0 <= start < end <= len(raw))
    literal = raw[start:end]
    # A source-bound complete SELF replacement can end at its closing quote.
    # The stop below is grammar-only. It never enters the node/evidence/raw
    # source and does not supply an omitted predicate or narrator.
    grammar_stop = active_range is not None and literal[-1] not in '。！？!?'
    if grammar_stop and bound_complete_clause:
        from .emlis_question import _REASON_PART, _WEIGHING_QUOTED_REVISION
        change = _WEIGHING_QUOTED_REVISION.fullmatch(raw.removesuffix('。'))
        _require(change and change.span('new') == active_range and _REASON_PART.fullmatch(literal)
            and 'も' not in literal, 'piece_refined_replacement_not_self_contained')
    elif grammar_stop:
        from .piece_source import _qualified_self_topic, _literal_self_account
        _require(_qualified_self_topic(literal + '。') is not None
                 and _literal_self_account(literal + '。'), 'piece_refined_replacement_not_self_contained')
    if (feeling_question_id and literal[-1] not in '。！？!?'
            and _supplemental_feeling_prefix_end(literal, bound_answer=True)):
        bound_complete_clause = True
    view = PieceSourceSnapshot(owner_id, answer.answer_id, answer.source_version,
                               literal + ('。' if grammar_stop else ''))
    parsed = build_piece_source_meaning(view, expected_owner_id=owner_id,
        expected_saved_input_id=answer.answer_id, expected_source_version=answer.source_version,
        bound_complete_clause=bound_complete_clause, supplemental_paragraphs=active_range is None)
    if witnessed_concern:
        from .emlis_question import witnessed_concern_answer_clauses
        clauses = witnessed_concern_answer_clauses(raw)
        _require(active_range is None and clauses is not None
            and tuple(n.value for n in parsed.graph.nodes) == tuple(clause + '。' for clause in clauses)
            and not (parsed.role_bindings or parsed.nominal_references
                     or parsed.personal_evaluations or parsed.expression_scopes),
            'piece_refined_answer_not_self_contained')
    _require(bool(frozen.evidence_refs))
    if active_range is not None:
        _require(len(parsed.graph.nodes) == 1 and not parsed.role_bindings
            and not parsed.nominal_references and not parsed.personal_evaluations
            and not parsed.expression_scopes, 'piece_refined_replacement_not_self_contained')
    field = frozen.evidence_refs[0]
    evidence = []
    ids = {}
    for local in parsed.evidence:
        local_end = min(local.scalar_end, len(literal))
        quote = literal[local.scalar_start:local_end]
        values = dict(source_span_id=local.source_span_id, field_path=field.field_path,
            element_index=field.element_index, field_utf8_start=field.field_utf8_start,
            field_utf8_end=field.field_utf8_end, scalar_start=start + local.scalar_start,
            scalar_end=start + local_end,
            utf8_start=field.field_utf8_start + len(raw[:start + local.scalar_start].encode('utf-8')),
            utf8_end=field.field_utf8_start + len(raw[:start + local_end].encode('utf-8')),
            field_sha256=field.field_sha256, literal_sha256=_sha(quote.encode('utf-8')))
        eid = _evidence_id(envelope_id=frozen.envelope.envelope_id, **values)
        ids[local.evidence_id] = eid
        evidence.append(replace(local, evidence_id=eid,
            source_envelope_id=frozen.envelope.envelope_id, **values))
    graph = replace(parsed.graph,
        graph_id='piece-graph:' + _sha(canonical_json_bytes(
            [frozen.envelope.envelope_id, parsed.graph.graph_id] if active_range is None else
            [frozen.envelope.envelope_id, parsed.graph.graph_id, list(active_range)])),
        source_envelope_id=frozen.envelope.envelope_id,
        nodes=tuple(replace(n, value=literal if grammar_stop else n.value,
                            evidence_ids=tuple(ids[e] for e in n.evidence_ids))
                    for n in parsed.graph.nodes),
        edges=tuple(replace(e, evidence_ids=tuple(ids[r] for r in e.evidence_ids))
                    for e in parsed.graph.edges),
        owner_dispositions=tuple(replace(o, evidence_refs=tuple(ids[e] for e in o.evidence_refs))
                                 for o in parsed.graph.owner_dispositions))
    values = {f.name: getattr(parsed, f.name) for f in fields(PieceSourceMeaning)}
    values.update(envelope=frozen.envelope, graph=graph, evidence=tuple(evidence),
        sentences=tuple(replace(s, evidence_id=ids[s.evidence_id],
            source_start=start + s.source_start, source_end=start + min(s.source_end, len(literal)))
            for s in parsed.sentences))
    return PieceSupplementalMeaning(**values, frozen_answer=frozen, grammar_owner_id=owner_id,
        active_range=active_range, feeling_question_id=feeling_question_id, witnessed_concern=witnessed_concern)


def validate_supplemental_meaning(meaning):
    _require(type(meaning) is PieceSupplementalMeaning
             and type(meaning.frozen_answer) is FrozenSupplementalAnswer)
    # Re-derive parser/evidence only, never the author. Saved re-read below
    # does not enter this function; this is generation-time source validation.
    _require(type(meaning.grammar_owner_id) is str and bool(meaning.grammar_owner_id.strip()))
    expected = _supplemental_meaning(meaning.frozen_answer.source, meaning.grammar_owner_id, meaning.active_range,
                                     feeling_question_id=meaning.feeling_question_id,
                                     bound_complete_clause=meaning.bound_complete_clause,
                                     witnessed_concern=meaning.witnessed_concern)
    # The grammar's local owner is not part of its graph/source identity.
    _require(meaning == expected, 'piece_refined_answer_evidence_binding')



def _active_original_meaning(source, ranges, *, effective_round_sources=False):
    """Keep complete surviving nodes at their original field/envelope offsets.

    Saved-source admission supplies the shared Emlis update proof. This view
    does not infer a target, splice an envelope or connect across a removal.
    """
    from .piece_source import (piece_text_nodes, _qualified_self_topic,
                               _selected_feeling_bindings)
    full = build_piece_source_meaning(source, expected_owner_id=source.owner_id,
        expected_saved_input_id=source.saved_input_id, expected_source_version=source.source_version)
    _require(type(ranges) is tuple and bool(ranges), 'piece_refined_active_range_binding')
    by_range = {(ref.field_path, ref.scalar_start, ref.scalar_end): ref for ref in full.evidence}
    _require(all(type(item) is tuple and len(item) == 3
        and type(item[0]) is str and type(item[1]) is int and type(item[2]) is int
        and item in by_range for item in ranges)
        and len(set(ranges)) == len(ranges), 'piece_refined_active_range_binding')
    chosen = {by_range[item].source_span_id for item in ranges}
    nodes = tuple(node for node in piece_text_nodes(full) if node.node_id in chosen)
    evidence = tuple(ref for ref in full.evidence if ref.source_span_id in chosen)
    _require(tuple((ref.field_path, ref.scalar_start, ref.scalar_end) for ref in evidence) == ranges,
             'piece_refined_active_range_binding')
    removed = tuple(node for node in piece_text_nodes(full) if node.node_id not in chosen)
    _require((effective_round_sources or len(removed) == 1)
        and all(_qualified_self_topic(node.value) is not None for node in removed),
             'piece_refined_update_not_supported')
    # An antecedent or its dependent may not be silently reattached after
    # removal. Within-node conditions/evaluations survive only in full.
    _require(not full.role_bindings
        and not any(row.node_id in {node.node_id for node in removed}
                    for row in (*full.expression_scopes, *full.personal_evaluations))
        and not any(node.node_id in (ref.antecedent_node_id, ref.reference_node_id)
                    for node in removed for ref in full.nominal_references),
        'piece_refined_update_dependency_not_supported')
    sentences = tuple(row for row in full.sentences if row.node_id in chosen)
    edges = tuple(row for row in full.graph.edges
                  if row.source_node_id in chosen and row.target_node_id in chosen)
    owners = tuple(node.owner_id for node in nodes)
    graph = replace(full.graph,
        graph_id='piece-graph:' + _sha(canonical_json_bytes([full.graph.graph_id, [list(row) for row in ranges]])),
        nodes=nodes, edges=edges,
        owner_dispositions=tuple(row for row in full.graph.owner_dispositions
                                 if row.meaning_owner_id in owners),
        required_owner_refs=owners,
        owner_universe_digest=_sha(json.dumps(owners).encode()))
    selected, selection_evidence, selection_contexts = _selected_feeling_bindings(source, nodes, evidence)
    values = {field.name: getattr(full, field.name) for field in fields(PieceSourceMeaning)}
    values.update(graph=graph, evidence=evidence, sentences=sentences,
        nominal_references=tuple(row for row in full.nominal_references
            if row.antecedent_node_id in chosen and row.reference_node_id in chosen),
        personal_evaluations=tuple(row for row in full.personal_evaluations if row.node_id in chosen),
        expression_scopes=tuple(row for row in full.expression_scopes if row.node_id in chosen),
        selected_feelings=selected, selection_evidence=selection_evidence,
        selection_contexts=selection_contexts)
    return PieceActiveOriginalMeaning(**values, active_ranges=ranges,
                                      effective_round_sources=effective_round_sources)


def validate_active_original_meaning(meaning):
    _require(type(meaning) is PieceActiveOriginalMeaning
             and meaning == _active_original_meaning(meaning.saved_snapshot, meaning.active_ranges,
                 effective_round_sources=meaning.effective_round_sources),
             'piece_refined_active_range_binding')


def supplemental_statement_view(meaning, node):
    """A grammar-only terminator for one already qualified replacement."""
    if (type(meaning) in (PieceSupplementalMeaning, PieceCorrectionMeaning) and meaning.active_range is not None
            and node in meaning.graph.nodes and not node.value.endswith(tuple('。！？!?'))):
        return node.value + '。'
    return node.value


def supplemental_complete_self_account(meaning):
    from .piece_source import _qualified_self_topic, _literal_self_account
    return (type(meaning) in (PieceSupplementalMeaning, PieceCorrectionMeaning) and meaning.active_range is not None
        and len(meaning.graph.nodes) == 1 and all(
            _qualified_self_topic(supplemental_statement_view(meaning, node)) is not None
            and ((type(meaning) is PieceCorrectionMeaning and meaning.bound_complete_clause)
                or _literal_self_account(supplemental_statement_view(meaning, node)))
            for node in meaning.graph.nodes))


def bound_future_concern_topic_span(meaning, sentence):
    """Use the exact time-topic range in a complete, bound original field."""
    if meaning.saved_snapshot is None or not meaning.bound_complete_clause:
        return None
    return bound_future_concern_source_topics(json.loads(meaning.saved_snapshot.saved_original_json)).get(sentence)


def refined_meaning_parts(meaning, plan):
    _require((meaning.original is None) == (plan.original_plan is None), 'piece_refined_plan_binding')
    parts = () if meaning.original is None else ((meaning.original, plan.original_plan),)
    _require(len(meaning.prior_revisions) == len(plan.prior_revision_plans),
             'piece_refined_plan_binding')
    parts += tuple(zip(meaning.prior_revisions, plan.prior_revision_plans, strict=True))
    if meaning.supplemental is not None:
        _require(plan.supplemental_plan is not None, 'piece_refined_plan_binding')
        parts += ((meaning.supplemental, plan.supplemental_plan),)
    else:
        operation = (meaning.source.correction_update_operation if type(meaning.source) is PieceCorrectedSourceSnapshot
                     else meaning.source.supplemental_update_operation)
        _require(plan.supplemental_plan is None and operation == 'WITHDRAW',
                 'piece_refined_plan_binding')
    return parts


def feeling_answer_for_grammar(text):
    """Normalize only the terminal boundary for a bound feeling, never its saved evidence."""
    if not text or text.endswith(('。', '？', '?')):
        return text
    return (text[:-1] if text.endswith(('！', '!')) else text) + '。'


def _supplemental_feeling_prefix_end(text, *, bound_answer=False):
    """Read a complete SELF feeling without changing its written time.

    The answer owner's NOW/THEN grammar supplies only a parse boundary. The
    original relative-time words remain in the proposition and its evidence;
    neither the original's recorded date nor its selected feeling fills them.
    """
    from piece_v2_expression import _SELF_TOPIC
    from .emlis_answer_update import _FEELING, _NOW, _THEN, colloquial_answer_time_feeling
    from .piece_source import _written_feeling_expression
    if bound_answer and type(text) is str:
        text = feeling_answer_for_grammar(text)
    if type(text) is not str or not text.endswith('。'):
        return None
    now = _NOW.match(text)
    prefix = now or _THEN.match(text)
    end = prefix.end() if prefix is not None else 0
    body = text[end:]
    if (bound_answer and prefix is not None
            and (_FEELING.fullmatch(body[:-1]) or now and colloquial_answer_time_feeling(body[:-1]))):
        return end
    topic = _SELF_TOPIC.fullmatch(body)
    if topic is None or not (
            _FEELING.fullmatch('私は' + topic['body'])
            or _written_feeling_expression(body, current_affirmative_only=False) is not None):
        return None
    return end


def supplemental_feeling_time_span(meaning, node):
    """Locate the written time prefix of a fully read answer feeling.

    This is a local temporal-token exemption, not a nominal-reference
    resolver. Other source types and references elsewhere remain unchanged.
    """
    from .emlis_answer_update import _NOW, _THEN
    if type(meaning) is not PieceSupplementalMeaning or node not in meaning.graph.nodes:
        return None
    bound = meaning.feeling_question_id is not None
    prefix = _THEN.match(node.value) or (_NOW.match(node.value) if bound else None)
    end = _supplemental_feeling_prefix_end(node.value, bound_answer=bound)
    return (0, end) if prefix is not None and end == prefix.end() else None


def supplemental_feeling_account(meaning):
    """Keep a complete explicit SELF feeling from its own answer field.

    The optional source-written NOW/THEN prefix stays in the unchanged KEEP
    proposition. It is never resolved to an absolute date or removed.
    """
    if type(meaning) is not PieceSupplementalMeaning or not meaning.graph.nodes:
        return False
    for node in meaning.graph.nodes:
        if _supplemental_feeling_prefix_end(node.value, bound_answer=meaning.feeling_question_id is not None) is None:
            return False
    return True


def _validate_feeling_circumstance_source(source):
    """Rebind exact authored sides of the authenticated single-answer relation."""
    bound = source.feeling_circumstance
    answer = source.supplemental
    original = json.loads(source.original.saved_original_json)
    memo = original['memo']
    answer_text = answer.answer_text_private
    _require(type(bound) is BoundFeelingCircumstance
        and type(memo) is str and not (original['memo_action'] or '').strip()
        and bound.question_id == answer.question_id and bound.answer_id == answer.answer_id
        and answer.round_index == 1 and source.supplemental_update_operation == 'ADD'
        and not source.effective_round_sources and source.feeling_question_id is None,
        'piece_feeling_circumstance_source_binding')
    for literal, span in ((memo, bound.feeling_range), (answer_text, bound.circumstance_range)):
        start, end = span
        _require(0 <= start < end <= len(literal) and not literal[:start].strip()
            and literal[end:].strip() in ('', '。', '！', '!')
            and not re.search(r'[\r\n?？「」『』]', literal), 'piece_feeling_circumstance_source_binding')


def feeling_circumstance_blocks(meaning):
    """Exact source clauses, plus the connective licensed by their saved Q&A."""
    if (type(meaning) is not PieceRefinedMeaning
            or type(meaning.source) is not PieceRefinedSourceSnapshot
            or meaning.source.feeling_circumstance is None):
        return None
    _validate_feeling_circumstance_source(meaning.source)
    parts = (meaning.original, meaning.supplemental)
    _require(all(part is not None and part.bound_complete_clause and not part.role_bindings
        and not part.nominal_references and not part.expression_scopes and len(part.graph.nodes) == 1
        for part in parts), 'piece_feeling_circumstance_source_binding')
    originals = tuple(part.graph.nodes[0].value for part in parts)
    complete = tuple(raw if raw.endswith(('。', '！', '!')) else raw + '。' for raw in originals)
    return originals, (complete[0], 'というのも、' + complete[1])


def validate_feeling_circumstance_body(meaning, blocks):
    """The only permitted new connector is the proved answer relationship."""
    admitted = feeling_circumstance_blocks(meaning)
    if admitted is None:
        return False
    originals, connected = admitted
    _require(len(blocks) == 2 and all(
        text in (raw, linked) or not raw.endswith(('。', '！', '!')) and text == raw + '。'
        for text, raw, linked in zip(blocks, originals, connected, strict=True)),
        'piece_feeling_circumstance_meaning_not_preserved')
    return True


def _saved_open_focus_paragraphs(memo: str) -> tuple[str, ...]:
    return tuple(line.strip() for line in SAVED_PIECE_PARAGRAPH_BREAK.split(memo) if line.strip())


OPEN_FOCUS_STATEMENT_STOPS = '。！!'


def saved_open_focus_sentences(memo: str) -> tuple[str, ...]:
    """Keep the exact original stops, including an omitted final stop."""
    pattern = rf'[^{OPEN_FOCUS_STATEMENT_STOPS}]*[{OPEN_FOCUS_STATEMENT_STOPS}]|[^{OPEN_FOCUS_STATEMENT_STOPS}]+$'
    return tuple(sentence for paragraph in _saved_open_focus_paragraphs(memo)
                 for sentence in re.findall(pattern, paragraph))


def complete_open_focus_paragraph(paragraph: str) -> str:
    return paragraph if paragraph.endswith(tuple(OPEN_FOCUS_STATEMENT_STOPS)) else paragraph + '。'


def answered_wish_clauses(source):
    """Return only the selected conditional wish and its independently disclaimed wish."""
    from .emlis_question import _OPEN_SELF_UNDERSTANDING
    from .emlis_self_understanding import self_understanding_wish_answer

    if type(source) is not PieceRefinedSourceSnapshot or source.answered_self_understanding is None:
        return ()
    memo = json.loads(source.original.saved_original_json)['memo'] or ''
    sentences = saved_open_focus_sentences(memo)
    focus = _OPEN_SELF_UNDERSTANDING.fullmatch(sentences[-1].rstrip(OPEN_FOCUS_STATEMENT_STOPS)) if sentences else None
    answer = source.supplemental.answer_text_private
    wish = self_understanding_wish_answer(answer, focus['activity']) if focus else None
    return saved_open_focus_sentences(answer) if wish and wish.denial is not None else ()


def answered_self_understanding_paragraphs(meaning):
    """Keep the author's uncertainty and the related conditional answer together."""
    if (type(meaning) is not PieceRefinedMeaning
            or type(meaning.source) is not PieceRefinedSourceSnapshot
            or meaning.source.answered_self_understanding is None):
        return None
    from .natural_reply import _SELF_UNDERSTANDING_CONDITIONAL_WISH

    source = meaning.source
    record = json.loads(source.original.saved_original_json)
    memo = (record['memo'] or '').strip()
    action = (record['memo_action'] or '').strip()
    answer = source.supplemental.answer_text_private.strip()
    conditional = _SELF_UNDERSTANDING_CONDITIONAL_WISH.fullmatch(answer)
    action_blocks = (action,) if action else ()
    memo_sentences = saved_open_focus_sentences(memo)
    if (not memo_sentences or conditional is None
            or source.answered_self_understanding.original_sentences != memo_sentences + action_blocks):
        return None
    memo_paragraphs = _saved_open_focus_paragraphs(memo)
    before, focus = memo_paragraphs[:-1], memo_paragraphs[-1]
    original_blocks = (*memo_paragraphs, *action_blocks, answer)
    # Keep the author's open question and later conditional answer as separate
    # sentences. The source proves a shared subject, but supplies no contrast.
    completed_focus = complete_open_focus_paragraph(focus)
    paragraphs = (*before, completed_focus + answer, *action_blocks)

    # Revalidate exact older drafts when their owners change image settings.
    negative = conditional['wish'].endswith('たくない')
    plain_focus = focus.removesuffix('。')
    join_plain_focus = not negative and plain_focus.endswith(('分からない', 'わからない'))
    if join_plain_focus:
        previous = plain_focus + 'けれど、' + answer
    else:
        previous = completed_focus + ('ただ、' if negative else 'たとえば、') + answer
    stored_paragraphs = (paragraphs, (*before, previous, *action_blocks))
    if join_plain_focus or (negative and not before and memo.endswith('。')):
        stored_paragraphs += ((*before, completed_focus + 'たとえば、' + answer, *action_blocks),)
    return original_blocks, stored_paragraphs, len(before)


def grouped_answered_thought_blocks(answered, blocks):
    """Restore the authored boundaries only from the exact packed writer text."""
    if answered is None:
        return None
    original_blocks, _, focus_index = answered
    if focus_index < 1 or len(original_blocks) != 4:
        return None
    memo_count = focus_index + 1
    packed = (''.join(original_blocks[:memo_count]), *original_blocks[memo_count:])
    return original_blocks if blocks == packed else None


def relative_feeling_anchor_blocks(meaning, plan):
    """Resolve one optional, source-bound clarification of the answer's time."""
    if (type(meaning) is not PieceRefinedMeaning
            or type(meaning.source) is not PieceRefinedSourceSnapshot):
        return None
    source = meaning.source
    anchor = source.relative_feeling_anchor
    if (type(anchor) is not PieceRelativeFeelingAnchor
            or source.opted_in is not True or source.supplemental_update_operation != 'ADD'
            or source.effective_round_sources or source.feeling_circumstance is not None
            or source.supplemental.round_index != 1
            or anchor.question_id != source.feeling_question_id
            or anchor.question_id != source.supplemental.question_id
            or anchor.answer_id != source.supplemental.answer_id
            or meaning.original is None or type(meaning.supplemental) is not PieceSupplementalMeaning
            or len(meaning.supplemental.graph.nodes) != 1
            or len(plan.original_plan.block_node_ids) != 1
            or len(plan.supplemental_plan.block_node_ids) != 1
            or meaning.original.role_bindings or meaning.supplemental.role_bindings):
        return None
    record = json.loads(source.original.saved_original_json)
    memo, action = record['memo'], record['memo_action']
    answer = source.supplemental.answer_text_private
    start, end = anchor.event_range
    if (not memo or action or not answer.startswith('その時は')
            or meaning.supplemental.graph.nodes[0].value != answer
            or not 0 <= start < end <= len(memo)):
        return None
    event = memo[start:end]
    if (memo.find(event) != start or memo.find(event, start + 1) != -1
            or re.search(r'[\r\n。！？!?「」『』]', event)):
        return None
    return answer, event + answer[len('その'):]


def _complete_role_or_decision_answer(record, text, round_index):
    """A selected answer can be a complete Japanese clause without 私は.

    Reuse the Emlis grammar for the same saved event. Never complete a
    fragment with words from a question, an earlier answer or an observation.
    """
    from .emlis_question import (
        _ASSIGNED_ROLE_RESPONSE, _ROLE_IMAGE, _ROLE_WISH, _DECISION_VALUE,
        _decision_next, completed_reply, decision_boundary, listening_detail, _PRIOR_COMMITMENT, _WORK_PERSON,
    )
    memo, action = record.get('memo') or '', record.get('memo_action') or ''
    role = not action.strip() and _ASSIGNED_ROLE_RESPONSE.fullmatch(memo.strip())
    decision = completed_reply(memo, action)
    if not (role or decision):
        return False
    clause = text.removesuffix('。')
    if decision and isinstance(decision[2], dict) and decision[2].get('consultation'):
        # The listener can state a personal impression or a wish. To
        # carry a speaker's behaviour on its own, require the answer
        # itself to name the speaker, not a pronoun or an omitted subject.
        if clause.endswith(('から', 'ので')):
            return False
        detail = listening_detail(decision, clause, round_index)
        if not detail:
            return False
        if round_index == 2:
            return detail['who'] == decision[2]['consultation']
        return not detail.groupdict().get('who')
    if round_index == 3:
        # 「断ります」 alone could falsely look like the actual reply.
        # The answer must independently state the conditional.
        if (decision and '仕事' in (record.get('category') or ())
                and not isinstance(decision[2], dict) and re.fullmatch(_WORK_PERSON, decision[2]['person'] or '')
                and (limit := _PRIOR_COMMITMENT.fullmatch(clause)) and limit['condition']):
            return True
        value = _DECISION_VALUE.fullmatch(clause)
        return bool(value and re.fullmatch(r'[一-鿿々ぁ-ゖァ-ヺー]+', value[1]))
    if role:
        return bool((round_index == 1 and _ROLE_IMAGE.fullmatch(clause))
                    or (round_index == 2 and _ROLE_WISH.fullmatch(clause)))
    work = '仕事' in (record.get('category') or ())
    if round_index == 2:
        return bool(decision_boundary(decision[0], clause, work))
    return bool(round_index == 1 and clause.endswith(('からです', 'からでした', 'ためです', 'ためでした'))
                and _decision_next(decision[0], [clause], work))


def supplemental_task_emphasis_span(meaning, node):
    """In a bound reason like 資料作りそのものに興味があった, その modifies no missing noun."""
    from .emlis_question import _INTEREST_REASON, authored_decision_reason

    if (type(meaning) is not PieceSupplementalMeaning or not meaning.bound_complete_clause
            or meaning.frozen_answer.source.round_index != 1
            or node.value != meaning.frozen_answer.source.answer_text_private):
        return None
    match = _INTEREST_REASON.fullmatch(authored_decision_reason(node.value) or '')
    if match and node.value.startswith('そのもの', match.end('subject')):
        start = match.end('subject')
        return start, start + len('その')
    return None


def build_refined_meaning(request):
    from piece_v2_generation import PieceSourceSnapshot
    from .piece_deep_insight import PieceDeepInsightSourceSnapshot, build_deep_insight_piece_meaning
    source = request.source
    if type(source) is PieceDeepInsightSourceSnapshot:
        return build_deep_insight_piece_meaning(request)
    if type(source) is PieceCorrectedSourceSnapshot:
        _validate_corrected_source(source)
        original = source.original
        _require(original.owner_id == request.expected_owner_id
            and original.saved_input_id == request.expected_saved_input_id
            and original.source_version == request.expected_source_version, 'piece_correction_source_binding')
        active = (_active_original_meaning(original, source.original_active_ranges,
            effective_round_sources=bool(source.prior_corrections or source.answer_sources))
            if source.original_active_ranges else None)
        prior = []
        for answer,operation,active_range,_,view in corrected_answer_ranges(source):
            if operation != 'WITHDRAW' and (operation == 'REVISE' or answer.answer_id == source.selected_answer_id):
                bound = view.feeling_circumstance_ranges is not None
                prior.append(_supplemental_meaning(answer, original.owner_id, active_range,
                    feeling_question_id=answer.question_id if bound else None, bound_complete_clause=bound))
        for i, previous in enumerate(source.prior_corrections):
            prefix = source.prior_corrections[:i]
            op, ranges, active_range, commitment = corrected_active_ranges(
                original, previous, as_of=source.as_of, prior_corrections=prefix, answer_sources=source.answer_sources,
                circumstance_control=source.circumstance_control, correction_binding=source.correction_binding)
            if op == 'REVISE':
                child = replace(source, correction=previous, prior_corrections=prefix,
                    original_active_ranges=ranges, correction_update_operation=op,
                    correction_active_range=active_range, correction_commitment=commitment)
                prior.append(_correction_meaning(child))
        correction = (_correction_meaning(source) if source.correction_update_operation == 'REVISE' else None)
        return PieceRefinedMeaning(source, refined_source_ref(source), active, correction, tuple(prior))
    _require(type(source) is PieceRefinedSourceSnapshot)
    original, answer = source.original, source.supplemental
    _require(type(original) is PieceSourceSnapshot and type(answer) is SupplementalAnswerSource)
    _require(source.opted_in is True, 'piece_refined_opt_in_required')
    _require(source.supplemental_update_operation in {'ADD', 'REVISE', 'WITHDRAW'}, 'piece_refined_update_not_supported')
    _require(source.supplemental_owner_id == original.owner_id == request.expected_owner_id,
             'piece_refined_owner_mismatch')
    # Event identity and the logical question_id are distinct in saved Q2.
    # Their actual pairing is established by the saved-source adapter; this
    # pure constructor does not authenticate fabricated private snapshots.
    _require(type(source.question_need_decision_identity) is str
        and bool(source.question_need_decision_identity.strip()),
        'piece_refined_question_binding')
    _require(type(source.refined_result_identity) is str and bool(source.refined_result_identity.strip()))
    _require(type(answer.round_index) is int and 1 <= answer.round_index <= 3
             and answer.answer_id != original.saved_input_id,
             'piece_refined_answer_binding')
    _require(type(original.saved_original_json) is bytes,
             'piece_refined_saved_original_required')
    _require(source.original_commitment == 'sha256:' + _sha(original.saved_original_json),
             'piece_refined_original_commitment')
    frozen = freeze_supplemental_answer(answer)
    _require(source.supplemental_commitment == 'sha256:' + frozen.envelope.raw_sha256
        and source.original_commitment != source.supplemental_commitment,
        'piece_refined_answer_commitment')
    _require(type(source.effective_round_sources) is bool
        and type(source.prior_revisions) is tuple, 'piece_refined_active_range_binding')
    circumstance = source.feeling_circumstance
    self_understanding = source.answered_self_understanding
    if self_understanding is not None:
        _require(type(self_understanding) is PieceAnsweredSelfUnderstanding
            and self_understanding.question_id == answer.question_id and answer.round_index == 1
            and source.supplemental_update_operation == 'ADD' and not source.effective_round_sources
            and circumstance is None, 'piece_refined_question_binding')
    witnessed_concern = False
    setting_detail = False
    record = json.loads(original.saved_original_json)
    complete_choice = (source.supplemental_update_operation == 'ADD' and not source.prior_revisions
        and _complete_role_or_decision_answer(record, answer.answer_text_private, answer.round_index))
    received_reason = source.received_reason_question_id is not None
    replacement = None
    compared_prior = False
    if source.compared_reply_question_id is not None:
        from .emlis_question import _REPEAT_OCCASION, compared_reply_reasons, _WEIGHING_QUOTED_REVISION, _REASON_PART
        occasion = _REPEAT_OCCASION.fullmatch((record.get('memo') or '').strip().rstrip('。．.！!'))
        _require(source.compared_reply_question_id == answer.question_id
            and not received_reason and circumstance is None and self_understanding is None
            and occasion is not None, 'piece_refined_question_binding')
        if answer.round_index == 1:
            _require(source.supplemental_update_operation == 'ADD' and not source.effective_round_sources
                and answer.answer_text_private.removesuffix('。').endswith('からです')
                and compared_reply_reasons([answer.answer_text_private]), 'piece_refined_question_binding')
        elif source.prior_revisions:
            from .emlis_question import _COMPARISON_INTENT
            _require(answer.round_index == 3 and source.supplemental_update_operation == 'ADD'
                and source.effective_round_sources and len(source.prior_revisions) == 1
                and source.prior_revisions[0][0].round_index == 2
                and _COMPARISON_INTENT.fullmatch(answer.answer_text_private.removesuffix('。')),
                'piece_refined_question_binding')
            compared_prior = True
        else:
            match = _WEIGHING_QUOTED_REVISION.fullmatch(answer.answer_text_private.removesuffix('。'))
            _require(answer.round_index in (2, 3) and source.supplemental_update_operation == 'REVISE'
                and source.effective_round_sources and match and _REASON_PART.fullmatch(match['new'])
                and match.span('new') == source.supplemental_active_range
                and 'も' not in match['new'], 'piece_refined_question_binding')
            replacement = match['new']
        complete_choice = True
    if received_reason:
        from .emlis_answer_update import _EXPERIENCE_REASON_ANSWER, _THEN
        from .piece_source import _contact_reply
        _require(source.received_reason_question_id == answer.question_id and answer.round_index == 1
            and source.supplemental_update_operation == 'ADD' and not source.effective_round_sources
            and circumstance is None and self_understanding is None
            and _EXPERIENCE_REASON_ANSWER.fullmatch(_THEN.sub('', answer.answer_text_private.removesuffix('。'))),
            'piece_refined_question_binding')
    if circumstance is not None:
        _validate_feeling_circumstance_source(source)
    if source.effective_round_sources:
        _require(bool(source.original_active_ranges)
            and len(source.prior_revisions) < answer.round_index,
            'piece_refined_active_range_binding')
        original_meaning = _active_original_meaning(original, source.original_active_ranges,
                                                   effective_round_sources=True)
        if complete_choice:
            # Do not let an answer refer back to a withdrawn request or action.
            complete_choice = (''.join(n.value for n in original_meaning.graph.nodes)
                               == (record.get('memo') or '') + (record.get('memo_action') or ''))
        prior = []
        rounds, ids = [], []
        for previous, active_range in source.prior_revisions:
            _require(type(previous) is SupplementalAnswerSource
                and previous.thread_id == answer.thread_id
                and previous.original_source_ref == answer.original_source_ref
                and 0 < previous.round_index < answer.round_index
                and previous.answer_id not in {original.saved_input_id, answer.answer_id},
                'piece_refined_answer_binding')
            rounds.append(previous.round_index); ids.append(previous.answer_id)
            prior.append(_supplemental_meaning(previous, original.owner_id, active_range,
                                                bound_complete_clause=compared_prior))
        _require(rounds == sorted(set(rounds)) and len(ids) == len(set(ids)),
                 'piece_refined_answer_binding')
        prior_revisions = tuple(prior)
        if source.supplemental_update_operation == 'WITHDRAW':
            _require(source.supplemental_active_range is None, 'piece_refined_active_range_binding')
            supplemental = None
        else:
            _require((source.supplemental_update_operation == 'REVISE')
                     == (source.supplemental_active_range is not None),
                     'piece_refined_active_range_binding')
            supplemental = _supplemental_meaning(answer, original.owner_id,
                source.supplemental_active_range, bound_complete_clause=complete_choice)
    elif source.supplemental_update_operation == 'ADD':
        _require(not source.prior_revisions, 'piece_refined_active_range_binding')
        _require(not source.original_active_ranges and source.supplemental_active_range is None,
                 'piece_refined_active_range_binding')
        _require(not re.search(r'訂正|撤回|ではなく|じゃなく|違います|違った', answer.answer_text_private),
                 'piece_refined_update_not_supported')
        from .emlis_question import witnessed_concern_answer_clauses
        from .setting_concern import setting_concern_detail
        witnessed_concern = bool(witnessed_concern_answer_clauses(answer.answer_text_private)
            and bound_future_concern_source_topics(record))
        # A first answer naming its own concern can stand beside the exact
        # original topic. Never promote the possibility to an actual event.
        setting_detail = (answer.round_index == 1
            and setting_concern_detail(record, answer.answer_text_private) is not None)
        original_meaning = build_piece_source_meaning(original,
            expected_owner_id=request.expected_owner_id,
            expected_saved_input_id=request.expected_saved_input_id,
            expected_source_version=request.expected_source_version,
            bound_contact_reply=received_reason and bool(_contact_reply(record.get('memo_action'))),
            bound_complete_clause=circumstance is not None or witnessed_concern or setting_detail)
        supplemental = _supplemental_meaning(answer, original.owner_id,
            feeling_question_id=source.feeling_question_id,
            bound_complete_clause=circumstance is not None or setting_detail or complete_choice or received_reason or (
                self_understanding is not None and not answered_wish_clauses(source)),
            witnessed_concern=witnessed_concern)
    else:
        original_meaning = _active_original_meaning(original, source.original_active_ranges)
        if source.supplemental_update_operation == 'REVISE':
            _require(type(source.supplemental_active_range) is tuple
                     and len(source.supplemental_active_range) == 2,
                     'piece_refined_active_range_binding')
            supplemental = _supplemental_meaning(answer, original.owner_id, source.supplemental_active_range)
        else:
            _require(source.supplemental_active_range is None, 'piece_refined_active_range_binding')
            supplemental = None
    if supplemental is not None and circumstance is None and self_understanding is None and not witnessed_concern and not setting_detail:
        _require(((complete_choice or received_reason) and tuple(n.value for n in supplemental.graph.nodes) == (replacement or answer.answer_text_private,))
                 or all(re.match(r'^(?:(?:以前|当時|今|現在|これから)[はも][、，,]\s*)?'
                             r'(?:私|わたし|僕|ぼく|俺|おれ)(?:は|が|にとって)', n.value)
                     or supplemental_feeling_time_span(supplemental, n) is not None
                     for n in supplemental.graph.nodes), 'piece_refined_answer_not_self_contained')
    return PieceRefinedMeaning(source, refined_source_ref(source), original_meaning, supplemental,
                              prior_revisions if source.effective_round_sources else ())


def refined_source_roles(source):
    from .piece_deep_insight import PieceDeepInsightSourceSnapshot, DEEP_INSIGHT_ANSWER_ROLE
    if type(source) is PieceDeepInsightSourceSnapshot:
        return ('ORIGINAL_USER_INPUT', DEEP_INSIGHT_ANSWER_ROLE)
    if type(source) is PieceCorrectedSourceSnapshot:
        return (('ORIGINAL_USER_INPUT','SUPPLEMENTAL_ANSWER','USER_INTERPRETATION_CORRECTION')
            if source.answer_sources else ('ORIGINAL_USER_INPUT','USER_INTERPRETATION_CORRECTION'))
    return ('ORIGINAL_USER_INPUT','SUPPLEMENTAL_ANSWER')


def _plans(meaning):
    from .piece_v1c import compile_piece_artifact_plan
    self_understanding = (meaning.source.answered_self_understanding
                          if type(meaning.source) is PieceRefinedSourceSnapshot else None)
    return PieceRefinedPlan(meaning.source_ref,
        compile_piece_artifact_plan(meaning.original, answered_self_understanding=self_understanding)
        if meaning.original is not None else None,
        compile_piece_artifact_plan(meaning.supplemental, confirmed_answer=answered_wish_clauses(meaning.source))
        if meaning.supplemental is not None else None,
        source_roles=refined_source_roles(meaning.source),
        prior_revision_plans=tuple(compile_piece_artifact_plan(part) for part in meaning.prior_revisions))


def _corrected_original_fields(meaning, plan):
    if (type(meaning) is not PieceRefinedMeaning or meaning.original is None or meaning.supplemental is None
            or len(meaning.prior_revisions) != 1
            or tuple(len(p.block_node_ids) for _, p in refined_meaning_parts(meaning, plan)) != (2, 1, 1)):
        return None
    source = meaning.source
    if type(source) is PieceCorrectedSourceSnapshot:
        if (source.correction_update_operation != 'REVISE' or source.prior_corrections
                or len(source.answer_sources) < 2
                or meaning.prior_revisions[0].envelope.source_record_id != source.selected_answer_id):
            return None
    elif (type(source) is not PieceRefinedSourceSnapshot or source.compared_reply_question_id is None
            or not source.prior_revisions):
        return None
    from piece_v2_content_policy import _piece_model_source_blocks
    original = json.loads(meaning.source.original.saved_original_json)
    fields = original['memo'], original['memo_action']
    if (all(fields) and fields[0].endswith(('。', '！', '!'))
            and _piece_model_source_blocks(meaning.original, plan.original_plan) == fields):
        return fields


def pack_corrected_original(meaning, plan, blocks):
    """Only the exact, complete original fields may share a display paragraph."""
    if len(blocks) == 4 and _corrected_original_fields(meaning, plan) == blocks[:2]:
        return (blocks[0] + blocks[1], *blocks[2:])
    return blocks


def split_corrected_original(meaning, plan, blocks):
    if len(blocks) == 3 and type(meaning) is PieceRefinedMeaning:
        fields = _corrected_original_fields(meaning, plan)
        if fields and blocks[0] == ''.join(fields):
            return (*fields, *blocks[1:])
    return blocks


def validate_refined_preservation(meaning, plan, artifact):
    from .piece_v1c import PieceArtifact, PieceGenerationRequest
    _require(type(meaning) is PieceRefinedMeaning and type(plan) is PieceRefinedPlan
        and type(artifact) is PieceArtifact and plan.source_ref == meaning.source_ref
        and meaning.source_ref == refined_source_ref(meaning.source)
        and plan.source_roles == refined_source_roles(meaning.source)
        and plan.eligible_formats == ('short_essay',), 'piece_refined_artifact_binding')
    source = meaning.source.original
    expected = build_refined_meaning(PieceGenerationRequest(
        'piece-refined-review', meaning.source, source.owner_id,
        source.saved_input_id, source.source_version))
    _require(meaning == expected, 'piece_refined_artifact_source_binding')
    validate_candidate_text(artifact.content_payload())
    _require(artifact.format_type == 'short_essay' and artifact.eligible_formats == ('short_essay',)
        and artifact.piece_text == '\n\n'.join(artifact.body_blocks)
        and artifact.piece_text_hash == _sha(artifact.piece_text.encode()),
        'piece_refined_artifact_binding')
    if validate_feeling_circumstance_body(meaning, artifact.body_blocks):
        check_existing_detectors(artifact.piece_text)
        return
    parts = refined_meaning_parts(meaning, plan)
    reviewed = split_corrected_original(meaning, plan, artifact.body_blocks)
    _require(len(reviewed) == sum(len(child.block_node_ids) for _, child in parts),
        'piece_refined_artifact_binding')
    offset = 0
    for part, child_plan in parts:
        blocks = reviewed[offset:offset + len(child_plan.block_node_ids)]
        offset += len(blocks)
        text = '\n\n'.join(blocks)
        child = PieceArtifact(blocks, text, _sha(text.encode()), 'short_essay', ('short_essay',))
        validate_source_meaning_preservation(part, child_plan, child)
    check_existing_detectors(artifact.piece_text)


def realize_refined_piece_artifact(meaning, plan, *, tier, requested_format):
    """Use the sole Piece author for each qualified partition, in order."""
    from .piece_v1c import PieceArtifact, realize_piece_artifact
    _require(plan == _plans(meaning), 'piece_refined_plan_binding')
    choose_format(tier=tier, requested=requested_format,
                  eligible=('short_essay',), recommended='short_essay')
    circumstance = feeling_circumstance_blocks(meaning)
    if circumstance is not None:
        blocks = circumstance[1]
    else:
        parts = tuple(realize_piece_artifact(part, child, tier='free', requested_format=None)
            for part, child in refined_meaning_parts(meaning, plan))
        blocks = pack_corrected_original(meaning, plan, tuple(b for p in parts for b in p.body_blocks))
    text = '\n\n'.join(blocks)
    artifact = PieceArtifact(blocks, text, _sha(text.encode()), 'short_essay', ('short_essay',))
    validate_refined_preservation(meaning, plan, artifact)
    return artifact


def generate_refined_piece(request):
    from .piece_v1c import PieceEngineOutcome
    from piece_v2_contract import PieceContractError
    meaning = plan = None
    try:
        meaning = build_refined_meaning(request)
        plan = _plans(meaning)
        # Both partitions use the unchanged sole author. There is no author
        # for inferred bridges, no raw-text append and no generated Emlis text.
        artifact = realize_refined_piece_artifact(meaning, plan, tier=request.tier,
                                                  requested_format=request.requested_format)
        return PieceEngineOutcome(EngineStatus.GENERATED, ('piece_refined_source_plan_generated',),
                                   meaning, plan, artifact)
    except PieceContractError as exc:
        return PieceEngineOutcome(EngineStatus.UNAVAILABLE, (exc.detail or 'piece_refined_unavailable',),
                                   meaning, plan)
    except Exception:
        return PieceEngineOutcome(EngineStatus.UNAVAILABLE, ('piece_refined_internal_failure',))


def serialize_refined_piece(outcome):
    _require(outcome.status == EngineStatus.GENERATED and outcome.artifact is not None)
    validate_refined_preservation(outcome.source_meaning, outcome.artifact_plan, outcome.artifact)
    state = dict(schema_version='piece.refined_private_saved.v1',
        source_ref=outcome.source_meaning.source_ref,
        sources=_source_payload(outcome.source_meaning.source),
        plan=asdict(outcome.artifact_plan), artifact=asdict(outcome.artifact))
    if ((type(outcome.source_meaning.source) is PieceCorrectedSourceSnapshot
            and not outcome.source_meaning.source.prior_corrections
            and not outcome.source_meaning.source.answer_sources)
            or (type(outcome.source_meaning.source) is PieceRefinedSourceSnapshot
                and not outcome.source_meaning.source.effective_round_sources)):
        del state['plan']['prior_revision_plans']
    # Private dataclass tuples become JSON arrays; the existing canonical
    # contract deliberately rejects Python tuples as public request values.
    return canonical_json_bytes(json.loads(json.dumps(state, ensure_ascii=False, allow_nan=False)))


def read_saved_refined_artifact(raw, *, expected_state_sha256):
    """Read exact saved bytes; expected digest belongs to the trusted store.

    This is private file persistence, not Piece SQL/preview authority. No
    parser, source reader, compiler, author, Engine or model runs on re-read.
    """
    from .piece_v1c import PieceArtifact
    _require(type(raw) is bytes and _sha(raw) == expected_state_sha256,
             'piece_refined_saved_integrity')
    try:
        row = json.loads(raw)
        _require(row['schema_version'] == 'piece.refined_private_saved.v1')
        a = row['artifact']
        artifact = PieceArtifact(tuple(a['body_blocks']), a['piece_text'], a['piece_text_hash'],
                                 a['format_type'], tuple(a['eligible_formats']))
        validate_candidate_text(artifact.content_payload())
        _require(artifact.piece_text == '\n\n'.join(artifact.body_blocks)
            and artifact.piece_text_hash == _sha(artifact.piece_text.encode()))
        return artifact
    except (ValueError, KeyError, TypeError):
        raise unavailable('piece_refined_saved_integrity') from None
