"""Bounded review of a server-held saved-source Piece before B5 issuance.

Use with PiecePreviewService.issue_prepared_original(safety_review=...). That
service, not this pure reviewer, owns authentication, source/tier revalidation
and the transactional source fence. A dataclass is not proof of authentication.

This connects the existing source scanner, role abstraction, format contracts
and author-free S7 review. Refined original and answer fields are scanned and
qualified separately, without treating generated Emlis prose as source.
It does not author or repair text, call an external
model, select a renderer/TTL, mount HTTP, or enable public/private export.
The scanner and source parser remain bounded implementations, not a claim of
complete PCE-4 coverage, independent linguistic review or product acceptance.
"""
from __future__ import annotations

import unicodedata

from piece_text_formatter import STATE_BLOCKED, format_reflection_text
from piece_v2_content_policy import (
    FORMATS, check_existing_detectors, validate_candidate_text,
    validate_source_meaning_preservation, validate_piece_model_preservation,
)
from piece_v2_contract import (
    PIECE_V2_CONTRACT_VERSIONS, PieceContractError, canonical_sha256_hex,
    validate_piece_text_binding,
)
from piece_v2_preview_service import (
    PreparedPiecePreview, _HANDOFF_TYPES, _ORIGINAL_HANDOFF_TYPES, _model_source_request, _project_handoff_source, _source_texts,
)
from piece_v2_generation import (
    saved_original_adjusted_piece, saved_original_literal_piece, saved_original_short_memo_piece,
)
from piece_v2_safe_transform import review_piece_source_text
from piece_v2_source_adapter import PieceSavedRefinedHandoff, PieceSavedCorrectedHandoff
from cocolon_meaning_experience_engine.piece_source import build_piece_source_meaning
from cocolon_meaning_experience_engine.piece_v1c import (
    PieceArtifact, compile_piece_artifact_plan, _has_topic_qualification,
)

_ARTIFACT_FIELDS = frozenset({
    'api_contract_version', 'piece_contract_version', 'format_type',
    'eligible_formats', 'content_payload', 'content_payload_hash',
    'piece_text', 'piece_text_hash', 'visual_recipe', 'visual_recipe_hash',
    'visibility_scope',
})


def _reject() -> None:
    raise PieceContractError('PIECE_SAFETY_UNAVAILABLE')


def _scan(text: str) -> bool:
    """Return blocked for the existing severe detector; otherwise check all.

    Compatibility normalization is a detection-only view. Neither this view
    nor the legacy formatter's masked/normalized display is ever returned as
    Piece text or used to replace the original source/hash.
    """
    if type(text) is not str:
        _reject()
    result = format_reflection_text(unicodedata.normalize('NFKC', text))
    if result.display_state == STATE_BLOCKED:
        return True
    check_existing_detectors(text)
    return False


def _artifact(prepared: PreparedPiecePreview) -> tuple[dict, PieceArtifact]:
    value = prepared.artifact_payload()
    if (type(value) is not dict or set(value) != _ARTIFACT_FIELDS
            or value['api_contract_version'] != PIECE_V2_CONTRACT_VERSIONS['api_contract_version']
            or value['piece_contract_version'] != PIECE_V2_CONTRACT_VERSIONS['piece_contract_version']
            or value['visibility_scope'] != 'private'):
        _reject()
    payload, eligible = value['content_payload'], value['eligible_formats']
    if (type(payload) is not dict or type(eligible) is not list
            or not eligible or any(type(fmt) is not str or fmt not in FORMATS for fmt in eligible)
            or type(payload.get('body_blocks')) is not list
            or any(type(block) is not str for block in payload['body_blocks'])
            or value['format_type'] not in eligible):
        _reject()
    validate_piece_text_binding(payload, value['piece_text'], value['piece_text_hash'])
    if value['content_payload_hash'] != canonical_sha256_hex(payload):
        _reject()
    artifact = PieceArtifact(tuple(payload['body_blocks']), value['piece_text'],
                             value['piece_text_hash'], value['format_type'], tuple(eligible))
    # No title/translated text/hidden content or future payload schema may be
    # silently discarded when projecting into the current Piece artifact.
    if artifact.content_payload() != payload:
        _reject()
    return payload, artifact


