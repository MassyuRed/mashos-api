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
from piece_v2_contract import PieceContractError, canonical_json_bytes
from piece_v2_preview_service import PiecePreviewService, _model_source_request
from piece_v2_safety_review import review_prepared_original
from piece_v2_source_adapter import _saved_original
from test_b05b_piece_visual_change import Adapter, request


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('memo', [
    '家族が入院した', '友だちが入院した', '夫が入院した', '妻が通院中', '友人は入院中', '母が入院中で心配',
    'おばあちゃんが入院した', '同僚が通院中', 'お母さんが入院した', '明日は友人が入院する',
    '父が明日から入院らしい', '仲のいい先輩が再入院みたい', 'これから父が退院とのこと',
    '上司が再入院なんだって', '弟の通院に付き添う', '姪が通院している', '母入院', '先生が通院中',
    '見本太郎と遊んだ', '三角晴代と映画を見た', '星見ひかると遊んだ', 'ミカと映画',
])
def test_literal_model_response_cannot_reintroduce_family_health_detail(tier, memo):
    from piece_v2_submitted_note import visible_private_detail
    assert visible_private_detail(memo)
    # A short unpunctuated literal may already have been rejected by the
    # model admission path. Use the multi-clause form to reach final review.
    memo = '星が見える！' + memo + '！'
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
    try:
        preview = PiecePreviewService._assemble_original(handoff, value, PieceModelInputV1(prepared, reply))
    except PieceContractError as error:
        # A decline before final review is also safe. The original
        # admitted model case must still exercise final review.
        assert memo != '星が見える！家族が入院した！'
        assert error.code == 'PIECE_SOURCE_NOT_ELIGIBLE'
        return
    assert preview.artifact_payload()['piece_text'] == memo
    assert asyncio.run(review_prepared_original(preview)) == 'blocked'


@pytest.mark.parametrize('memo', [
    '今日もちゃんとご飯を食べた', '明日もちゃんと話せるかな', '自分の気持ちを大切にしたいと話した',
    'もう一度家族と話したい', '今週末家族と旅行', '先輩後輩と話した', '営業開始前に電話',
    'ママと散歩', 'パパと映画', 'パートナーと旅行', 'ペットと散歩', '配偶者と食事',
    '友だちと一緒に映画を見た', '今年家族と旅行', '友人は優しい',
])
def test_an_adverb_or_relationship_is_not_a_name(memo):
    from piece_v2_submitted_note import visible_private_detail
    assert not visible_private_detail(memo)


@pytest.mark.parametrize('memo', [
    '妹が\n通院らしい', 'お父さん\u3000入院だって', '父が\n明日から「入院」らしい',
    '祖母は１２月２４日から入院予定', '先生が急に入院した', '相方が通院中',
])
def test_care_disclosure_across_layout_boundaries(memo):
    from piece_v2_submitted_note import saved_submitted_note, visible_private_detail
    from test_b05_diary_meeting import _request
    assert visible_private_detail(memo)
    assert saved_submitted_note(_request(memo, None, 'free').source) is None


@pytest.mark.parametrize('memo', [
    '私の入院が決まって父に話した', '友人に自分の入院の話をした',
    '私の入院中、友達が来てくれた', '母に聞いた。私、明日から入院らしい',
    '父は入院棟の前で待っている', '友人が入院費用を調べてくれた',
    '母は笑っていた。パソコンが明日から入院らしい', '姉のパソコンは再入院みたい',
])
def test_first_person_and_non_patient_mentions_keep_the_authors_ending(memo):
    from piece_v2_submitted_note import saved_submitted_note, visible_private_detail
    from test_b05_diary_meeting import _request

    assert not visible_private_detail(memo)
    assert saved_submitted_note(_request(memo, None, 'free').source).piece_text == memo
