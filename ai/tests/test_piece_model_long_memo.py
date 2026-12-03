"""Keep one authored thought from a long saved record through normal admission."""
import asyncio
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.piece_semantic_admission import (
    PIECE_FIELD_SLOTS_FORMAT, PieceModelInputV1, piece_model_source_plan,
    prepare_piece_model_request, receive_piece_model_candidate,
)
from cocolon_meaning_experience_engine.piece_source import validate_piece_saved_fields
from cocolon_meaning_experience_engine.piece_v1c import (
    MODEL_MEMO_SELECTION_PROFILE, PieceGenerationRequest,
)
from piece_model_source import build_piece_model_messages
from piece_v2_contract import PieceContractError, canonical_json_bytes
from piece_v2_generation import PieceSourceSnapshot, generate_piece_candidate
from piece_v2_preview_service import PiecePreviewService
from piece_v2_safety_review import review_prepared_original
from piece_v2_source_adapter import PieceSavedHandoff, _saved_original


FOCUS = ('返してもらえる時刻を確かめた後に貸すと返事をし、予定より少し前に実際に返ってきました。'
         '祖母から受け継いだことだけで返事を決めたわけではありません。'
         '自分の次の約束に使える時間が分かったことを、貸した理由として残しました。')
WRITTEN_CHOICE = ('私が今日の記録に残したいのは、仕事の後に返してもらえる日を先に確かめてから本を貸したことです。'
                  '前から知っている相手だから貸したわけではありません。')
OTHER_THOUGHTS = ('私は散歩の時間を大切にしたい。', '私は手書きの地図が好きです。')
SECOND_WRITTEN_CHOICE = 'わたしが記録に残しておきたいのは、渡す前にページ数を確かめたことです。'
OTHER_WRITER_QUOTE = '友人の日記を読みました。『\n' + SECOND_WRITTEN_CHOICE + '\n』'
BACKGROUND = '展示の写真を机に置きました。\n' * 45
ACTION = '会で頼まれた資料を机に置きました。\n' * 39
PROFILE = MODEL_MEMO_SELECTION_PROFILE


def saved_request(*, focus=FOCUS, tier='free'):
    memo = BACKGROUND + focus + '\u2029' + BACKGROUND.rstrip()
    original = dict(id='record', created_at='2026-12-03T01:00:00Z', memo=memo,
                    memo_action=ACTION, category=[], emotions=['平穏'],
                    emotion_details=[dict(type='平穏', strength='medium')])
    source = PieceSourceSnapshot('owner', 'record', 'emlis.current_input_bundle.v1',
        memo + '\n\n' + ACTION, saved_original_json=canonical_json_bytes(original))
    return PieceGenerationRequest('piece-offline-candidate', source, source.owner_id,
        source.saved_input_id, source.source_version, tier)


