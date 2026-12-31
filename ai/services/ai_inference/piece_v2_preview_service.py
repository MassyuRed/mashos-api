"""Saved-source preparation and internal reviewed-artifact issuance.

prepare_original retains its pre-issuance contract. issue_prepared_original
connects an already prepared CMEE/B9 artifact to the existing B5 store only
when a supplied server reviewer accepts that exact source and artifact.
An explicitly selected refined answer uses its separate source and canonical
stored lineage through the same preparation, review and replay boundaries.
No reviewer, renderer or TTL default, HTTP registration or production effect
is introduced. The B5 SQL overload binds current source/tier through the write.
Read-only restart lookup is available without the in-memory prepared object.
Persisted visual mutation reuses the author-free reviewer and recipe builder,
preserving the issued body and lifetime behind revision/source fences. Runtime
registration, UI mutation and production acceptance remain separate.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import re
from time import perf_counter
from uuid import UUID

from emlis_ai_current_input_bundle import EMLIS_CURRENT_INPUT_BUNDLE_SCHEMA_VERSION
from piece_v2_contract import (
    SELECTED_TEXTS_PIECE_SOURCE_KIND, validate_selected_piece_ref,
    DEEP_INSIGHT_PIECE_SOURCE_KIND, SAVED_ORIGINAL_PIECE_SOURCE_KIND, PIECE_V2_CONTRACT_VERSIONS, PieceContractError,
    canonical_json_bytes, canonical_sha256_hex, saved_original_piece_ref, validate_deep_insight_piece_ref,
    validate_piece_text_binding,
)
from piece_v2_generation import (
    PieceSourceSnapshot, generate_piece_candidate, saved_original_adjusted_piece, saved_original_literal_piece,
)
from piece_v2_source_adapter import (
    PieceSavedSelectedHandoff, project_saved_selected_source,
    PieceSavedHandoff, PieceSavedRefinedHandoff, PieceSavedCorrectedHandoff, PieceSavedDeepInsightHandoff,
    PieceSavedSourceAdapter, project_saved_deep_insight_source,
    project_saved_original_source, project_saved_refined_source,
    project_saved_refined_lineage, project_saved_refined_fence,
    project_saved_corrected_source,
)
from piece_v2_visual import (BODY_LAYOUT_OPTIONS, EXPANDED_PALETTE_RENDERERS,
                             build_selected_visual_recipe, require_piece_visual_selection,
                             validate_visual_recipe, visual_selection_from_recipe)
from request_metrics import set_metric

_SOURCE_FIELDS = frozenset({
    'source_input_id', 'source_input_version', 'source_input_bundle_commitment',
    'emlis_observation_stage', 'emlis_observation_result_identity',
    'question_need_decision_identity', 'supplemental_answer_identity',
})
_VISUAL_FIELDS = frozenset({'theme_id', 'aspect_ratio', 'branding_mode'})
_OPTIONAL_VISUAL_FIELDS = frozenset({
    'font_style_id', 'text_color_id', 'text_alignment', 'text_size',
    'background_style', 'frame_style', 'accent_style', 'text_color', 'background_color',
    *BODY_LAYOUT_OPTIONS,
})
_REQUEST_FIELDS = frozenset({'source_ref', 'requested_format', 'visual_selection'})
_LAYOUT_FIT_FIELDS = frozenset({
    'preview_id', 'expected_preview_revision', 'expected_visual_recipe_hash', 'max_characters',
})
_COMMITMENT = re.compile(r'sha256:[0-9a-f]{64}')
_FORMAT_FAILURES = frozenset({'tier_invalid', 'format_choice_not_admitted', 'format_not_eligible'})
_FIT_OUTPUT_REJECTIONS = frozenset({
    'piece_model_meaning_unassessed_or_changed', 'content_envelope',
})
_SAFETY_FAILURES = frozenset({
    'existing_safety_detector', 'hidden_control', 'malformed_unicode', 'credential_like_material',
})
_SERVICE_ERRORS = frozenset({
    'PIECE_REQUEST_INVALID', 'PIECE_AUTH_REQUIRED', 'PIECE_SOURCE_NOT_FOUND',
    'PIECE_SOURCE_NOT_ELIGIBLE', 'PIECE_FORMAT_NOT_ELIGIBLE',
    'PIECE_VISUAL_SELECTION_NOT_ALLOWED', 'PIECE_SAFETY_UNAVAILABLE',
    'PIECE_HASH_MISMATCH', 'PIECE_CONFLICT', 'PIECE_TEMPORARILY_UNAVAILABLE',
})
_ORIGINAL_HANDOFF_TYPES = (PieceSavedHandoff, PieceSavedSelectedHandoff)
_HANDOFF_TYPES = (*_ORIGINAL_HANDOFF_TYPES, PieceSavedRefinedHandoff, PieceSavedCorrectedHandoff,
                  PieceSavedDeepInsightHandoff)
_APPLICATION_MODEL = object()
# Request-private acquisition only. Entries disappear when the last waiter
# exits; this is neither a persisted preview reservation nor a result cache.
_MODEL_INFLIGHT = {}
_MAX_MODEL_INFLIGHT = 100
_MAX_PROVIDER_CALLS = 32
_MODEL_UNAVAILABLE = frozenset({'TIMEOUT', 'TOKEN_LIMIT', 'PROVIDER_ERROR',
                              'EMPTY', 'INVALID_FORMAT', 'UNKNOWN_FINISH'})


async def _shared_model_receipt(owner, key, fingerprint, source, prepared, *,
                                retain=None, source_request=None):
    from piece_model_source import call_piece_model_source
    loop = asyncio.get_running_loop()
    slot = (loop, owner, key)
    entry = _MODEL_INFLIGHT.get(slot)
    if entry is not None:
        if entry['fingerprint'] != fingerprint or entry['source'] is not source:
            raise _error('PIECE_CONFLICT')
    else:
        if len(_MODEL_INFLIGHT) >= _MAX_MODEL_INFLIGHT:
            raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
        # Wait for a provider slot only after coalescing owner-bound retries.
        # All entries in this loop share the same slots until the last release.
        from piece_model_source import REQUEST_SECONDS
        slots = next((live['slots'] for (active_loop, _, _), live in _MODEL_INFLIGHT.items()
                      if active_loop is loop), None)
        if slots is None:
            slots = asyncio.Semaphore(_MAX_PROVIDER_CALLS)
        end = loop.time() + REQUEST_SECONDS

        async def acquire():
            try:
                async with asyncio.timeout_at(end):
                    async with slots:
                        return await call_piece_model_source(source, prepared, source_request=source_request)
            except TimeoutError:
                raise _error('PIECE_TEMPORARILY_UNAVAILABLE') from None

        task = loop.create_task(acquire())
        # Consume an exception even when all callers cancel. A provider task
        # owns no save/RPC and cannot publish a late result on its own.
        task.add_done_callback(lambda finished: None if finished.cancelled() else finished.exception())
        entry = dict(fingerprint=fingerprint, source=source, task=task, waiters=0, slots=slots)
        _MODEL_INFLIGHT[slot] = entry
    entry['waiters'] += 1
    held = False
    def release():
        entry['waiters'] -= 1
        if not entry['waiters']:
            if _MODEL_INFLIGHT.get(slot) is entry:
                del _MODEL_INFLIGHT[slot]
            if not entry['task'].done():
                entry['task'].cancel()
    try:
        receipt = await asyncio.shield(entry['task'])
        if retain is not None:
            # Hold only until this first issuance exits, including an awaiting
            # SQL ACK. A concurrent retry in that window reuses the receipt.
            retain.append(release)
            held = True
        return receipt
    finally:
        if not held:
            release()


def _model_source_request(handoff, value):
    """Construct the sole trusted Piece source request without model access."""
    from cocolon_meaning_experience_engine.piece_v1c import PieceGenerationRequest
    original = handoff.original
    return PieceGenerationRequest(
        request_id='piece-offline-candidate', source=_project_handoff_source(handoff),
        expected_owner_id=original.authenticated_owner_id,
        expected_saved_input_id=original.saved_input_id,
        expected_source_version=original.source_input_version,
        tier=original.subscription_tier, requested_format=value['requested_format'],
        layout_fit_max_characters=value['fit']['max_characters'] if 'fit' in value else None)


def _prepare_model_inputs(handoff, value):
    from cocolon_meaning_experience_engine.piece_semantic_admission import prepare_piece_model_request
    try:
        source_request = _model_source_request(handoff, value)
        return source_request, prepare_piece_model_request(source_request)
    except ValueError as exc:
        raise _error('PIECE_FORMAT_NOT_ELIGIBLE' if str(exc) == 'piece_model_format_not_supported'
                     else 'PIECE_SOURCE_NOT_ELIGIBLE') from None


def _literal_original(handoff, value):
    if type(handoff) not in _ORIGINAL_HANDOFF_TYPES or 'fit' in value:
        return None
    from piece_v2_submitted_note import saved_submitted_note
    requested = value['requested_format']
    if requested is None:
        source = _project_handoff_source(handoff)
        return saved_submitted_note(source) or saved_original_literal_piece(source)
    if requested == 'short_essay' and handoff.original.subscription_tier == 'premium':
        return saved_submitted_note(_project_handoff_source(handoff))
    return None


def _error(code: str) -> PieceContractError:
    return PieceContractError(code)


def _source_ref_from_lineage(lineage: dict) -> dict:
    """Project only the external references for the lineage's source kind."""
    if lineage.get('source_kind') == SAVED_ORIGINAL_PIECE_SOURCE_KIND:
        return saved_original_piece_ref(lineage)
    if lineage.get('source_kind') == SELECTED_TEXTS_PIECE_SOURCE_KIND:
        return {
            'source_kind': SELECTED_TEXTS_PIECE_SOURCE_KIND,
            'source_input_id': lineage['source_input']['source_input_id'],
            'source_commitment': lineage['selected_texts']['source_commitment'],
        }
    if lineage.get('source_kind') == DEEP_INSIGHT_PIECE_SOURCE_KIND:
        return {
            'source_kind': DEEP_INSIGHT_PIECE_SOURCE_KIND,
            'source_input_id': lineage['source_input']['source_input_id'],
            'deep_insight_question_id': lineage['deep_insight']['deep_insight_question_id'],
            'source_commitment': lineage['deep_insight']['source_commitment'],
        }
    result = {key: lineage['source_input'][key] for key in (
        'source_input_id', 'source_input_version', 'source_input_bundle_commitment')}
    result.update({key: lineage['observation'][key] for key in (
        'emlis_observation_stage', 'emlis_observation_result_identity',
        'question_need_decision_identity', 'supplemental_answer_identity')})
    return result


