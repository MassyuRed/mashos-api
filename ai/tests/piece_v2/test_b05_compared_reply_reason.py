"""A reason from the selected first answer belongs to this occasion's reply."""

from asyncio import run
from dataclasses import replace
from hashlib import sha256

import pytest

from cocolon_meaning_experience_engine.piece_semantic_admission import piece_model_source_plan
from cocolon_meaning_experience_engine.piece_v1c import (
    MODEL_MEMO_SELECTION_PROFILE, PieceArtifact, realize_piece_model_artifact,
)
from piece_v2_content_policy import validate_piece_model_preservation
from piece_v2_contract import PieceContractError, canonical_json_bytes
from piece_v2_preview_service import _model_source_request
from piece_v2_source_adapter import PieceSavedSourceAdapter
import test_b05_question_first_handoff as handoff
from test_emlis_q3_application import qdb


REQUEST = '前回も今回も同僚から休日出勤を頼まれた。'


@pytest.mark.parametrize('tier,memo,previous,current,answer', [
    pytest.param('plus', REQUEST, '引き受けた', '断った', '先約があったからです。',
                 id='decline-one-reason'),
    pytest.param('premium', REQUEST, '引き受けた', '断った', '先約があったし、準備する時間もなかったからです。',
                 id='decline-two-reasons'),
    pytest.param('plus', '前回も今回も友人から映画に誘われた。', '行った', '断った',
                 '疲れていたし、予定もあったからです。', id='invitation'),
    pytest.param('premium', '前回も今回も後輩からシフトの交代を頼まれた。', '断った', '引き受けた',
                 '予定が空いていたし、時間に余裕もあったからです。', id='accept'),
])
def test_piece_binds_selected_reason_to_current_reply(qdb, monkeypatch, tier, memo, previous, current, answer):
    action = f'前回は{previous}。今回は{current}。'
    monkeypatch.setattr(handoff, 'ONE', memo)
    monkeypatch.setattr(handoff, 'THREE', memo)
    state, saved, _ = handoff.prepare_question_first(
        qdb, monkeypatch, tier, 1, ending='stop' if tier == 'premium' else None,
        action_text=action, answer_texts=(answer,))
    question = state['initial_dto']['pending_question']
    assert question['text'].startswith('今回、') and current + 'のは' in question['text']
    assert question['question_id'] == saved.compared_reply_question_id == saved.supplemental.question_id
    assert saved.supplemental_update_operation == 'ADD'
    with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
        run(PieceSavedSourceAdapter().resolve_refined_handoff(
            'Bearer ' + state['token'], state['source_id'],
            supplemental_answer_identity=saved.supplemental.answer_id, opted_in=False))

    def plan_for(source):
        request = _model_source_request(source, {'requested_format': None})
        return piece_model_source_plan(request, realization_profile=MODEL_MEMO_SELECTION_PROFILE)

    with pytest.raises(PieceContractError, match='piece_refined_question_binding'):
        plan_for(replace(saved, compared_reply_question_id='another-question'))
    for changed in (replace(saved.supplemental, question_id='another-question'),
                    replace(saved.supplemental, answer_text_private='雨だったからです。')):
        with pytest.raises(PieceContractError):
            plan_for(replace(saved, supplemental=changed))
    swapped = f'前回は{current}。今回は{previous}。'
    original = saved.original.original_payload()
    original['memo_action'] = swapped
    with pytest.raises(PieceContractError):
        plan_for(replace(saved, original=replace(saved.original, _original_json=canonical_json_bytes(original))))
    meaning, plan = plan_for(saved)

    def author(blocks):
        return realize_piece_model_artifact(meaning, plan, body_blocks=blocks, tier=tier,
            requested_format=None, realization_profile=MODEL_MEMO_SELECTION_PROFILE)

    def review(blocks):
        # Use the independent reader's display envelope. Recompute the hash so
        # that an altered body must fail on its content, not a stale checksum.
        text = '\n\n'.join(blocks)
        body = PieceArtifact(blocks, text, sha256(text.encode()).hexdigest(), 'short_essay', ('short_essay',))
        validate_piece_model_preservation(meaning, plan, body, allow_bound_editorial=True)

    expected = (memo, action, answer)
    artifact = author(expected)
    assert artifact.body_blocks == expected
    assert artifact.piece_text == '\n\n'.join(expected)
    review(artifact.body_blocks)

    changes = [
        (memo, swapped, answer),
        (memo, action, '雨だったからです。'),
        (memo, action),
    ]
    if 'し、' in answer:
        changes.append((memo, action, answer.split('し、')[0] + 'からです。'))
    for altered in changes:
        with pytest.raises(PieceContractError):
            author(altered)
        with pytest.raises(PieceContractError):
            review(altered)