@pytest.mark.parametrize('tier', ['free', 'plus'])
@pytest.mark.parametrize(('written', 'selected', 'tampered', 'sentence_count'), [
    (FOCUS, FOCUS, FOCUS.replace('実際に返ってきました', '実際には返ってきませんでした'), 3),
    ('\n'.join((OTHER_THOUGHTS[0], WRITTEN_CHOICE, OTHER_THOUGHTS[1])), WRITTEN_CHOICE,
     WRITTEN_CHOICE.replace('本を貸した', '本を貸さなかった'), 2),
    (FOCUS + '\n' + WRITTEN_CHOICE, WRITTEN_CHOICE,
     WRITTEN_CHOICE.replace('本を貸した', '本を貸さなかった'), 2),
    ('図書館で『月明かりの庭』を見かけました。\n' + WRITTEN_CHOICE, WRITTEN_CHOICE,
     WRITTEN_CHOICE.replace('本を貸した', '本を貸さなかった'), 2),
    (OTHER_WRITER_QUOTE + '\n' + WRITTEN_CHOICE, WRITTEN_CHOICE,
     WRITTEN_CHOICE.replace('本を貸した', '本を貸さなかった'), 2),
])
def test_long_saved_memo_preserves_source_and_admits_only_the_selected_focus(
        tier, written, selected, tampered, sentence_count):
    request = saved_request(focus=written, tier=tier)
    prepared = prepare_piece_model_request(request, realization_profile=PROFILE)
    meaning, _ = piece_model_source_plan(request, realization_profile=PROFILE)
    full_record = json.loads(request.source.saved_original_json)
    assert prepared.payload()['sources'][0]['original'] == full_record
    assert meaning.envelope.raw_utf8.decode('utf-8') == request.source.original_text
    assert meaning.saved_snapshot == request.source
    start = full_record['memo'].index(selected)
    assert meaning.long_memo_span == (start, start + len(selected))
    with pytest.raises(PieceContractError, match='PIECE_CONTENT_UNAVAILABLE'):
        validate_piece_saved_fields(replace(meaning, long_memo_span=(0, len(selected))))
    for node, evidence in zip(meaning.graph.nodes, meaning.evidence, strict=True):
        assert evidence.field_path == 'memo'
        assert full_record['memo'][evidence.scalar_start:evidence.scalar_end] == node.value
        assert meaning.envelope.raw_utf8[evidence.utf8_start:evidence.utf8_end].decode() == node.value

    wire_json = build_piece_model_messages(prepared, include_authoring_constraints=True,
        source_request=request)[1]['content']
    control = json.loads(wire_json)['control']
    assert control['field_slots']['memo_0']['literal'] == selected
    assert '展示の写真' not in wire_json and '会で頼まれた資料' not in wire_json
    assert all(thought not in wire_json for thought in OTHER_THOUGHTS)
    if selected == WRITTEN_CHOICE:
        assert '自分の次の約束' not in wire_json
        assert '月明かりの庭' not in wire_json and 'ページ数を確かめた' not in wire_json
    assert len(control['content_selection']['field_slots']['memo_0']['selected']) == sentence_count

    def candidate_input(body):
        receipt = receive_piece_model_candidate(prepared,
            raw_output=json.dumps({'field_blocks': {'memo_0': body}}, ensure_ascii=False),
            finish_reason='stop', candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            realization_profile=PROFILE)
        return PieceModelInputV1(prepared, receipt)

    def generate(body):
        return generate_piece_candidate(request.source, authenticated_owner_id='owner', tier=tier,
            model_candidate=candidate_input(body))

    assert generate(selected)['piece_text'] == selected
    with pytest.raises(PieceContractError, match='PIECE_CONTENT_UNAVAILABLE'):
        generate(tampered)

    saved = _saved_original('owner', 'record', full_record, tier)
    handoff = PieceSavedHandoff(saved, 'synthetic-thread', 1, b'{}')
    preview = PiecePreviewService._assemble_original(handoff, dict(requested_format=None,
        visual_selection=dict(theme_id=None, aspect_ratio=None, branding_mode=None)), candidate_input(selected))
    assert asyncio.run(review_prepared_original(preview)) == 'ready'


@pytest.mark.parametrize('focus', [
    FOCUS + '\n私は散歩の時間を大切にしたい。',
    '\n'.join((FOCUS, WRITTEN_CHOICE, SECOND_WRITTEN_CHOICE)),
    '相手が話しました。「\n' + FOCUS + '\n」',
    FOCUS + '確認しました。' * 4,
])
def test_long_saved_memo_does_not_guess_between_or_truncate_focuses(focus):
    with pytest.raises(ValueError, match='piece_model_block_partition'):
        prepare_piece_model_request(saved_request(focus=focus), realization_profile=PROFILE)


@pytest.mark.parametrize('unclear', [
    WRITTEN_CHOICE + '\n' + SECOND_WRITTEN_CHOICE,
    '友人の日記にこうありました。「\n' + WRITTEN_CHOICE + '\n」',
    '友人の日記にこうありました。『\n' + WRITTEN_CHOICE + '\n』',
    '開いたままの引用です。『\n' + WRITTEN_CHOICE,
    '私が今日の記録に残したいのは、　それだったことです。',
    WRITTEN_CHOICE + '日付を確認しました。' * 5,
])
def test_long_saved_memo_requires_one_complete_choice_in_the_writers_own_words(unclear):
    written = '\n'.join((OTHER_THOUGHTS[0], unclear, OTHER_THOUGHTS[1]))
    with pytest.raises(ValueError, match='piece_model_block_partition'):
        prepare_piece_model_request(saved_request(focus=written), realization_profile=PROFILE)