def _canonical_handoff_lineage(handoff) -> dict:
    if type(handoff) is PieceSavedCorrectedHandoff:
        project_saved_corrected_source(handoff)
        return handoff.lineage_payload()
    if type(handoff) is PieceSavedRefinedHandoff:
        return project_saved_refined_lineage(handoff, opted_in=True)
    if type(handoff) in (*_ORIGINAL_HANDOFF_TYPES, PieceSavedDeepInsightHandoff):
        return handoff.lineage_payload()
    raise _error('PIECE_REQUEST_INVALID')


def _project_handoff_source(handoff):
    if type(handoff) is PieceSavedSelectedHandoff:
        return project_saved_selected_source(handoff)
    if type(handoff) is PieceSavedDeepInsightHandoff:
        return project_saved_deep_insight_source(handoff)
    if type(handoff) is PieceSavedCorrectedHandoff:
        return project_saved_corrected_source(handoff)
    if type(handoff) is PieceSavedRefinedHandoff:
        return project_saved_refined_source(handoff, opted_in=True)
    if type(handoff) is PieceSavedHandoff:
        lineage = handoff.lineage_payload()
        return project_saved_original_source(handoff.original, source_stage=
            lineage.get('observation', {}).get('emlis_observation_stage', 'normal_observation'))
    raise _error('PIECE_REQUEST_INVALID')


def _source_texts(source) -> tuple[str, ...]:
    """Plaintext that can reach Piece model preparation from a saved source."""
    from cocolon_meaning_experience_engine.piece_deep_insight import PieceDeepInsightSourceSnapshot
    from cocolon_meaning_experience_engine.piece_refined import (
        PieceCorrectedSourceSnapshot, PieceRefinedSourceSnapshot,
    )

    if type(source) is PieceSourceSnapshot:
        return (source.original_text,)
    if type(source) is PieceDeepInsightSourceSnapshot:
        return (source.original.original_text, source.answer_text)
    if type(source) is PieceRefinedSourceSnapshot:
        return (source.original.original_text, source.supplemental.answer_text_private,
                *(answer.answer_text_private for answer, _ in source.prior_revisions))
    if type(source) is PieceCorrectedSourceSnapshot:
        return (source.original.original_text,
                # The target is a private locator in the AI response, not authored material.
                *(item.explanation for item in (source.correction, *source.prior_corrections)),
                *(answer.answer_text_private for answer in source.answer_sources))
    raise _error('PIECE_SOURCE_NOT_ELIGIBLE')


def _adjusted_original(handoff, value):
    """Reject unsafe raw sources before model IO, or retain a safe projection."""
    from piece_v2_content_policy import check_existing_detectors, choose_format
    from piece_v2_safe_transform import review_piece_source_text

    source = _project_handoff_source(handoff)
    # Let the owner choose a replacement before any model sees the label.
    # The memo-copy route checks the selected ranges and the result itself.
    if type(handoff) in _ORIGINAL_HANDOFF_TYPES:
        from piece_v2_submitted_note import unmasked_companion
        if unmasked_companion(source.original_text):
            raise _error('PIECE_SAFETY_UNAVAILABLE')
    try:
        for text in _source_texts(source):
            review = review_piece_source_text(text)
            if review.decision == 'unchanged':
                check_existing_detectors(text)
                continue
            if review.decision != 'adjusted' or type(handoff) not in _ORIGINAL_HANDOFF_TYPES:
                raise _error('PIECE_SAFETY_UNAVAILABLE')
            artifact = saved_original_adjusted_piece(source, review.text)
            choose_format(tier=handoff.original.subscription_tier, requested=value['requested_format'],
                          eligible=artifact.eligible_formats, recommended=artifact.format_type)
            return artifact
    except PieceContractError as exc:
        code = 'PIECE_FORMAT_NOT_ELIGIBLE' if exc.detail in _FORMAT_FAILURES else 'PIECE_SAFETY_UNAVAILABLE'
        raise _error(code) from None
    return None


async def _resolve_handoff(adapter, authorization, source_ref):
    """Only an explicitly selected answer enters the refined source owner."""
    if source_ref.get('source_kind') == SELECTED_TEXTS_PIECE_SOURCE_KIND:
        validate_selected_piece_ref(source_ref)
        handoff = await adapter.resolve_selected_handoff(authorization, source_ref['source_input_id'],
            expected_commitment=source_ref['source_commitment'])
        expected_type = PieceSavedSelectedHandoff
    elif source_ref.get('source_kind') == DEEP_INSIGHT_PIECE_SOURCE_KIND:
        validate_deep_insight_piece_ref(source_ref)
        handoff = await adapter.resolve_deep_insight_handoff(authorization, source_ref['source_input_id'],
            question_id=source_ref['deep_insight_question_id'])
        expected_type = PieceSavedDeepInsightHandoff
    elif source_ref['emlis_observation_stage'] == 'corrected_observation':
        if (source_ref.get('question_need_decision_identity') is None) != (source_ref.get('supplemental_answer_identity') is None):
            raise _error('PIECE_SOURCE_NOT_ELIGIBLE')
        if source_ref.get('supplemental_answer_identity') is None:
            handoff = await adapter.resolve_corrected_handoff(authorization, source_ref['source_input_id'])
        else:
            handoff = await adapter.resolve_corrected_handoff(authorization, source_ref['source_input_id'],
                supplemental_answer_identity=source_ref['supplemental_answer_identity'])
        expected_type = PieceSavedCorrectedHandoff
    elif source_ref['emlis_observation_stage'] == 'refined_observation':
        if not source_ref.get('supplemental_answer_identity') or not source_ref.get('question_need_decision_identity'):
            raise _error('PIECE_SOURCE_NOT_ELIGIBLE')
        handoff = await adapter.resolve_refined_handoff(authorization, source_ref['source_input_id'],
            supplemental_answer_identity=source_ref['supplemental_answer_identity'], opted_in=True)
        expected_type = PieceSavedRefinedHandoff
    else:
        if (source_ref['emlis_observation_stage'] not in ('normal_observation', 'pre_question_observation')
                or source_ref.get('supplemental_answer_identity') is not None):
            raise _error('PIECE_SOURCE_NOT_ELIGIBLE')
        handoff = await adapter.resolve_original_handoff(authorization, source_ref['source_input_id'])
        expected_type = PieceSavedHandoff
    if type(handoff) is not expected_type:
        raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
    return handoff


async def _revalidate_handoff(adapter, authorization, handoff):
    if type(handoff) is PieceSavedSelectedHandoff:
        return await adapter.revalidate_selected_handoff(authorization, handoff)
    if type(handoff) is PieceSavedDeepInsightHandoff:
        return await adapter.revalidate_deep_insight_handoff(authorization, handoff)
    if type(handoff) is PieceSavedCorrectedHandoff:
        return await adapter.revalidate_corrected_handoff(authorization, handoff)
    if type(handoff) is PieceSavedRefinedHandoff:
        return await adapter.revalidate_refined_handoff(authorization, handoff, opted_in=True)
    if type(handoff) is PieceSavedHandoff:
        return await adapter.revalidate_original_handoff(authorization, handoff)
    raise _error('PIECE_REQUEST_INVALID')


