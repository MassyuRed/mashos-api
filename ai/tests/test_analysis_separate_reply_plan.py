"""Long histories can have one explicit reply and a separate reason per request."""
import json

import pytest

from test_analysis_reply_anchors import _prepare, reader
from test_analysis_request_fields import REASONS


@pytest.mark.parametrize('size', [14, 72])
def test_sparse_separate_reasons_reference_both_original_fields_once(size):
    rows = [('庭で月を見た。', '')] * size
    slots = (0, size // 2, size - 1)
    for slot, decision in zip(slots, REASONS, strict=True):
        rows[slot] = decision
    parent = _prepare(rows)
    view = reader.reply_view(parent)
    wire = reader.core.semantic_node_local_v4_wire_messages(view, 'PLAN')
    instruction, data = reader.selection_messages(parent, wire)
    assert data is wire[1]
    prompt = instruction['content']
    assert '依頼や理由の引用を追加しない' in prompt
    assert 'n1からn3までの計3ノード' in prompt
    original = json.loads(parent.material_json)['fields']
    for node, slot in enumerate(slots, start=1):
        pair = {f['field_path']: f for f in original if f['record'] == slot + 1}
        assert (f"n{node}はrecord {slot + 1}です。field {pair['memo_action']['field']}（依頼と返事）と"
                f"field {pair['memo']['field']}（理由）") in prompt
        assert all(x['text'] not in prompt for x in pair.values())


def test_dense_history_keeps_all_fields_and_original_instructions():
    parent = _prepare(REASONS)
    wire = reader.core.semantic_node_local_v4_wire_messages(parent, 'PLAN')
    instruction, data = reader.selection_messages(parent, wire)
    assert '依頼や理由の引用を追加しない' not in instruction['content']
    assert len(json.loads(data['content'])['fields']) == 6


def test_checked_action_is_context_even_when_the_first_field_in_the_wire():
    from test_analysis_recorded_circumstances import CHECKS

    rows = [('庭で月を見た。', '')] * 14
    rows[0], rows[7], rows[13] = CHECKS
    parent = _prepare(rows)
    plan = reader.core.semantic_node_local_v4_wire_messages(reader.reply_view(parent), 'PLAN')
    instruction, data = reader.selection_messages(parent, plan)
    assert data is plan[1]
    assert 'n2はrecord 8です。field 10（確認したこと）とfield 9（依頼と返事）' in instruction['content']
    assert '塗料' not in instruction['content']


@pytest.mark.parametrize('reason,answer', [
    ('土曜日は仕事が早番になったので。', '断った'),
    ('通院の予約をどうしてもずらせなかったから。', '断った'),
    ('今の家では犬を預かれないので。', '断った'),
    ('私も学生時代の写真を集めていたから。', '引き受けた'),
    ('勤務が午前だけになったから。', '引き受けた'),
])
def test_schedule_and_personal_circumstances_are_read_from_their_own_field(reason, answer):
    event = '隣の岡田さんから手伝いを頼まれた。' + answer + '。'
    p = _prepare([REASONS[0], (reason, event)])
    rows = reader.reasoned_replies(p)
    assert len(rows) == 2
    assert rows[1][1]['separate_reason']['quote'] == reason
    assert rows[1][-1] == (answer == '引き受けた')


@pytest.mark.parametrize('reason', [
    '父の勤務が早番になったから。', 'もし仕事が休みになったら。', '仕事が休みになったと聞いたので。',
    '店長の予約を動かせなかったから。', '兄が今の家では動物を飼えないから。', '妹も写真を集めていたから。',
    '近所の人が勤務を変えたので。', '家では姉が犬を飼えないので。', '私も母が写真を探していたから。',
])
def test_schedule_and_location_do_not_identify_the_author_of_another_decision(reason):
    p = _prepare([REASONS[0], (reason, '近所の岡田さんから手伝いを頼まれた。断った。')])
    assert not reader.reasoned_replies(p)
