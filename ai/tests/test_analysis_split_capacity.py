"""A capacity recorded next to an action is not necessarily its cause."""
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from test_analysis_consultation_turns import _save
from test_analysis_ordinary_structures import _recorded_pairs


@pytest.mark.parametrize('records', [
    (('時間に余裕があった。', '歩いて帰った。'), ('時間が足りなかった。', 'バスで帰った。')),
    (('時間に余裕がありました。', '自転車で帰りました。'), ('時間がありませんでした。', '電車で帰りました。')),
    (('体力が残っていたので', '歩いて帰った。'), ('体力が残っていなかったので', 'タクシーで帰った。')),
    (('気力が残っていました。', '公園まで歩きました。'), ('気力が残っていませんでした。', '部屋で休みました。')),
    (('時間に余裕があった。', '徒歩で帰った。'), ('時間がなかった。', '自転車で帰った。')),
    (('時間に余裕があった。', '夕食を作った。'), ('時間が足りなかった。', 'お弁当を買った。')),
    (('体力が残っていた', '公園まで歩いた。'), ('体力が残っていなかった', '部屋で休んだ。')),
    (('気力に余裕があった。', '散歩に出かけた。'), ('気力がもう残っていなかった。', '家で休んだ。')),
    (('時間に余裕があった。', 'スーパーで食材を買った。'), ('時間がなかった。', 'ネットで食材を注文した。')),
    (('時間があったので', '家で夕食を作った。'), ('時間がなかったので', 'コンビニでお弁当を買って帰った。')),
    (('体力に余裕があったので', '近所を散歩した。'), ('体力が残っていなかったので', '自宅で横になった。')),
])
def test_split_pair_survives_reopening_in_both_plans(records):
    saved = _save(records, reading='daily_reasons' if records[0][0].endswith('ので') else 'daily_context')
    causal = records[0][0].endswith('ので')
    for plan in ('plus', 'premium'):
        graph, text = map_projection_for_plan(saved, plan)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), plan) == (graph, text)
        assert len(graph['edges']) == 1
        assert len(graph['nodes']) == 2
        for (memo, action), node in zip(records, graph['nodes'], strict=True):
            ground = memo.removesuffix('。').removesuffix('ので')
            # The Premium comparison uses the plain form before 記録.
            # The graph explanation still contains the original polite form.
            plain = {'自転車で帰りました。': '自転車で帰った', '電車で帰りました。': '電車で帰った',
                     '公園まで歩きました。': '公園まで歩いた', '部屋で休みました。': '部屋で休んだ'}
            if plan == 'premium' and action in plain:
                assert node['title'] == plain[action]
                assert f'{plain[action]}記録には「{ground}」とあります。' in text
            else:
                assert ground in text and action.removesuffix('。') in text
            assert node['explanation'] == memo.removesuffix('。') + ('、' if causal else '。') + action
            assert 'ました理由' not in node['title']
            if plan == 'premium':
                assert node['context'] == ['選んだ理由' if causal else '一緒に書いたこと', ground]
        if not causal:
            surface = text + json.dumps(graph, ensure_ascii=False)
            assert all(word not in surface for word in ('理由', 'ので', 'からです', 'そのため'))


@pytest.mark.parametrize('other', [
    ('時間が足りなかった。', '弟がお弁当を買った。'),
    ('時間が足りなかった。', 'お弁当を買う予定だった。'),
    ('時間が足りなかった。', 'お弁当を買いたかった。'),
    ('時間が足りなかった。', 'お弁当は買っていない。'),
    ('時間が足りなかった。', 'お弁当を買ったらしい。'),
    ('時間が足りなかった。', 'お弁当を買った。訂正、買わなかった。'),
    ('弟は時間が足りなかった。', 'お弁当を買った。'),
    ('時間が足りなかったかもしれない。', 'お弁当を買った。'),
    ('体力が残っていなかった。', 'お弁当を買った。'),
    ('時間があった。', 'お弁当を買った。'),
    ('時間がなかった。', '駅まで歩いた。'),
    ('時間がなかった。', '夕食を作った。'),
])
def test_no_split_pair_from_another_subject_unfinished_action_or_different_resource(other):
    assert not _recorded_pairs([('時間に余裕があった。', '夕食を作った。'), other], 'daily_context')


def test_no_split_pair_from_distinct_purchases_or_conflicting_examples():
    shop = ('時間があった。', 'スーパーで食材を買った。')
    remote = ('時間がなかった。', 'ネットで食材を注文した。')
    assert not _recorded_pairs([shop, ('時間がなかった。', 'ネットで洗剤を注文した。')], 'daily_context')
    assert not _recorded_pairs([shop, remote, ('時間に余裕があった。', 'ネットで食材を注文した。')], 'daily_context')


@pytest.mark.parametrize('action', [
    '弟が歩いて帰った。', '歩いて帰りたかった。', '徒歩で帰る予定だった。', '歩いて帰ったらしい。',
    '歩いて帰った。訂正、バスで帰った。', '自転車で行った。', '自転車で帰っていない。',
])
def test_homeward_mode_requires_my_completed_return_trip(action):
    assert not _recorded_pairs([('時間がありました。', action),
                                ('時間が足りませんでした。', '電車で帰りました。')], 'daily_context')
