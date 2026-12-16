"""An explanation for one reply is not a motive for every similar occasion."""
import pytest

from analysis_cumulative_service import map_projection_for_plan
from test_analysis_ordinary_structures import _choices_for_view, _recorded_pairs


ACCEPT = ('先輩から受付を頼まれた。すぐに引き受けた。', '')
WAIT = ('先輩から受付を頼まれた。新人に考える時間を残したかったので、返事を保留した。', '')
PAUSE = ('上司に休日出勤を頼まれた。後輩が断りやすいように、返事を保留した。', '')


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('notes,reason', [
    ((ACCEPT, WAIT), '新人に考える時間を残すため'),
    ((('上司に休日出勤を頼まれた。すぐに引き受けた。', ''), PAUSE), '後輩が断りやすいようにするため'),
    ((('上司に休日出勤を頼まれた。', 'すぐに引き受けた。'),
      ('上司に休日出勤を頼まれた。自分の予定を確認するために', '返事を保留した。')), '自分の予定を確認するため'),
    ((('母に買い物を頼まれた。すぐに引き受けた。', ''),
      ('父に買い物を頼まれた。妹と相談するために、返事を保留した。', '')), '妹と相談するため'),
])
def test_only_the_explained_reply_gets_a_purpose(notes, reason, reverse):
    pair = notes[::-1] if reverse else notes
    assert not any(row['connection'][1] == '依頼に対する返事の違い'
                   for row in _recorded_pairs(pair, 'reply_purpose'))
    saved = _choices_for_view('reply_difference', pair)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    edge, = plus['edges']
    assert edge['label'] == '依頼に対する返事の違い'
    assert edge['explanation'] in brief and premium['edges'] == plus['edges']
    assert 'すぐに引き受けました。' in brief and '返事を保留しました。' in brief
    assert f'返事を保留したのは、{reason}でした。' in detail and '引き受けたのは' not in detail
    assert all(term not in brief + detail for term in ('後輩が断った', '妹と相談した', '予定を確認した'))
    assert all(not node['context'] for node in plus['nodes'])
    accepted, held = premium['nodes'][::-1] if reverse else premium['nodes']
    assert accepted['context'][0] == '一緒に書いたこと'
    assert held['context'][0] == '行動の目的' and held['context'][1] in held['title']
    assert held['context'][1] not in accepted['title'] + accepted['explanation']
    assert all(n['context'][1] in n['explanation'] for n in premium['nodes'])
    assert map_projection_for_plan(saved, 'plus') == (plus, brief)
    saved['nodes'][0]['explanation'] = saved['nodes'][1]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_two_express_purposes_stay_on_their_own_branches():
    notes = (('同僚から残業を頼まれた。家族との約束を守るために、断った。', ''),
             ('同僚から残業を頼まれた。後輩が断りやすいように、引き受けた。', ''))
    saved = _choices_for_view('reply_difference', notes)
    view, body = map_projection_for_plan(saved, 'premium')
    assert '断ったのは、家族との約束を守るためでした。' in body
    assert '引き受けたのは、後輩が断りやすいようにするためでした。' in body
    assert [(n['title'], n['context']) for n in view['nodes']] == [
        ('断った', ['行動の目的', '家族との約束を守るために']),
        ('引き受けた', ['行動の目的', '後輩が断りやすいように']),
    ]


def test_keep_a_supported_shared_purpose_ahead_of_a_partial_explanation():
    second = ('先輩から受付を頼まれた。新人に考える時間を残したくて、断った。', '')
    pair, = _recorded_pairs((ACCEPT, WAIT, second), 'reply_difference')
    assert pair['connection'][1] == '返事に共通する目的'
    assert 'すぐに引き受け' not in pair['visible']['description']


@pytest.mark.parametrize('other', [
    '先輩から受付を頼まれた。返事を保留した。',
    '先輩から受付を頼まれた。返事を一度保留しました。',
    '先輩から受付を頼まれた。新人が引き受けた。',
    '先輩から受付を頼まれた。手伝おうと思った。',
    '先輩から受付を頼まれた。引き受けたらしい。',
    '先輩から受付を頼まれた。引き受けたと聞いた。',
    '先輩から受付を頼まれた。別の当番を引き受けた。',
    '先輩から受付を頼まれた。引き受けたかった。',
    '先輩から受付を頼まれた。引き受けた。訂正します。',
    '先輩から受付を頼まれた。新人が家族に相談するために、断った。',
    '先輩から受付を頼まれた。自分の都合を確認するために、同僚が断った。',
    '先輩から受付を頼まれた。家族と相談するために、断ろうとした。',
    '先輩から受付を頼まれた。自分の予定を確認するために、引き受けたらよかった。',
    '先輩から発表を頼まれた。すぐに引き受けた。',
    '先輩から受付を頼まれた。もし断ったらどうなっただろう。',
    '先輩から受付を頼まれた。「断った」と聞いた。',
])
def test_no_comparison_from_the_same_reply_another_actor_or_a_different_task(other):
    entries = _recorded_pairs((WAIT, (other, '')), 'reply_difference')
    assert not any(entry['connection'][1] == '依頼に対する返事の違い' for entry in entries)
