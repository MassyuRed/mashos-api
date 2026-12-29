"""The person asking, the decision and its reason all belong to that occasion."""
import json

import pytest

from test_analysis_request_priorities import _save, map_projection_for_plan, motives


PAIRS = [
    ('部長から休日出勤を頼まれた。自分の担当だったので引き受けた。',
     '同僚から休日出勤を頼まれた。自分の担当ではなかったので断った。'),
    ('上司から休日出勤を頼まれた。自分の担当だったので引き受けた。',
     '店長から休日出勤を頼まれた。子どもと過ごす時間を大切にしたかったので断った。'),
    ('先輩から司会を頼まれた。自分の経験を積みたかったので引き受けた。',
     '友人から司会を頼まれた。後輩に経験を積んでほしかったので断った。'),
    ('上司から休日出勤を頼まれた。家族との約束を守りたかったので断った。',
     '同僚から休日出勤を頼まれた。家族との約束を守りたかったので断った。'),
    ('同僚から休日出勤を頼まれた。家族との約束を守りたかったので断った。',
     '同僚から休日出勤を頼まれた。休む時間を確保したかったので断った。'),
    ('上司から休日出勤を頼まれた。予定がなかったので引き受けた。',
     '店長から休日出勤を頼まれた。予定があったので断った。'),
    ('上司から休日出勤を頼まれた。後輩が休めるように引き受けた。',
     '先輩から休日出勤を頼まれた。後輩が断れるように断った。'),
]


@pytest.mark.parametrize('pair', PAIRS)
def test_reopen_each_reason_in_the_setting_where_it_was_given(pair, monkeypatch):
    entries = [(memo, '', ['趣味' if '友人' in memo else '仕事']) for memo in pair]
    saved = _save(monkeypatch, entries)
    plus, brief = map_projection_for_plan(json.loads(json.dumps(saved)), 'plus')
    premium, detail = map_projection_for_plan(json.loads(json.dumps(saved)), 'premium')
    assert brief != detail
    assert plus['edges'] == premium['edges'] and len(plus['edges']) == 1
    for graph, body in ((plus, brief), (premium, detail)):
        assert graph['overview']['summary'] == body
        assert '出勤しました' not in body and '後輩が休めました' not in body
        for (text, _, cats), node in zip(entries, graph['nodes'], strict=True):
            choice = motives._situated(text)
            peer = text.split('から')[0]
            assert node['explanation'] == text
            assert choice.reason in node['title'] and choice.reason in node['summary']
            assert choice.forms[0] in node['title']
            assert peer in body and choice.reason in body and cats[0] in body
            if pair[0].split('から')[0] != pair[1].split('から')[0]:
                assert peer in node['title']
            if graph is premium:
                assert node['context'][1] == choice.reason
            else:
                assert not node['context']
        if '経験を積みたかった' in brief:
            assert graph['nodes'][0]['title'].startswith('仕事では、')
            assert graph['nodes'][1]['title'].startswith('趣味では、')
    if '自分の担当ではなかった' in brief:
        assert '自分の担当かどうか' in detail
    if '自分の経験' in brief:
        assert '誰が経験を積むか' in detail


@pytest.mark.parametrize('other', [
    '同僚から司会を頼まれた。自分の担当だったので引き受けた。',
    '休日出勤を頼まれた。予定があったので断った。',
    '同僚から休日出勤を頼まれた。予定があったので姉は断った。',
    '同僚から休日出勤を頼まれた。予定があったので断りたかった。',
    '同僚から休日出勤を頼まれた。予定があったので断ったらしい。',
    '同僚から休日出勤を頼まれた。予定があったので断った。その後引き受けた。',
    '同僚から休日出勤を頼まれた。予定があったので別の仕事を断った。',
    '同僚から休日出勤を頼まれた。家族との約束を守りたかったので断ったと聞いた。',
])
def test_do_not_assume_the_request_or_move_an_explanation(other):
    assert not motives.comparison([PAIRS[0][0], other], categories=[['仕事'], ['趣味']])


def test_existing_accepted_pair_keeps_its_verified_detail_when_new_comparisons_overlap(monkeypatch):
    entries = [('同僚から休日出勤を頼まれた。' + reason + 'ので引き受けた。', '', ['仕事'])
               for reason in ('生活費を稼ぎたかった', '自分の時間を確保したかった')]
    with monkeypatch.context() as previous:
        # Before the additional reasons, these were two ordinary acceptances.
        previous.setattr(motives, '_situated', lambda text: None)
        saved = _save(previous, entries)
        assert saved['edges'][0]['label'] == motives.ACCEPTANCE_EDGE
        expected, detail = map_projection_for_plan(json.loads(json.dumps(saved)), 'premium')
    assert motives.comparison([row[0] for row in entries])['edge'] == motives.DECISION_EDGE
    assert all(n['context'] for n in expected['nodes'])
    assert map_projection_for_plan(saved, 'premium') == (expected, detail)