def _expected_source_state(handoff, lineage: dict) -> dict:
    fence = {'original': handoff.original.original_payload(), 'lineage': lineage}
    if type(handoff) in (PieceSavedDeepInsightHandoff, PieceSavedSelectedHandoff):
        return fence
    return dict(fence, thread_id=handoff.thread_id, thread_revision=handoff.thread_revision,
        **project_saved_refined_fence(handoff))


def _validate_visual_selection(value: object) -> None:
    if (type(value) is not dict or not _VISUAL_FIELDS <= value.keys()
            or not value.keys() <= _VISUAL_FIELDS | _OPTIONAL_VISUAL_FIELDS):
        raise _error('PIECE_REQUEST_INVALID')
    if any(item is not None and (type(item) is not str or not item) for item in value.values()):
        raise _error('PIECE_VISUAL_SELECTION_NOT_ALLOWED')


def _request_snapshot(request: object) -> dict:
    """Copy once before the first await; do not retain caller-owned mappings."""
    from piece_v2_store import _hash, _positive, _uuid

    try:
        if type(request) is not dict or not _REQUEST_FIELDS <= request.keys() <= _REQUEST_FIELDS | {'fit', 'redaction'}:
            raise _error('PIECE_REQUEST_INVALID')
        value = json.loads(canonical_json_bytes(request))
        if 'redaction' in value:
            from piece_v2_redaction import validate_selection
            if 'fit' in value or value['requested_format'] is not None:
                raise _error('PIECE_REQUEST_INVALID')
            validate_selection(value['redaction'])
        if 'fit' in value:
            fit = value['fit']
            if (type(fit) is not dict or set(fit) != _LAYOUT_FIT_FIELDS
                    or _uuid(fit['preview_id']) != fit['preview_id'] or UUID(fit['preview_id']).int == 0
                    or type(fit['max_characters']) is not int or not 0 < fit['max_characters'] <= 1024):
                raise _error('PIECE_REQUEST_INVALID')
            _positive(fit['expected_preview_revision'])
            _hash(fit['expected_visual_recipe_hash'])
        source, visual = value['source_ref'], value['visual_selection']
        _validate_visual_selection(visual)
        if type(source) is not dict:
            raise _error('PIECE_REQUEST_INVALID')
        if source.get('source_kind') == SELECTED_TEXTS_PIECE_SOURCE_KIND:
            validate_selected_piece_ref(source)
        elif source.get('source_kind') == DEEP_INSIGHT_PIECE_SOURCE_KIND:
            validate_deep_insight_piece_ref(source)
        else:
            if set(source) != _SOURCE_FIELDS:
                raise _error('PIECE_REQUEST_INVALID')
            for key in ('source_input_id', 'source_input_version',
                        'source_input_bundle_commitment', 'emlis_observation_stage',
                        'emlis_observation_result_identity'):
                if type(source[key]) is not str or not source[key].strip():
                    raise _error('PIECE_REQUEST_INVALID')
            if not _COMMITMENT.fullmatch(source['source_input_bundle_commitment']):
                raise _error('PIECE_REQUEST_INVALID')
            for key in ('question_need_decision_identity', 'supplemental_answer_identity'):
                if source[key] is not None and (type(source[key]) is not str or not source[key].strip()):
                    raise _error('PIECE_REQUEST_INVALID')
            stage = source['emlis_observation_stage']
            if (source['source_input_version'] != EMLIS_CURRENT_INPUT_BUNDLE_SCHEMA_VERSION or not (
                    stage in ('normal_observation', 'pre_question_observation')
                    and source['supplemental_answer_identity'] is None
                    or stage == 'corrected_observation' and
                        (source['supplemental_answer_identity'] is None)==(source['question_need_decision_identity'] is None)
                    or stage == 'refined_observation' and source['supplemental_answer_identity'] is not None
                    and source['question_need_decision_identity'] is not None)):
                raise _error('PIECE_SOURCE_NOT_ELIGIBLE')
        chosen = value['requested_format']
        if chosen is not None and (type(chosen) is not str or chosen not in ('short_essay', 'quote', 'declaration')):
            raise _error('PIECE_FORMAT_NOT_ELIGIBLE')
        return value
    except PieceContractError as exc:
        raise _error(exc.code if exc.code in _SERVICE_ERRORS else 'PIECE_REQUEST_INVALID') from None
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise _error('PIECE_REQUEST_INVALID') from None


_REPLAY_COLUMNS = (
    'id', 'owner_user_id', 'piece_contract_version', 'lifecycle_status',
    'preview_request_hash', 'preview_revision', 'row_version', 'expires_at',
    'visibility_scope', 'source_lineage', 'format_type', 'preview_eligible_formats',
    'content_payload', 'content_payload_hash', 'piece_text', 'piece_text_hash',
    'safety_state', 'visual_recipe', 'visual_recipe_hash', 'renderer_version',
)


def _visual_mutation_snapshot(request: object) -> dict:
    """Closed visual-only PATCH; a format/body/recipe is never accepted."""
    from piece_v2_store import _positive
    try:
        if type(request) is not dict or set(request) != {'expected_preview_revision', 'visual_selection'}:
            raise _error('PIECE_REQUEST_INVALID')
        value = json.loads(canonical_json_bytes(request))
        _positive(value['expected_preview_revision'])
        _validate_visual_selection(value['visual_selection'])
        return value
    except PieceContractError:
        raise
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise _error('PIECE_REQUEST_INVALID') from None


def _current_stored_format(row: dict, tier: str) -> None:
    """Check current format entitlement without authoring a replacement."""
    from piece_v2_content_policy import choose_format
    formats = tuple(row['preview_eligible_formats'])
    recommended = next((f for f in ('declaration', 'quote', 'short_essay') if f in formats), None)
    try:
        chosen = choose_format(tier=tier,
            requested=row['format_type'] if tier == 'premium' else None,
            eligible=formats, recommended=recommended)
        if chosen != row['format_type']:
            raise _error('PIECE_FORMAT_NOT_ELIGIBLE')
    except PieceContractError:
        raise _error('PIECE_FORMAT_NOT_ELIGIBLE') from None


def _preview_id_for_owner_key(owner: str, key: str) -> str:
    return str(UUID(hashlib.sha256(
        f'piece.preview.v2:{owner}:{key}'.encode('utf-8')).hexdigest()[:32]))


async def _load_owned_preview_for_replay(owner: str, preview_id: str) -> dict | None:
    """Existing service-only table read; neither identity comes from a body."""
    from piece_v2_store import _uuid
    owner, preview_id = _uuid(owner, owner=True), _uuid(preview_id)
    from supabase_client import sb_get
    response = await sb_get('/rest/v1/piece_records', params={
        'select': ','.join(_REPLAY_COLUMNS), 'id': 'eq.' + preview_id,
        'owner_user_id': 'eq.' + owner, 'limit': '2'}, timeout=8.0)
    if response.status_code != 200:
        raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
    rows = response.json()
    if type(rows) is not list or len(rows) > 1:
        raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
    return rows[0] if rows else None


async def _load_layout_fit_base(owner, lineage, fit, allowed_renderers, load_record):
    """Bind a fresh attempt to the active owned preview the client measured."""
    from piece_v2_store import _preview_content, _request

    preview_id = fit['preview_id']
    raw = await load_record(owner, preview_id)
    if raw is None:
        raise _error('PIECE_CONFLICT')
    row = json.loads(canonical_json_bytes(_request(raw, set(_REPLAY_COLUMNS))))
    if (row['id'] != preview_id or row['owner_user_id'] != owner
            or row['piece_contract_version'] != PIECE_V2_CONTRACT_VERSIONS['piece_contract_version']
            or row['lifecycle_status'] != 'preview_draft' or row['visibility_scope'] != 'private'
            or row['preview_revision'] != fit['expected_preview_revision']
            or row['visual_recipe_hash'] != fit['expected_visual_recipe_hash']
            or row['source_lineage'] != lineage
            or allowed_renderers is not None and row['renderer_version'] not in allowed_renderers):
        raise _error('PIECE_CONFLICT')
    expiry = datetime.fromisoformat(row['expires_at'].replace('Z', '+00:00'))
    if expiry.utcoffset() is None:
        raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
    if expiry <= datetime.now(timezone.utc):
        raise _error('PIECE_PREVIEW_EXPIRED')
    if row['safety_state'] not in ('ready', 'adjusted'):
        raise _error('PIECE_SAFETY_UNAVAILABLE')
    try:
        _preview_content(dict(row, eligible_formats=row['preview_eligible_formats']))
    except PieceContractError:
        raise _error('PIECE_HASH_MISMATCH') from None
    # A new model generation can restore text that the owner hid.
    if row['safety_state'] == 'adjusted':
        raise _error('PIECE_FORMAT_NOT_ELIGIBLE')
    if (row['visual_recipe']['aspect_ratio'] != '9:16'
            or fit['max_characters'] >= len(row['piece_text'])):
        raise _error('PIECE_REQUEST_INVALID')
    return row