def _check_formats(meaning, plan, payload: dict, artifact: PieceArtifact) -> None:
    """Review the supplied whole body; never rerun the author for each format.

    Reuse the current envelope validator and source-plan eligibility. Quote
    must not drop a second proposition or written scope; declaration needs
    the source plan's explicit present-commitment admission. Check the entire
    offered list as well as the selected format, without trusting list order,
    duplicates, a client choice, a generated flag, or a matching text hash.
    """
    eligible = []
    for fmt in FORMATS:
        if fmt == 'quote' and (len(meaning.graph.nodes) != 1 or meaning.expression_scopes
                               or _has_topic_qualification(meaning, plan.duties)):
            continue
        if fmt == 'declaration' and not plan.declaration_eligible:
            continue
        try:
            validate_candidate_text(dict(payload, format_type=fmt))
        except PieceContractError:
            continue
        eligible.append(fmt)
    if (artifact.eligible_formats != tuple(eligible)
            or artifact.format_type not in eligible):
        _reject()


def _review_original_artifact(source, owner, payload, artifact, *, original_memo_only=False,
                              select_long_memo=False):
    meaning = build_piece_source_meaning(source, expected_owner_id=owner,
        expected_saved_input_id=source.saved_input_id, expected_source_version=source.source_version,
        original_memo_only=original_memo_only, select_long_memo=select_long_memo)
    plan = compile_piece_artifact_plan(meaning)
    if artifact.format_type == 'short_essay' and artifact.eligible_formats == ('short_essay',):
        # Recheck any licensed object particle in the final visible
        # sentences against the current original and both field ranges.
        validate_piece_model_preservation(meaning, plan, artifact, allow_task_object_particle=True)
    else:
        validate_source_meaning_preservation(meaning, plan, artifact)
        _check_formats(meaning, plan, payload, artifact)
    return 'transformed' if meaning.role_bindings else 'ready'


