"""Transport for Piece's saved-source references and explicit answer selection.

The 2026-10-08 binding is GET /emotion/piece/source-ref/{saved_input_id}.
The separate router is installed by the existing Piece application factory,
not included in api_piece_v2.router. Import does not enable a deployed service.
Importing this module performs no reads or writes. Explicitly mounted test apps
can exercise it with explicit server readiness; live admission is separate.
A saved answer identity selects legacy refined material. selected_texts=1
requests the server's saved choices. Neither option admits a client body.
Source eligibility belongs to the saved adapter. References do not authorize
preview, save or image export.
"""
from __future__ import annotations

import json
import re
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from api_piece_v2 import _authenticated_owner, _response, _OperationFeatures
from piece_v2_contract import (
    SELECTED_TEXTS_PIECE_SOURCE_KIND, validate_selected_piece_ref,
    DEEP_INSIGHT_PIECE_SOURCE_KIND, PieceContractError, validate_deep_insight_piece_ref,
)

source_ref_router = APIRouter(prefix='/emotion/piece')
_SOURCE_REF_FIELDS = frozenset({
    'source_input_id', 'source_input_version', 'source_input_bundle_commitment',
    'emlis_observation_stage', 'emlis_observation_result_identity',
    'question_need_decision_identity', 'supplemental_answer_identity',
})
_SOURCE_REF_STATUS = {
    'PIECE_REQUEST_INVALID': 400, 'PIECE_AUTH_REQUIRED': 401,
    'PIECE_SOURCE_NOT_FOUND': 404, 'PIECE_SOURCE_NOT_ELIGIBLE': 422,
    'PIECE_CONFLICT': 409, 'PIECE_TEMPORARILY_UNAVAILABLE': 503,
    'PIECE_FEATURE_DISABLED': 503,
}


def _source_ref_response(value: object, saved_input_id: str, *, selected_answer: str | None = None) -> dict:
    """Reject malformed/private additions, rather than trimming them away."""
    def reference(item):
        return (type(item) is str and bool(item)
                and not any(c.isspace() or 0xD800 <= ord(c) <= 0xDFFF for c in item))

    try:
        if type(value) is not dict or set(value) != _SOURCE_REF_FIELDS:
            raise ValueError
        if (value['source_input_id'] != saved_input_id
                or value['source_input_version'] != 'emlis.current_input_bundle.v1'
                or type(value['source_input_bundle_commitment']) is not str
                or re.fullmatch(r'sha256:[0-9a-f]{64}', value['source_input_bundle_commitment']) is None
                or not reference(value['emlis_observation_result_identity'])):
            raise ValueError
        stage, question = value['emlis_observation_stage'], value['question_need_decision_identity']
        answer = value['supplemental_answer_identity']
        if not ((selected_answer is None and answer is None and (
                    stage == 'normal_observation' and question is None
                    or stage == 'corrected_observation' and question is None
                    or stage == 'pre_question_observation' and reference(question)))
                or (selected_answer is not None and stage in {'refined_observation','corrected_observation'}
                    and reference(question) and answer == selected_answer)):
            raise ValueError
        # Exact scalar-only projection; no private handoff, body, owner or tier.
        return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except Exception:
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE') from None


