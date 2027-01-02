"""A request plus the writer's reply may occupy a single sentence."""
import json
import pytest

from test_analysis_composed_requests import _point_at
from test_analysis_request_fields import OWNER, _prepare, read_original_history, reader, service


NOTES = [
    ('台本の端に鉛筆で書いた印、貸してる間に消えたら困るな。', '稽古のあと、杏ちゃんに演劇の台本を貸してって言われたけど、断った。'),
    ('文化祭の舞台で誰かと音を合わせてみたかった。いい機会だ。', '合唱団の森さんに文化祭でピアノに合わせて笛を吹いてくれないかと頼まれて、引き受けた。'),
]
RIDES = [
    ('日曜の朝は私も自分の荷物を駅に運ぶから。', '文香に荷物を車で届けてほしいと頼まれて、いいよと返事した。'),
    ('当日は自分の店で商品を渡す約束があるので。', '拓海から一時間だけ案内を代わってほしいと頼まれたけど、断った。'),
    ('貸衣装を返しに行く途中に駅があるので。', '亜美に余った切符の返却を頼まれ、私が引き受けた。'),
]


@pytest.mark.parametrize('records,cues', [
    (NOTES, ['断った', '引き受けた']),
    (RIDES, ['いいよと返事した', '断った', '私が引き受けた']),
])
def test_answer_points_at_one_whole_source_with_both_fields_preserved(records, cues):
    p = _prepare(records)
    messages = reader.core.semantic_node_local_v4_wire_messages(p, 'PLAN')
    guide, evidence = reader.selection_messages(p, messages)
    assert evidence is messages[1]
    assert all(t not in guide['content'] for pair in records for t in pair)
    assert 'その文全体' in guide['content']
    assert len(json.loads(evidence['content'])['fields']) == len(records) * 2
    request = _point_at(p, [records[0][1].split('、')[-2]] + cues[1:])
    assert not read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=request)
    selected = _point_at(p, cues)
    artifact, _ = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=selected)
    for tier in ('plus', 'premium'):
        graph, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), tier)
        assert [node['explanation'] for node in graph['nodes']] == [v for pair in records for v in pair]
        if records is NOTES:
            assert all(e['label'] == '返事とそのときの思い' for e in graph['edges'])
            assert '理由' not in text and text.count('台本を貸して') == 1
        else:
            assert all(e['label'] == '返事とその理由' for e in graph['edges'])
            assert '拓海から一時間だけ案内を代わってほしいと頼まれたとき\nこの依頼を断っています。' in text


@pytest.mark.parametrize('background', [
    '実際には逆だ、台本を返さないと困る。', '台本の貸し借りは関係なく、雨が降ったら困る。',
    '台本を断るのは母、譜面が消えたら困る。', '台本は余談、風邪を引いたら困る。',
    '台本に関係なく雨が降ったら困る。', '他の台本が消えたら困る。', 'これは友達の視点で台本が消えたら困る。',
    '楽譜が消えたら困る。', '台本を渡すことにまだ迷っている。', '兄も台本が消えたら困るそうだ。',
])
def test_shared_word_does_not_authorize_a_link(background):
    assert not reader.reasoned_replies(_prepare([(background, NOTES[0][1]), NOTES[1]]))


@pytest.mark.parametrize('change', [
    '一時間だけ案内を代わってほしいと頼まれたけど、父が断った。',
    '一時間だけ案内を代わってほしいと頼まれたけど、断ったらしい。',
    '一時間だけ案内を代わってほしいと頼まれたけど、断るつもり。',
    '妹に案内を代わってほしいと頼まれたけど、断った。',
    '一時間だけ案内を代わってほしいと頼まれたけど、断った。やっぱり引き受けた。',
])
def test_sender_cannot_stand_in_for_a_different_respondent(change):
    assert not reader.reasoned_replies(_prepare([RIDES[0], (RIDES[1][0], '拓海から' + change)]))


def test_preparation_is_not_an_answer_or_evidence_that_the_work_is_done():
    record = ('帰りの電車で、先生から新人向けに手順の動画を撮ってほしいと連絡が来た。'
              '私も始めた頃に道具の使い方で困ったから、引き受けた。', '自宅でカメラを置いて、距離を確認した。')
    p = _prepare([NOTES[0], record])
    rows = reader.reasoned_replies(p)
    assert rows[1][1]['action_context'] and rows[1][1]['field_path'] == 'memo'
    invalid = (record[0].replace('引き受けた', '保留した'), record[1])
    assert not reader.reasoned_replies(_prepare([NOTES[0], invalid]))


@pytest.mark.parametrize('when', ['午前中', '来月', '駅前', '休憩中', '開演前'])
def test_a_time_or_place_preceding_a_request_is_not_a_speaker(when):
    row = (RIDES[-1][0], f'{when}に切符の返却を頼まれ、私が引き受けた。')
    p = _prepare([RIDES[0], row])
    selected = _point_at(p, ['いいよと返事した', '私が引き受けた'])
    artifact, _ = read_original_history(p, phase='DIRECT_REPLY_PLAN', selection=selected)
    _, text = service.map_projection_for_plan(artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    assert f'{when}に切符の返却を頼まれたとき' in text
    assert f'{when}からの依頼' not in text