async def review_prepared_original(prepared: PreparedPiecePreview) -> str:
    """Return only ready/transformed/ineligible/blocked for this exact artifact.

    There is no success shortcut for private visibility or a paid tier. Source
    and post-format scans are distinct from meaning preservation. Rebuilding
    source meaning/plan uses the existing owners, NOT an author or engine
    replay. For an adjusted original, derive its exact safe projection from
    the saved source and check it against the entire artifact.

    Contract rejection is a body-free ineligible verdict. An unexpected
    implementation failure remains a fixed temporary-unavailable exception;
    cancellation and other BaseException signals still propagate.
    The preview issuer relies on this review performing no awaits or IO.
    """
    try:
        if type(prepared) is not PreparedPiecePreview or type(prepared.handoff) not in _HANDOFF_TYPES:
            _reject()
        payload, artifact = _artifact(prepared)
        # All handoffs, including an adjusted or model-written work, must
        # check the actual visible text before a successful verdict.
        from piece_v2_submitted_note import private_piece_disclosure
        if private_piece_disclosure(artifact.piece_text):
            return 'blocked'
        handoff = prepared.handoff
        source = _project_handoff_source(handoff)
        adjusted = None
        for text in _source_texts(source):
            result = review_piece_source_text(text)
            if result.decision == 'adjusted' and type(handoff) in _ORIGINAL_HANDOFF_TYPES:
                adjusted = saved_original_adjusted_piece(source, result.text)
                break
            if _scan(text) or result.decision != 'unchanged':
                return 'blocked'
        if _scan(artifact.piece_text) or review_piece_source_text(artifact.piece_text).decision != 'unchanged':
            return 'blocked'
        if adjusted is not None:
            return 'transformed' if adjusted == artifact else 'ineligible'
        from piece_v2_source_adapter import PieceSavedDeepInsightHandoff
        if type(handoff) is PieceSavedDeepInsightHandoff:
            from cocolon_meaning_experience_engine.piece_semantic_admission import piece_model_source_plan

            if artifact.format_type != 'short_essay' or artifact.eligible_formats != ('short_essay',):
                _reject()
            meaning, plan = piece_model_source_plan(_model_source_request(handoff, {'requested_format': None}))
            validate_piece_model_preservation(meaning, plan, artifact)
            return 'transformed' if ((meaning.original is not None and meaning.original.role_bindings)
                or (meaning.supplemental is not None and meaning.supplemental.role_bindings)) else 'ready'
        if type(handoff) in (PieceSavedRefinedHandoff, PieceSavedCorrectedHandoff):
            from cocolon_meaning_experience_engine.piece_refined import (
                build_refined_meaning, _plans,
            )
            from cocolon_meaning_experience_engine.piece_v1c import PieceGenerationRequest
            # Scan both admitted fields before their existing public-role
            # abstraction, without treating Emlis prose or frame metadata as
            # the user's semantic material.
            meaning = build_refined_meaning(PieceGenerationRequest(
                'piece-refined-safety-review', source, handoff.original.authenticated_owner_id,
                handoff.original.saved_input_id, handoff.original.source_input_version,
                tier=handoff.original.subscription_tier))
            plan = _plans(meaning)
            validate_piece_model_preservation(meaning, plan, artifact, allow_bound_editorial=True)
            if artifact.format_type != 'short_essay' or artifact.eligible_formats != ('short_essay',):
                _reject()
            return 'transformed' if ((meaning.original is not None and meaning.original.role_bindings)
                or (meaning.supplemental is not None and meaning.supplemental.role_bindings)) else 'ready'
        if type(handoff) in _ORIGINAL_HANDOFF_TYPES:
            from piece_v2_submitted_note import (
                creator_label, private_note_details, saved_submitted_note, visible_private_detail,
            )
            # A model can return the literal field after the submitted-note
            # route declined it. Recheck a third party's identifying or
            # sensitive details in the visible text on that route as well.
            if visible_private_detail(artifact.piece_text):
                return 'blocked'
            label = creator_label(source)
            if label and label in unicodedata.normalize('NFKC', ''.join(artifact.piece_text.split())):
                return 'blocked'
            note = saved_submitted_note(source)
            # A previous visual may predate explicit blank-line grouping.
            # Reprove the exact previous layout from the same saved words
            # and the same privacy checks, never accept arbitrary reflow.
            if note is not None and (note == artifact or
                                     saved_submitted_note(source, previous_layout=True) == artifact):
                return 'transformed' if label else 'ready'
            if label and note is not None:
                return 'ineligible'
        from piece_v2_linked_diary import saved_diary_continuation
        if type(handoff) in _ORIGINAL_HANDOFF_TYPES and (saved_original_literal_piece(source) == artifact
                or saved_diary_continuation(source) == artifact
                or saved_original_short_memo_piece(source, verbatim_blocks=artifact.body_blocks) == artifact):
            # Same current saved field and every visible byte must match.
            return 'blocked' if private_note_details(artifact.piece_text) else 'ready'
        owner = handoff.original.authenticated_owner_id
        try:
            return _review_original_artifact(source, owner, payload, artifact)
        except PieceContractError:
            # A persisted draft may have been built with the full source or
            # with the thought-only policy. Reprove the complete selected
            # field under the same immutable original on visual-only updates.
            try:
                return _review_original_artifact(source, owner, payload, artifact, original_memo_only=True)
            except PieceContractError:
                # The long-thought scope is derived entirely from the same
                # saved source and may not be chosen by a preview or its body.
                return _review_original_artifact(source, owner, payload, artifact, select_long_memo=True)
    except PieceContractError:
        return 'ineligible'
    except (KeyError, TypeError, ValueError, UnicodeError, RecursionError):
        return 'ineligible'
    except Exception:
        raise PieceContractError('PIECE_TEMPORARILY_UNAVAILABLE') from None
