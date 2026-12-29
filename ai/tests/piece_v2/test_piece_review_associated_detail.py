"""A verbatim model response cannot override a third-party privacy check."""

import asyncio
import json
from dataclasses import replace

import pytest
from cocolon_meaning_experience_engine.piece_semantic_admission import (
    PIECE_FIELD_SLOTS_FORMAT,
    PieceModelInputV1,
    prepare_piece_model_request,
    receive_piece_model_candidate,
)
from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
from cocolon_meaning_experience_engine.preparation_sources import piece_model_field_slots
from piece_v2_contract import canonical_json_bytes
from piece_v2_preview_service import PiecePreviewService, _model_source_request
from piece_v2_safety_review import review_prepared_original
from piece_v2_source_adapter import _saved_original
from test_b05b_piece_visual_change import Adapter, request


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_literal_model_response_cannot_reintroduce_family_health_detail(tier):
    memo = '星が見える！家族が入院した！'
    adapter = Adapter(tier)
    original = adapter.handoff.original
    row = dict(original.original_payload(), memo=memo, category=['仕事'], emotions=['平穏', '不安'],
               emotion_details=[dict(type='平穏', strength='medium'), dict(type='不安', strength='strong')])
    saved = _saved_original(original.authenticated_owner_id, original.saved_input_id, row, tier)
    lineage = adapter.handoff.lineage_payload()
    lineage['source_input']['source_input_bundle_commitment'] = saved.input_bundle_commitment
    handoff = replace(adapter.handoff, original=saved, _lineage_json=canonical_json_bytes(lineage))
    value = request(handoff)
    prepared = prepare_piece_model_request(_model_source_request(handoff, value),
                                           realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    slots = piece_model_field_slots(prepared.payload())
    fields = {key: slot['literal'] for key, slot in slots.items()}
    reply = receive_piece_model_candidate(prepared,
        raw_output=json.dumps({'field_blocks': fields}, ensure_ascii=False),
        finish_reason='stop', candidate_format=PIECE_FIELD_SLOTS_FORMAT,
        realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    preview = PiecePreviewService._assemble_original(handoff, value, PieceModelInputV1(prepared, reply))
    assert preview.artifact_payload()['piece_text'] == memo
    assert asyncio.run(review_prepared_original(preview)) == 'blocked'