@dataclass(frozen=True, slots=True, repr=False)
class PreparedPiecePreview:
    """Request-private assembly only; never authority to save or display publicly.

    The handoff retains original/state identity for the future persistence
    owner. artifact_payload returns a copy containing neither source identity
    nor raw source fields. This object asserts no native layout or safety PASS.
    """
    handoff: PieceSavedHandoff | PieceSavedRefinedHandoff | PieceSavedCorrectedHandoff | PieceSavedDeepInsightHandoff | PieceSavedSelectedHandoff = field(repr=False)
    _artifact_json: bytes = field(repr=False)

    def artifact_payload(self) -> dict:
        return json.loads(self._artifact_json)


class PiecePreviewService:
    def __init__(self, *, source_adapter: PieceSavedSourceAdapter | None = None,
                 model_source=_APPLICATION_MODEL) -> None:
        self._source_adapter = source_adapter if source_adapter is not None else PieceSavedSourceAdapter()
        self._model_source = model_source

    def _selected_model(self):
        if self._model_source is _APPLICATION_MODEL:
            from piece_model_source import application_piece_model_source
            return application_piece_model_source()
        if self._model_source is not None and not callable(self._model_source):
            raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
        return self._model_source

    async def prepare_original(self, authorization: str | None, request: dict, *,
                               _model_input=_APPLICATION_MODEL) -> PreparedPiecePreview:
        """Assemble one source-bound artifact without issuing a stored preview.

        No caller tier, body, owner or recipe is admitted. B5-A establishes the
        owner and current saved state; request references are comparisons only.
        Revalidation happens after both text and visual assembly. A subsequent
        save/preview issuance still needs its own current transactional checks.
        """
        value = _request_snapshot(request)
        if 'fit' in value:
            raise _error('PIECE_REQUEST_INVALID')
        source_ref = value['source_ref']
        try:
            handoff = await _resolve_handoff(self._source_adapter, authorization, source_ref)
            lineage = _canonical_handoff_lineage(handoff)
            expected = _source_ref_from_lineage(lineage)
            if source_ref != expected:
                raise _error('PIECE_CONFLICT')
            # Offline candidate evaluation includes legacy author/reviewer
            # comparisons. Public issuance goes through issue_original below.
            source_artifact = _adjusted_original(handoff, value)
            if _model_input is _APPLICATION_MODEL:
                source_artifact = source_artifact or _literal_original(handoff, value)
                selected = None if source_artifact is not None else self._selected_model()
                _model_input = None
                if selected is not None:
                    from cocolon_meaning_experience_engine.piece_semantic_admission import PieceModelInputV1
                    from piece_model_source import (
                        require_current_piece_model_source, call_piece_model_source)
                    source_request, model_request = _prepare_model_inputs(handoff, value)
                    receipt = await call_piece_model_source(selected, model_request,
                        source_request=source_request)
                    require_current_piece_model_source(selected)
                    if getattr(receipt, 'status', None) in _MODEL_UNAVAILABLE:
                        raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
                    _model_input = PieceModelInputV1(model_request, receipt)
            prepared = self._assemble_original(handoff, value, _model_input, source_artifact=source_artifact)
            current = await _revalidate_handoff(self._source_adapter, authorization, handoff)
            if current != handoff:
                raise _error('PIECE_CONFLICT')
            return prepared
        except PieceContractError as exc:
            raise _error(exc.code if exc.code in _SERVICE_ERRORS else 'PIECE_TEMPORARILY_UNAVAILABLE') from None
        except Exception:
            # No internal detector code, input, token or RPC body crosses this
            # service boundary. Cancellation (BaseException) still propagates.
            raise _error('PIECE_TEMPORARILY_UNAVAILABLE') from None


    @staticmethod
    def _assemble_original(handoff, value, model_input, *, visual_plus_editor: bool = False,
                           fixed_image_format: bool = False, source_artifact=None) -> PreparedPiecePreview:
        original = handoff.original
        fit = value.get('fit')
        try:
            candidate = source_artifact.as_candidate() if source_artifact is not None else generate_piece_candidate(
                _project_handoff_source(handoff),
                authenticated_owner_id=original.authenticated_owner_id,
                tier=original.subscription_tier, requested_format=value['requested_format'],
                **({'layout_fit_max_characters': fit['max_characters']} if fit is not None else {}),
                **({'model_candidate': model_input} if model_input is not None else {}))
        except PieceContractError as exc:
            code = ('PIECE_FORMAT_NOT_ELIGIBLE' if exc.detail in _FORMAT_FAILURES else
                    'PIECE_SAFETY_UNAVAILABLE' if exc.detail in _SAFETY_FAILURES else
                    'PIECE_SOURCE_NOT_ELIGIBLE')
            detail = exc.detail if fit is not None and exc.detail in _FIT_OUTPUT_REJECTIONS else None
            raise PieceContractError(code, detail) from None
        payload = candidate['content_payload']
        try:
            validate_piece_text_binding(payload, candidate['piece_text'], candidate['piece_text_hash'])
        except PieceContractError:
            raise _error('PIECE_HASH_MISMATCH') from None
        selection = value['visual_selection']
        try:
            recipe = build_selected_visual_recipe(candidate['format_type'],
                tier=original.subscription_tier, language=payload['language'],
                selection=selection, visual_plus_editor=visual_plus_editor and original.subscription_tier == 'plus',
                fixed_image_format=fixed_image_format)
        except PieceContractError:
            raise _error('PIECE_VISUAL_SELECTION_NOT_ALLOWED') from None
        artifact = {
            'api_contract_version': PIECE_V2_CONTRACT_VERSIONS['api_contract_version'],
            'piece_contract_version': PIECE_V2_CONTRACT_VERSIONS['piece_contract_version'],
            'format_type': candidate['format_type'], 'eligible_formats': candidate['eligible_formats'],
            'piece_text': candidate['piece_text'], 'piece_text_hash': candidate['piece_text_hash'],
            'content_payload': payload, 'content_payload_hash': canonical_sha256_hex(payload),
            'visual_recipe': recipe, 'visual_recipe_hash': canonical_sha256_hex(recipe),
            'visibility_scope': 'private',
        }
        artifact_bytes = canonical_json_bytes(artifact)
        return PreparedPiecePreview(handoff, artifact_bytes)

    async def prepare_visual_change(
        self, authorization: str | None, previous: PreparedPiecePreview,
        visual_selection: dict,
    ) -> PreparedPiecePreview:
        """Replace only B9 settings on an immutable server-held assembly.

        This is not PATCH or persistence: the caller must hold the immutable
        result of prepare_original or a validated owned preview snapshot,
        never deserialize a client-supplied body.
        All three base selectors are required. An omitted optional selector
        keeps the current choice; an explicit None restores the default.
        No author, format change, preview ID, expiry or save effect is involved.
        """
        if type(previous) is not PreparedPiecePreview or type(previous.handoff) not in _HANDOFF_TYPES:
            raise _error('PIECE_REQUEST_INVALID')
        try:
            # Own the choice before either authenticated read can yield.
            _validate_visual_selection(visual_selection)
            selection = json.loads(canonical_json_bytes(visual_selection))
        except PieceContractError as exc:
            raise _error(exc.code if exc.code in _SERVICE_ERRORS else 'PIECE_REQUEST_INVALID') from None
        except (ValueError, TypeError, UnicodeError, RecursionError):
            raise _error('PIECE_REQUEST_INVALID') from None
        try:
            handoff = previous.handoff
            current = await _revalidate_handoff(self._source_adapter, authorization, handoff)
            if current != handoff:
                raise _error('PIECE_CONFLICT')
            prepared = self._assemble_visual_change(previous, selection)
            current = await _revalidate_handoff(self._source_adapter, authorization, handoff)
            if current != handoff:
                raise _error('PIECE_CONFLICT')
            return prepared
        except PieceContractError as exc:
            raise _error(exc.code if exc.code in _SERVICE_ERRORS else 'PIECE_TEMPORARILY_UNAVAILABLE') from None
        except Exception:
            raise _error('PIECE_TEMPORARILY_UNAVAILABLE') from None


    @staticmethod
    def _assemble_visual_change(previous: PreparedPiecePreview, selection: dict, *,
                                visual_plus_editor: bool = False,
                                fixed_image_format: bool = False) -> PreparedPiecePreview:
        handoff = previous.handoff
        # Reuse the established text/recipe contracts. This checks internal
        # corruption, not authorship of arbitrary client replacement prose.
        artifact = previous.artifact_payload()
        try:
            payload = artifact['content_payload']
            validate_piece_text_binding(payload, artifact['piece_text'], artifact['piece_text_hash'])
            if (artifact['content_payload_hash'] != canonical_sha256_hex(payload)
                    or artifact['format_type'] != payload['format_type']
                    or artifact['api_contract_version'] != PIECE_V2_CONTRACT_VERSIONS['api_contract_version']
                    or artifact['piece_contract_version'] != PIECE_V2_CONTRACT_VERSIONS['piece_contract_version']
                    or artifact['visibility_scope'] != 'private'):
                raise _error('PIECE_HASH_MISMATCH')
            validate_visual_recipe(artifact['visual_recipe'],
                format_type=artifact['format_type'], language=payload['language'],
                expected_hash=artifact['visual_recipe_hash'])
        except (PieceContractError, KeyError, TypeError):
            raise _error('PIECE_HASH_MISMATCH') from None
        try:
            selected = visual_selection_from_recipe(artifact['visual_recipe']) | selection
            recipe = build_selected_visual_recipe(artifact['format_type'],
                tier=handoff.original.subscription_tier, language=payload['language'],
                selection=selected,
                visual_plus_editor=visual_plus_editor and handoff.original.subscription_tier == 'plus',
                fixed_image_format=fixed_image_format)
        except PieceContractError:
            raise _error('PIECE_VISUAL_SELECTION_NOT_ALLOWED') from None
        artifact['visual_recipe'] = recipe
        artifact['visual_recipe_hash'] = canonical_sha256_hex(recipe)
        artifact_bytes = canonical_json_bytes(artifact)
        return PreparedPiecePreview(handoff, artifact_bytes)

    async def mutate_original_visual(
        self, authorization: str | None, *, authenticated_user_id: str,
        preview_id: str, request: dict, expected_subscription_tier: str,
        rpc: Callable[[str, dict], Awaitable[dict]],
        load_record: Callable[[str, str], Awaitable[dict | None]] = _load_owned_preview_for_replay,
        allowed_renderers: tuple[str, ...] | None = None,
        expanded_palette: bool = False,
        visual_editor: bool = False,
        visual_alignment: bool = False,
        visual_text_size: bool = False,
        visual_background_style: bool = False,
        visual_decorations: bool = False,
        visual_custom_colors: bool = False,
        visual_body_layout: bool = False,
        visual_plus_editor: bool = False,
        fixed_image_format: bool = False,
    ) -> dict:
        """Revise only the visual recipe of an owned, persisted draft.

        The DB row, not the client, supplies the complete source/artifact. The
        existing author-free reviewer checks the same body; a verdict change
        fails closed instead of replacing text or its stored safety state.
        SQL owns the revision CAS, post-wait lifetime and current-source fence.
        A lost ACK is recovered by explicit original POST replay, never by an
        automatic PATCH retry or a second author call.
        """
        from datetime import datetime, timezone
        from uuid import UUID
        from piece_v2_store import _uuid, _positive, _preview_content, _request, mutate_piece_preview_visual
        from piece_v2_safety_review import review_prepared_original
        errors = _SERVICE_ERRORS | {'PIECE_NOT_FOUND', 'PIECE_PREVIEW_STALE', 'PIECE_PREVIEW_EXPIRED'}
        try:
            value = _visual_mutation_snapshot(request)
            owner, pid = _uuid(authenticated_user_id, owner=True), _uuid(preview_id)
            if UUID(owner).int == 0:
                raise _error('PIECE_AUTH_REQUIRED')
            if UUID(pid).int == 0:
                raise _error('PIECE_REQUEST_INVALID')
            if (type(expected_subscription_tier) is not str
                    or expected_subscription_tier not in ('free', 'plus', 'premium')
                    or not callable(rpc) or not callable(load_record)):
                raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
            raw = await load_record(owner, pid)
            if raw is None:
                raise _error('PIECE_NOT_FOUND')
            row = json.loads(canonical_json_bytes(_request(raw, set(_REPLAY_COLUMNS))))
            if (row['id'] != pid or row['owner_user_id'] != owner
                    or row['piece_contract_version'] != 'piece.record.v2'):
                raise _error('PIECE_NOT_FOUND')
            if allowed_renderers is not None and row['renderer_version'] not in allowed_renderers:
                raise _error('PIECE_REQUEST_INVALID')
            _positive(row['preview_revision']); _positive(row['row_version'])
            if row['preview_revision'] != value['expected_preview_revision']:
                raise _error('PIECE_PREVIEW_STALE')
            if row['lifecycle_status'] != 'preview_draft' or row['visibility_scope'] != 'private':
                raise _error('PIECE_CONFLICT')
            expiry = datetime.fromisoformat(row['expires_at'].replace('Z', '+00:00'))
            if expiry.utcoffset() is None:
                raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
            if expiry <= datetime.now(timezone.utc):
                raise _error('PIECE_PREVIEW_EXPIRED')
            if row['safety_state'] not in ('ready', 'adjusted'):
                raise _error('PIECE_SAFETY_UNAVAILABLE')
            try:
                _preview_content(dict(row, eligible_formats=row['preview_eligible_formats']))
            except PieceContractError:
                raise _error('PIECE_HASH_MISMATCH') from None
            capable_renderer = row['renderer_version'] in EXPANDED_PALETTE_RENDERERS
            for selection in (visual_selection_from_recipe(row['visual_recipe']), value['visual_selection']):
                require_piece_visual_selection(selection, expanded_palette=expanded_palette and capable_renderer,
                                               visual_editor=visual_editor and capable_renderer,
                                               visual_alignment=visual_alignment and capable_renderer,
                                               visual_text_size=visual_text_size and capable_renderer,
                                               visual_background_style=visual_background_style and capable_renderer,
                                               visual_decorations=visual_decorations and capable_renderer,
                                               visual_custom_colors=visual_custom_colors and capable_renderer,
                                               visual_body_layout=visual_body_layout and capable_renderer,
                                               visual_plus_editor=visual_plus_editor and capable_renderer)
            handoff = await _resolve_handoff(self._source_adapter, authorization,
                _source_ref_from_lineage(row['source_lineage']))
            if (type(handoff) not in _HANDOFF_TYPES
                    or handoff.original.authenticated_owner_id != owner):
                raise _error('PIECE_SOURCE_NOT_FOUND')
            if (canonical_json_bytes(_canonical_handoff_lineage(handoff)) != canonical_json_bytes(row['source_lineage'])
                    or handoff.original.subscription_tier != expected_subscription_tier):
                raise _error('PIECE_CONFLICT')
            _current_stored_format(row, expected_subscription_tier)
            artifact = {k: row[k] for k in (
                'format_type', 'content_payload', 'content_payload_hash', 'piece_text',
                'piece_text_hash', 'visual_recipe', 'visual_recipe_hash', 'visibility_scope')}
            artifact.update(api_contract_version=PIECE_V2_CONTRACT_VERSIONS['api_contract_version'],
                piece_contract_version=PIECE_V2_CONTRACT_VERSIONS['piece_contract_version'],
                eligible_formats=row['preview_eligible_formats'])
            prepared = PreparedPiecePreview(handoff, canonical_json_bytes(artifact))
            # Synchronous assembly uses the owned handoff checked above.
            # The fresh source check follows the independent review.
            changed = self._assemble_visual_change(prepared, value['visual_selection'],
                visual_plus_editor=visual_plus_editor and capable_renderer,
                fixed_image_format=fixed_image_format)
            expected_decision = 'transformed' if row['safety_state'] == 'adjusted' else 'ready'
            if type(handoff) in _ORIGINAL_HANDOFF_TYPES and row['format_type'] == 'short_essay':
                # Only the appearance of this exact, previously inspected
                # private draft can change. A body edit must be reissued.
                from piece_v2_inspection import inspect_text
                from piece_v2_safety_review import _artifact
                if (_artifact(prepared) != _artifact(changed)
                        or inspect_text(row['piece_text']) == 'protect'):
                    raise _error('PIECE_SAFETY_UNAVAILABLE')
                decision = expected_decision
            else:
                decision = await review_prepared_original(changed)
            if decision != expected_decision:
                raise _error('PIECE_SAFETY_UNAVAILABLE')
            current = await _revalidate_handoff(self._source_adapter, authorization, handoff)
            if current != handoff:
                raise _error('PIECE_CONFLICT')
            if expiry <= datetime.now(timezone.utc):
                raise _error('PIECE_PREVIEW_EXPIRED')
            new_artifact = changed.artifact_payload()
            return await mutate_piece_preview_visual(authenticated_user_id=owner,
                preview_id=pid, expected_preview_revision=value['expected_preview_revision'],
                expected_record=row, visual_recipe=new_artifact['visual_recipe'],
                visual_recipe_hash=new_artifact['visual_recipe_hash'],
                expected_subscription_tier=expected_subscription_tier,
                expected_source_state=_expected_source_state(handoff, row['source_lineage']), rpc=rpc)
        except PieceContractError as exc:
            raise _error(exc.code if exc.code in errors else 'PIECE_TEMPORARILY_UNAVAILABLE') from None
        except Exception:
            raise _error('PIECE_TEMPORARILY_UNAVAILABLE') from None


    async def issue_prepared_original(
        self, authorization: str | None, request: dict, previous: PreparedPiecePreview,
        *, idempotency_key: str, ttl_seconds: int, renderer_version: str,
        rpc: Callable[[str, dict], Awaitable[dict]],
        safety_review: Callable[[PreparedPiecePreview], Awaitable[str]] | None = None,
        allowed_renderers: tuple[str, ...] | None = None,
        visual_plus_editor: bool = False,
        fixed_image_format: bool = False,
    ) -> dict:
        """Connect a server-held CMEE/B9 assembly to the existing B5 store.

        This is an INTERNAL orchestration seam, not a mounted HTTP issuer.
        A supplied server reviewer must inspect this exact source AND artifact
        under all applicable PCE-4 stages. Only its ready/transformed decision
        can proceed; the default is unavailable. Detector non-match, a frozen
        dataclass and these transport tests do not supply that decision.

        The reviewer cannot return replacement text. The original request is
        copied before any await and rebound to the prepared source/selection.
        Repeats with the same server-held assembly never call a text author;
        SQL alone owns replay, expiry, revision and atomic insertion. A lost
        reply is not retried automatically. TTL and renderer identity have no
        invented defaults and must come from the server's admitted runtime.

        Source/tier are checked before review and passed as server-only
        expectations to the SQL overload, which holds the original/profile/
        thread and consumed Q3 context through issuance, including replay.
        A reviewer that can suspend also requires a fresh read after review.
        A concrete PCE-4 reviewer, restart-time replay retrieval and HTTP/UI
        activation remain unfinished. No live route is changed.
        """
        from piece_v2_content_policy import choose_format
        from piece_v2_store import issue_piece_preview, _key_hash
        errors = _SERVICE_ERRORS | {
            'PIECE_NOT_FOUND', 'PIECE_PREVIEW_STALE', 'PIECE_PREVIEW_EXPIRED',
        }
        try:
            value = _request_snapshot(request)
            if (type(previous) is not PreparedPiecePreview
                    or type(previous.handoff) not in _HANDOFF_TYPES):
                raise _error('PIECE_REQUEST_INVALID')
            _key_hash(idempotency_key)
            if (type(ttl_seconds) is not int or not 0 < ttl_seconds <= 2147483647
                    or type(renderer_version) is not str
                    or re.fullmatch(r'[A-Za-z0-9_.:\-]{1,128}', renderer_version) is None):
                raise _error('PIECE_REQUEST_INVALID')
            if allowed_renderers is not None and renderer_version not in allowed_renderers:
                raise _error('PIECE_REQUEST_INVALID')
            if not callable(safety_review):
                raise _error('PIECE_SAFETY_UNAVAILABLE')
            if not callable(rpc):
                raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
            handoff = previous.handoff
            lineage = _canonical_handoff_lineage(handoff)
            expected = _source_ref_from_lineage(lineage)
            if value['source_ref'] != expected:
                raise _error('PIECE_CONFLICT')
            # Hold a detached copy; neither the request nor a reviewer's copy
            # of artifact_payload can alter the actual bytes submitted below.
            artifact = previous.artifact_payload()
            content_fields = {
                'format_type', 'eligible_formats', 'content_payload', 'content_payload_hash',
                'piece_text', 'piece_text_hash', 'visual_recipe', 'visual_recipe_hash',
            }
            if (type(artifact) is not dict or set(artifact) != content_fields | {
                    'api_contract_version', 'piece_contract_version', 'visibility_scope'}
                    or artifact['api_contract_version'] != PIECE_V2_CONTRACT_VERSIONS['api_contract_version']
                    or artifact['piece_contract_version'] != PIECE_V2_CONTRACT_VERSIONS['piece_contract_version']
                    or artifact['visibility_scope'] != 'private'):
                raise _error('PIECE_HASH_MISMATCH')
            payload = artifact['content_payload']
            validate_piece_text_binding(payload, artifact['piece_text'], artifact['piece_text_hash'])
            if (canonical_sha256_hex(payload) != artifact['content_payload_hash']
                    or payload['format_type'] != artifact['format_type']):
                raise _error('PIECE_HASH_MISMATCH')
            try:
                selected = choose_format(tier=handoff.original.subscription_tier,
                    requested=value['requested_format'], eligible=tuple(artifact['eligible_formats']),
                    recommended=artifact['format_type'])
                if selected != artifact['format_type']:
                    raise _error('PIECE_FORMAT_NOT_ELIGIBLE')
            except PieceContractError:
                raise _error('PIECE_FORMAT_NOT_ELIGIBLE') from None
            selection = value['visual_selection']
            try:
                validate_visual_recipe(artifact['visual_recipe'], format_type=selected,
                    language=payload['language'], expected_hash=artifact['visual_recipe_hash'])
                expected_recipe = build_selected_visual_recipe(selected, tier=handoff.original.subscription_tier,
                    language=payload['language'], selection=selection,
                    visual_plus_editor=visual_plus_editor and handoff.original.subscription_tier == 'plus',
                    fixed_image_format=fixed_image_format)
                if expected_recipe != artifact['visual_recipe']:
                    raise _error('PIECE_VISUAL_SELECTION_NOT_ALLOWED')
            except PieceContractError:
                raise _error('PIECE_VISUAL_SELECTION_NOT_ALLOWED') from None
            current = await _revalidate_handoff(self._source_adapter, authorization, handoff)
            if current != handoff:
                raise _error('PIECE_CONFLICT')
            started = perf_counter()
            try:
                decision = await safety_review(previous)
            finally:
                set_metric('piece_preview_review_ms', round((perf_counter() - started) * 1000, 2))
            if type(decision) is not str or decision not in ('ready', 'transformed'):
                raise _error('PIECE_SAFETY_UNAVAILABLE')
            from piece_v2_safety_review import review_prepared_original
            if safety_review is not review_prepared_original:
                current = await _revalidate_handoff(self._source_adapter, authorization, handoff)
                if current != handoff:
                    raise _error('PIECE_CONFLICT')
            # The built-in reviewer only reads the frozen artifact and cannot
            # suspend. The atomic issuer rechecks the source under its locks.
            record = {key: artifact[key] for key in content_fields}
            record.update(source_lineage=lineage, renderer_version=renderer_version,
                          safety_state='adjusted' if decision == 'transformed' else 'ready')
            result = await issue_piece_preview(
                authenticated_user_id=handoff.original.authenticated_owner_id,
                record=record, request_fingerprint=canonical_sha256_hex(value),
                idempotency_key=idempotency_key, ttl_seconds=ttl_seconds, rpc=rpc,
                expected_subscription_tier=handoff.original.subscription_tier,
                expected_source_state=_expected_source_state(handoff, lineage))
            if allowed_renderers is not None and result['renderer_version'] not in allowed_renderers:
                raise _error('PIECE_REQUEST_INVALID')
            return result
        except PieceContractError as exc:
            raise _error(exc.code if exc.code in errors else 'PIECE_TEMPORARILY_UNAVAILABLE') from None
        except Exception:
            # Cancellation still propagates; no arbitrary reviewer/DB body or
            # diagnostic is surfaced and no recovery write is attempted here.
            raise _error('PIECE_TEMPORARILY_UNAVAILABLE') from None


    async def read_original_preview(
        self, authorization: str | None, request: dict, *, idempotency_key: str,
        expected_subscription_tier: str | None = None,
        load_record: Callable[[str, str], Awaitable[dict | None]] = _load_owned_preview_for_replay,
        allowed_renderers: tuple[str, ...] | None = None,
        visual_plus_editor: bool = False,
    ) -> dict:
        """Read an issued preview after losing the in-memory prepared object.

        This is a READ-ONLY internal path, not first issuance or an HTTP route.
        The same authenticated owner, request and key locate the existing row.
        Missing, expired, cancelled, saved or changed rows never cause a new
        author call, safety verdict, RPC write, quota charge or renewed expiry.
        Only the persisted safety state is read; no safety PASS is invented.

        Source/tier revalidation is bracketed by equal record reads. This is
        optimistic read validation, NOT a transactionally locked snapshot or
        a replacement for the existing SQL fence at issuance/save. Concrete
        PCE-4 review, orchestration and HTTP/UI acceptance remain unfinished.
        """
        from piece_v2_content_policy import choose_format
        from piece_v2_store import (
            _key_hash, _positive, _preview_content, _request, _uuid,
            _PREVIEW_RESPONSE_FIELDS,
        )
        errors = _SERVICE_ERRORS | {'PIECE_NOT_FOUND', 'PIECE_PREVIEW_EXPIRED'}
        try:
            value = _request_snapshot(request)
            key = _key_hash(idempotency_key)
            if not callable(load_record):
                raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
            handoff = await _resolve_handoff(self._source_adapter, authorization, value['source_ref'])
            if type(handoff) not in _HANDOFF_TYPES:
                raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
            # HTTP supplies its current quota tier; internal callers may omit
            # it. Never infer current plan from the stored recipe or body.
            if expected_subscription_tier is not None:
                if (type(expected_subscription_tier) is not str
                        or expected_subscription_tier not in ('free', 'plus', 'premium')):
                    raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
                if handoff.original.subscription_tier != expected_subscription_tier:
                    raise _error('PIECE_CONFLICT')
            owner = _uuid(handoff.original.authenticated_owner_id, owner=True)
            if UUID(owner).int == 0:
                raise _error('PIECE_AUTH_REQUIRED')
            lineage = _canonical_handoff_lineage(handoff)
            expected = _source_ref_from_lineage(lineage)
            if value['source_ref'] != expected:
                raise _error('PIECE_CONFLICT')
            preview_id = _preview_id_for_owner_key(owner, key)
            raw = await load_record(owner, preview_id)
            if raw is None:
                raise _error('PIECE_NOT_FOUND')
            row = json.loads(canonical_json_bytes(_request(raw, set(_REPLAY_COLUMNS))))
            if (row['id'] != preview_id or row['owner_user_id'] != owner
                    or row['piece_contract_version'] != PIECE_V2_CONTRACT_VERSIONS['piece_contract_version']):
                raise _error('PIECE_NOT_FOUND')
            if allowed_renderers is not None and row['renderer_version'] not in allowed_renderers:
                raise _error('PIECE_REQUEST_INVALID')
            if (row['preview_request_hash'] != canonical_sha256_hex(value)
                    or row['lifecycle_status'] != 'preview_draft'
                    or row['visibility_scope'] != 'private'
                    or canonical_json_bytes(row['source_lineage']) != canonical_json_bytes(lineage)):
                raise _error('PIECE_CONFLICT')
            _positive(row['preview_revision']); _positive(row['row_version'])
            if type(row['expires_at']) is not str:
                raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
            expiry = datetime.fromisoformat(row['expires_at'].replace('Z', '+00:00'))
            if expiry.utcoffset() is None:
                raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
            if expiry <= datetime.now(timezone.utc):
                raise _error('PIECE_PREVIEW_EXPIRED')
            if row['safety_state'] not in ('ready', 'adjusted'):
                raise _error('PIECE_SAFETY_UNAVAILABLE')
            content = dict(row, eligible_formats=row['preview_eligible_formats'])
            try:
                _preview_content(content)
            except PieceContractError:
                raise _error('PIECE_HASH_MISMATCH') from None
            tier, fmt = handoff.original.subscription_tier, row['format_type']
            try:
                if row['preview_revision'] == 1:
                    chosen = choose_format(tier=tier, requested=value['requested_format'],
                        eligible=tuple(content['eligible_formats']), recommended=fmt)
                    if chosen != fmt:
                        raise _error('PIECE_FORMAT_NOT_ELIGIBLE')
                else:
                    _current_stored_format(row, tier)
            except PieceContractError:
                raise _error('PIECE_FORMAT_NOT_ELIGIBLE') from None
            # The original POST fingerprint still binds this key. After a
            # revision-bound PATCH it retrieves the CURRENT stored candidate,
            # not the original image settings, and never undoes the mutation.
            selection = (value['visual_selection'] if row['preview_revision'] == 1
                         else visual_selection_from_recipe(row['visual_recipe']))
            try:
                recipe = build_selected_visual_recipe(fmt, tier=tier,
                    language=row['content_payload']['language'], selection=selection,
                    visual_plus_editor=visual_plus_editor and tier == 'plus',
                    stored_aspect_ratio=row['visual_recipe']['aspect_ratio'])
                if recipe != row['visual_recipe']:
                    raise _error('PIECE_VISUAL_SELECTION_NOT_ALLOWED')
            except PieceContractError:
                raise _error('PIECE_VISUAL_SELECTION_NOT_ALLOWED') from None
            current = await _revalidate_handoff(self._source_adapter, authorization, handoff)
            if current != handoff:
                raise _error('PIECE_CONFLICT')
            # The second read catches cancellation/deletion or revision changes
            # while current source/plan were being checked. It never repairs a row.
            latest = await load_record(owner, preview_id)
            if latest is None:
                raise _error('PIECE_NOT_FOUND')
            if canonical_json_bytes(_request(latest, set(_REPLAY_COLUMNS))) != canonical_json_bytes(row):
                raise _error('PIECE_CONFLICT')
            current = await _revalidate_handoff(self._source_adapter, authorization, handoff)
            if current != handoff:
                raise _error('PIECE_CONFLICT')
            if expiry <= datetime.now(timezone.utc):
                raise _error('PIECE_PREVIEW_EXPIRED')
            content.update(preview_id=preview_id, idempotency_replayed=True)
            return {k: content[k] for k in _PREVIEW_RESPONSE_FIELDS}
        except PieceContractError as exc:
            raise _error(exc.code if exc.code in errors else 'PIECE_TEMPORARILY_UNAVAILABLE') from None
        except Exception:
            # No provider body or private diagnostic is returned. Cancellation
            # remains a BaseException and propagates without another read/write.
            raise _error('PIECE_TEMPORARILY_UNAVAILABLE') from None


    async def issue_original(
        self, authorization: str | None, request: dict, *, idempotency_key: str,
        ttl_seconds: int, renderer_version: str,
        rpc: Callable[[str, dict], Awaitable[dict]],
        expected_subscription_tier: str | None = None,
        authenticated_owner_id: str | None = None,
        read_subscription_tier: Callable[[], Awaitable[str]] | None = None,
        load_record: Callable[[str, str], Awaitable[dict | None]] = _load_owned_preview_for_replay,
        allowed_renderers: tuple[str, ...] | None = None,
        require_current: Callable[[], None] | None = None,
        visual_plus_editor: bool = False,
        fixed_image_format: bool = False,
        replay_only: bool = False,
    ) -> dict:
        """Creation/replay for the explicitly requested saved-source stage.

        A successful initial lookup returning None can create only on an
        ordinary request. Replay-only requests must already have a draft.
        Once a row has been seen, every replay error is terminal: a later 404,
        cancellation, expiry or conflict must never fall back to generation.
        A repeat returns the persisted body/recipe without authoring or review.
        Concurrent identical first requests share only an in-flight model
        acquisition. Each caller still revalidates and uses SQL identity/locks;
        this read probe is not a persisted reservation or exactly-once claim.
        A layout fit request creates a separate draft from the same source,
        with the measured draft's format and recipe held constant.

        TTL, renderer and RPC remain mandatory server inputs, not client fields
        or production defaults. The concrete reviewer is not caller-selectable.
        No HTTP route, public safety acceptance, renderer or live activation is
        supplied here; the existing methods and their contracts remain intact.
        """
        from piece_v2_store import _key_hash, _uuid
        model_releases = []
        pending_replay = None
        errors = _SERVICE_ERRORS | {
            'PIECE_NOT_FOUND', 'PIECE_PREVIEW_STALE', 'PIECE_PREVIEW_EXPIRED',
        }
        try:
            value = _request_snapshot(request)
            key = _key_hash(idempotency_key)
            if (type(ttl_seconds) is not int or not 0 < ttl_seconds <= 2147483647
                    or type(renderer_version) is not str
                    or re.fullmatch(r'[A-Za-z0-9_.:\-]{1,128}', renderer_version) is None):
                raise _error('PIECE_REQUEST_INVALID')
            if allowed_renderers is not None and renderer_version not in allowed_renderers:
                raise _error('PIECE_REQUEST_INVALID')
            if not callable(rpc) or not callable(load_record):
                raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
            owner_from_route = None
            if authenticated_owner_id is not None:
                owner_from_route = _uuid(authenticated_owner_id, owner=True)
                if UUID(owner_from_route).int == 0:
                    raise _error('PIECE_AUTH_REQUIRED')
            if read_subscription_tier is None:
                handoff = await _resolve_handoff(self._source_adapter, authorization, value['source_ref'])
            else:
                # The route already authenticated this owner. This read
                # creates no reservation; use it only after the source gates.
                # Give a same-key model call already in flight its original
                # later lookup, so it can finish without a second acquisition.
                slot = (asyncio.get_running_loop(), owner_from_route, key)
                if owner_from_route is not None and slot not in _MODEL_INFLIGHT:
                    pending_replay = asyncio.create_task(
                        load_record(owner_from_route, _preview_id_for_owner_key(owner_from_route, key)))
                tier, handoff = await asyncio.gather(
                    read_subscription_tier(), _resolve_handoff(self._source_adapter, authorization, value['source_ref']),
                    return_exceptions=True,
                )
                if isinstance(tier, BaseException):
                    raise tier
                if isinstance(handoff, BaseException):
                    raise handoff
                expected_subscription_tier = tier
            if type(handoff) not in _HANDOFF_TYPES:
                raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
            # HTTP supplies its current quota tier; internal callers may omit
            # it. Never infer current plan from the stored recipe or body.
            if expected_subscription_tier is not None or read_subscription_tier is not None:
                if (type(expected_subscription_tier) is not str
                        or expected_subscription_tier not in ('free', 'plus', 'premium')):
                    raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
                if handoff.original.subscription_tier != expected_subscription_tier:
                    raise _error('PIECE_CONFLICT')
            owner = _uuid(handoff.original.authenticated_owner_id, owner=True)
            if UUID(owner).int == 0:
                raise _error('PIECE_AUTH_REQUIRED')
            if owner_from_route is not None and owner_from_route != owner:
                raise _error('PIECE_AUTH_REQUIRED')
            lineage = _canonical_handoff_lineage(handoff)
            expected = _source_ref_from_lineage(lineage)
            if value['source_ref'] != expected:
                raise _error('PIECE_CONFLICT')
            fit = value.get('fit')
            preview_id = _preview_id_for_owner_key(owner, key)
            if fit is not None and fit['preview_id'] == preview_id:
                raise _error('PIECE_CONFLICT')
            first_replay_read = (await pending_replay if pending_replay is not None else
                                 await load_record(owner, preview_id))
            if first_replay_read is not None:
                return await self.read_original_preview(authorization, value,
                    idempotency_key=idempotency_key, load_record=load_record,
                    expected_subscription_tier=expected_subscription_tier, allowed_renderers=allowed_renderers,
                    visual_plus_editor=visual_plus_editor)
            if replay_only:
                raise _error('PIECE_NOT_FOUND')
            # A new EIUS selection supersedes a cached legacy reference for
            # fresh issuance. Existing drafts retain their own saved choices.
            if handoff.original.selected_texts_required:
                raise _error('PIECE_SOURCE_NOT_ELIGIBLE')
            if require_current is not None:
                require_current()
            if fixed_image_format:
                tier = handoff.original.subscription_tier
                try:
                    build_selected_visual_recipe('short_essay', tier=tier, language='ja',
                        selection=value['visual_selection'], visual_plus_editor=visual_plus_editor and tier == 'plus',
                        fixed_image_format=True)
                except PieceContractError:
                    raise _error('PIECE_VISUAL_SELECTION_NOT_ALLOWED') from None
            change = value.get('redaction')
            basis = None
            personal = change is not None or type(handoff) in _ORIGINAL_HANDOFF_TYPES
            if personal:
                from piece_v2_original_review import inspect_original, verify_original
                from piece_v2_redaction import load_basis
                if change is not None and change['kind'] != 'memo':
                    basis = await load_basis(owner, change, load_record)
                source_artifact = await inspect_original(handoff, value, basis, select=self._selected_model)
            else:
                source_artifact = _adjusted_original(handoff, value) or _literal_original(handoff, value)
            selected = None if source_artifact is not None else self._selected_model()
            fit_base = None
            if fit is not None:
                if selected is None and source_artifact is None:
                    raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
                fit_base = await _load_layout_fit_base(owner, lineage, fit, allowed_renderers, load_record)
                _current_stored_format(fit_base, handoff.original.subscription_tier)
                if require_current is not None:
                    require_current()
            model_input = None
            model_unavailable = False
            if selected is not None:
                from cocolon_meaning_experience_engine.piece_semantic_admission import PieceModelInputV1
                from piece_model_source import require_current_piece_model_source
                source_request, model_request = _prepare_model_inputs(handoff, value)
                fingerprint = canonical_sha256_hex(dict(request=value,
                    prepared_request_id=model_request.request_id, ttl_seconds=ttl_seconds,
                    renderer_version=renderer_version,
                    allowed_renderers=None if allowed_renderers is None else list(allowed_renderers),
                    expected_subscription_tier=expected_subscription_tier))
                started = perf_counter()
                try:
                    receipt = await _shared_model_receipt(owner, key, fingerprint, selected, model_request,
                        retain=model_releases, source_request=source_request)
                finally:
                    set_metric('piece_preview_model_wait_ms', round((perf_counter() - started) * 1000, 2))
                require_current_piece_model_source(selected)
                model_unavailable = getattr(receipt, 'status', None) in _MODEL_UNAVAILABLE
                if model_unavailable and fit_base is None:
                    raise _error('PIECE_TEMPORARILY_UNAVAILABLE')
                if require_current is not None:
                    require_current()
                model_input = PieceModelInputV1(model_request, receipt)
            # Materialize the body against the same handoff used for the
            # model call. The issuer checks it again before and after review.
            try:
                started = perf_counter()
                try:
                    prepared = None if model_unavailable else self._assemble_original(
                        handoff, value, model_input, visual_plus_editor=visual_plus_editor,
                        fixed_image_format=fixed_image_format, source_artifact=source_artifact)
                finally:
                    set_metric('piece_preview_candidate_ms', round((perf_counter() - started) * 1000, 2))
            except PieceContractError as exc:
                if fit_base is None or exc.detail not in _FIT_OUTPUT_REJECTIONS:
                    raise
                prepared = None
            if fit_base is not None:
                artifact = prepared.artifact_payload() if prepared is not None else None
                if (artifact is None or artifact['format_type'] != fit_base['format_type']
                        or len(artifact['piece_text']) > fit['max_characters']):
                    # Reuse the prior text only while its saved source and
                    # reviewed preview are both still current.
                    current = await _revalidate_handoff(self._source_adapter, authorization, handoff)
                    latest = await _load_layout_fit_base(owner, lineage, fit, allowed_renderers, load_record)
                    if current != handoff or latest != fit_base:
                        raise _error('PIECE_CONFLICT')
                    if selected is not None:
                        require_current_piece_model_source(selected)
                    if require_current is not None:
                        require_current()
                    raise _error('PIECE_FORMAT_NOT_ELIGIBLE')
                if (artifact['visual_recipe_hash'] != fit_base['visual_recipe_hash']
                        or renderer_version != fit_base['renderer_version']):
                    raise _error('PIECE_CONFLICT')
            # Lazy import: the reviewer uses PreparedPiecePreview from this module.
            from piece_v2_safety_review import review_prepared_original
            if require_current is not None:
                require_current()
            async def review_copy(candidate):
                return await verify_original(candidate, value, basis, source_artifact)

            async def current_rpc(name, args):
                if basis is not None and await load_basis(owner, change, load_record) != basis:
                    raise _error('PIECE_CONFLICT')
                if fit_base is not None:
                    latest = await _load_layout_fit_base(owner, lineage, fit, allowed_renderers, load_record)
                    if latest != fit_base:
                        raise _error('PIECE_CONFLICT')
                if selected is not None:
                    require_current_piece_model_source(selected)
                if require_current is not None:
                    require_current()
                return await rpc(name, args)
            return await self.issue_prepared_original(authorization, value, prepared,
                idempotency_key=idempotency_key, ttl_seconds=ttl_seconds,
                renderer_version=renderer_version, rpc=current_rpc,
                safety_review=review_copy if personal else review_prepared_original,
                allowed_renderers=allowed_renderers,
                visual_plus_editor=visual_plus_editor, fixed_image_format=fixed_image_format)
        except PieceContractError as exc:
            if exc.code == 'PIECE_FORMAT_NOT_ELIGIBLE' and exc.detail == 'length':
                raise PieceContractError(exc.code, 'length') from None
            if exc.code == 'PIECE_SAFETY_UNAVAILABLE':
                error = PieceContractError(exc.code, 'context' if exc.detail == 'context' else None)
                error.review_range = getattr(exc, 'review_range', None)
                raise error from None
            raise _error(exc.code if exc.code in errors else 'PIECE_TEMPORARILY_UNAVAILABLE') from None
        except Exception:
            # No fallback or retry, including after a possibly committed write.
            # BaseException cancellation continues to propagate unchanged.
            raise _error('PIECE_TEMPORARILY_UNAVAILABLE') from None
        finally:
            if pending_replay is not None:
                if not pending_replay.done():
                    pending_replay.cancel()
                await asyncio.gather(pending_replay, return_exceptions=True)
            for release in model_releases:
                release()