@source_ref_router.get('/source-ref/{saved_input_id}')
async def read_original_source_ref(saved_input_id: str, request: Request) -> JSONResponse:
    """Explicit authenticated GET, without source generation or persistence.

    The saved-state adapter performs the current-owner/source checks and its
    pre-return revalidation. A later preview request independently revalidates.
    A single selector can name an existing answer or request the saved
    choices. Without a selector, the original-only lookup remains unchanged.
    A caller stage, owner, tier, body or eligibility flag is never accepted.
    """
    features = _OperationFeatures(request, 'piece_v2_preview_enabled')
    try:
        await _authenticated_owner(request)
        features.require()
        query = list(request.query_params.multi_items())
        if (query and (len(query) != 1 or query[0][0] not in {
                'supplemental_answer_identity', 'deep_insight_question_id', 'selected_texts'})) or await request.body():
            raise PieceContractError('PIECE_REQUEST_INVALID')
        selected_texts = bool(query and query[0][0] == 'selected_texts')
        if selected_texts and query[0][1] != '1':
            raise PieceContractError('PIECE_REQUEST_INVALID')
        selected_answer = query[0][1] if query and not selected_texts else None
        try:
            identifier = UUID(saved_input_id)
            if identifier.int == 0 or str(identifier) != saved_input_id:
                raise ValueError
            if selected_answer is not None:
                answer_uuid = UUID(selected_answer)
                if answer_uuid.int == 0 or str(answer_uuid) != selected_answer:
                    raise ValueError
        except (ValueError, AttributeError):
            raise PieceContractError('PIECE_REQUEST_INVALID') from None
        features.require()
        from piece_v2_source_adapter import PieceSavedSourceAdapter
        adapter = PieceSavedSourceAdapter()
        if selected_texts:
            from piece_v2_source_adapter import project_saved_selected_source
            handoff = await features.wrap(adapter.resolve_selected_handoff)(
                request.headers['authorization'], saved_input_id)
            project_saved_selected_source(handoff)
            result = {
                'source_kind': SELECTED_TEXTS_PIECE_SOURCE_KIND,
                'source_input_id': saved_input_id,
                'source_commitment': handoff.source_commitment,
            }
            validate_selected_piece_ref(result)
            features.require()
            return _response(result)
        if query and query[0][0] == 'deep_insight_question_id':
            from cocolon_meaning_experience_engine.piece_deep_insight import validate_deep_insight_piece_source
            from piece_v2_source_adapter import project_saved_deep_insight_source
            handoff = await features.wrap(adapter.resolve_deep_insight_handoff)(
                request.headers['authorization'], saved_input_id, question_id=selected_answer)
            try:
                validate_deep_insight_piece_source(project_saved_deep_insight_source(handoff))
            except ValueError:
                raise PieceContractError('PIECE_SOURCE_NOT_ELIGIBLE') from None
            result = {
                'source_kind': DEEP_INSIGHT_PIECE_SOURCE_KIND,
                'source_input_id': saved_input_id,
                'deep_insight_question_id': selected_answer,
                'source_commitment': handoff.source_commitment,
            }
            validate_deep_insight_piece_ref(result)
            features.require()
            return _response(result)
        if selected_answer is None:
            result = await features.wrap(adapter.resolve_original_source_ref)(
                request.headers['authorization'], saved_input_id)
        else:
            result = await features.wrap(adapter.resolve_refined_source_ref)(
                request.headers['authorization'], saved_input_id,
                supplemental_answer_identity=selected_answer, opted_in=True)
        features.require()
        return _response(_source_ref_response(result, saved_input_id, selected_answer=selected_answer))
    except Exception as exc:
        # No source fragments, tokens or infrastructure details in the reply.
        # BaseException/task cancellation is intentionally not caught.
        return features.failure(exc, _SOURCE_REF_STATUS)


def _image_text(handoff) -> str:
    """Only author-provided words. Never include the event, AI, or unselected notes."""
    from piece_v2_source_adapter import (
        PieceSavedSelectedHandoff, PieceSavedDeepInsightHandoff, project_saved_original_source,
    )
    parts = [project_saved_original_source(handoff.original, source_stage='normal_observation').original_text]
    if type(handoff) is PieceSavedSelectedHandoff:
        parts.extend(handoff.texts)
    elif type(handoff) is PieceSavedDeepInsightHandoff:
        # Only this specific answer was chosen via the reflection history.
        parts.append(handoff.answer_text)
    # A legacy reference does not establish consent to include older answers.
    if any(type(text) is not str or not text.strip() for text in parts):
        raise PieceContractError('PIECE_SOURCE_NOT_ELIGIBLE')
    return '\n'.join(parts)


@source_ref_router.post('/image-source')
async def read_image_source(request: Request) -> JSONResponse:
    """Read an owned, current source for the device editor. No draft or publication."""
    from piece_v2_source_adapter import PieceSavedSourceAdapter
    from piece_v2_preview_service import (
        _canonical_handoff_lineage, _request_snapshot, _resolve_handoff,
        _revalidate_handoff, _source_ref_from_lineage,
    )
    features = _OperationFeatures(request, 'piece_v2_preview_enabled')
    try:
        owner = await _authenticated_owner(request)
        features.require()
        try:
            raw = await request.json()
        except (ValueError, UnicodeError):
            raise PieceContractError('PIECE_REQUEST_INVALID') from None
        if (request.query_params or type(raw) is not dict
                or set(raw) != {'source_ref', 'requested_format', 'visual_selection'}
                or raw['requested_format'] is not None or raw['visual_selection'] != {
                    'theme_id': None, 'aspect_ratio': None, 'branding_mode': None}):
            raise PieceContractError('PIECE_REQUEST_INVALID')
        ref = _request_snapshot(raw)['source_ref']
        adapter = PieceSavedSourceAdapter()
        auth = request.headers['authorization']
        handoff = await features.wrap(_resolve_handoff)(adapter, auth, ref)
        if handoff.original.authenticated_owner_id != owner:
            raise PieceContractError('PIECE_SOURCE_NOT_FOUND')
        if handoff.original.selected_texts_required:
            raise PieceContractError('PIECE_SOURCE_NOT_ELIGIBLE')
        if _source_ref_from_lineage(_canonical_handoff_lineage(handoff)) != ref:
            raise PieceContractError('PIECE_CONFLICT')
        text = _image_text(handoff)
        current = await features.wrap(_revalidate_handoff)(adapter, auth, handoff)
        if current != handoff or current.original.selected_texts_required:
            raise PieceContractError('PIECE_CONFLICT')
        features.require()
        return _response({'piece_text': text})
    except Exception as exc:
        return features.failure(exc, _SOURCE_REF_STATUS)
