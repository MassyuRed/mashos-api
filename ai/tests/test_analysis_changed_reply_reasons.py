"""Keep a revised reply separate from both reasons for the final choice."""
import pytest

from test_analysis_ordinary_structures import _choices_for_view, _recorded_pairs, map_projection_for_plan


FILM = (
    ('友人から映画に誘われた。いったん断ったけど、予定が空いたし、久しぶりに会いたかったので', '行くと答えた。'),
    ('友人から映画に誘われた。行くと返事したが、仕事が入ったし、翌朝も早かったので', '断った。'),
)
TRIP = (
    ('同僚から食事に誘われた。行くと返事をしたけど、急用が入ったし、翌朝も早かったので', '断った。'),
    ('親友から旅行に誘われた。次の日の朝が早かったから', '返事を保留した。'),
)
DESK = (
    ('上司に受付を頼まれた。引き受けましたが、後で急用が入ったので', 'お断りしました。'),
    ('上司に受付を頼まれた。最初は断りましたが、その後、手伝いたかったし、先約がなくなったので', '引き受けた。'),
)


@pytest.mark.parametrize('combined', [False, True])
@pytest.mark.parametrize('mode,entries,first,grounds', [
    ('invitation_context', FILM, ('断りました', '行くと返事しました'),
     ('予定が空いたし、久しぶりに会いたかった', '仕事が入ったし、翌朝も早かった')),
    ('invitation_context', TRIP, ('行くと返事をしました', ''),
     ('急用が入ったし、翌朝も早かった', '親友から旅行に誘われた。次の日の朝が早かった')),
    ('request_context', DESK, ('引き受けました', '断りました'),
     ('急用が入った', '手伝いたかったし、先約がなくなった')),
])
def test_revised_replies_keep_their_own_causes(mode, entries, first, grounds, combined):
    notes = tuple(t + '、' + a for t, a in entries) if combined else entries
    saved = _choices_for_view(mode, notes)
    plus, summary = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert all(not node['context'] for node in plus['nodes'])
    for (memo, action), initial, reason, node in zip(entries, first, grounds, premium['nodes'], strict=True):
        assert initial in summary and initial in detail
        assert node['title'] == action[:-1]
        assert node['explanation'] == memo + '、' + action
        assert node['context'] == ['選んだ理由', reason]
    if entries == FILM:
        assert '行くと答えた理由は、予定が空いたことと、久しぶりに会いたかったことです。' in detail
        assert '断った理由は、仕事が入ったことと、翌朝が早いことです。' in detail
        assert '行きました' not in summary + detail
    if entries == TRIP:
        assert '共通する理由は、翌朝が早いことです。' in detail
        assert '最初は行くと返事をしましたが、急用が入ったこともあって、断りました。' in detail
        assert '親友から旅行に誘われたときは、返事を保留しました。' in detail
    if entries == DESK:
        assert 'お断りしたのは、急用が入ったからです。' in detail
        assert '引き受けた理由は、手伝いたかったことと、先約がなくなったことです。' in detail
    assert map_projection_for_plan(saved, 'plus') == (plus, summary)
    saved['nodes'][1]['explanation'] = saved['nodes'][0]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_same_final_reply_and_reasons_keep_the_difference_in_initial_replies():
    notes = tuple(('上司に受付を頼まれた。' + first + 'けど、疲れていたし、予定が入ったので', '断った。')
                  for first in ('一度引き受けた', '返事を保留した'))
    saved = _choices_for_view('request_context', notes)
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert 'どちらも最終的には断りました。' in detail
    assert '一方では引き受けましたが、もう一方では返事を保留しました。' in detail
    assert '共通する理由は、疲れていたことと、予定が入ったことです。' in detail
    assert [n['title'] for n in premium['nodes']] == [
        '最初は引き受けたが、その後断った', '最初は返事を保留したが、その後断った']
    assert all(n['context'] == ['選んだ理由', '疲れていたし、予定が入った'] for n in premium['nodes'])


@pytest.mark.parametrize('change', [
    '行くと返事するつもりだったけど、急用が入ったし、翌朝も早かったので',
    '姉が行くと返事したけど、急用が入ったし、翌朝も早かったので',
    '行くと返事したけど、友人に急用が入ったし、翌朝も早かったので',
    '行くと返事したけど、急用が入ったし、母は疲れていたので',
    '行くと返事したけど、急用が入ったし、翌朝も早いらしいので',
    '行くと返事したけど、急用が入ったし、翌朝は早くなかったので',
    '行くと返事したけど、先約がなくなったし、先約があったので',
    '行くと返事したけど、急用が入ったし、翌朝も早かったし、疲れていたので',
    '行くと返事したけど、急用が入ったし、翌朝も早かった。',
])
def test_change_cannot_come_from_an_intention_or_a_partially_known_reason(change):
    other = ('友人から映画に誘われた。' + change, '断った。')
    assert not _recorded_pairs((FILM[0], other), 'invitation_context')


def test_unrelated_outings_need_a_shared_reason_and_a_duplicate_is_not_a_second_outing():
    assert not _recorded_pairs((FILM[0], TRIP[1]), 'invitation_context')
    assert not _recorded_pairs((FILM[0], FILM[0]), 'invitation_context')


def test_second_cause_after_a_separate_completed_reply_stays_in_the_same_scene():
    (memo, action) = DESK[1]
    earlier = memo.replace('断りましたが、その後', '断りました。その後')
    pair, = _recorded_pairs((DESK[0], (earlier, action)), 'request_context')
    assert '最初は断りましたが、手伝いたかったし、先約がなくなったので、引き受けました。' in pair['visible']['description']
    assert pair['scenes'][1][-1] == earlier + '、' + action


def test_identical_replies_in_different_invitations_preserve_the_event_on_each_branch():
    events = ('同僚から食事に誘われた', '親友から旅行に誘われた')
    notes = tuple((event + '。行くと返事をしたけど、急用が入ったし、翌朝も早かったので', '断った。') for event in events)
    saved = _choices_for_view('invitation_context', notes)
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert [node['title'] for node in premium['nodes']] == [event + 'ときは断った' for event in events]
    assert all(node['context'] == ['選んだ理由', '急用が入ったし、翌朝も早かった'] for node in premium['nodes'])
    assert all(event in detail for event in events) and 'どちらも最終的には断りました。' in detail
