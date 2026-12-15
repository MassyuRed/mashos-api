"""An explicit second reason belongs to its own reply, not necessarily both."""
import pytest

from test_analysis_ordinary_structures import _choices_for_view, _recorded_pairs, map_projection_for_plan


FILM = (
    ('友人から映画に誘われた。見たかったけど、先約があったし、翌朝が早かったので', '断った。'),
    ('同僚から夕食に誘われた。先に予定が入っていたから', '返事を保留した。'),
)
MORNING = (
    ('友達から夕食に誘われた。疲れていたし、翌朝が早いので', '断った。'),
    ('同僚から映画に誘われた。見たかったけど、次の日は朝が早かったので', '返事を保留した。'),
)
TWO_WISHES = (
    ('同僚から夕食に誘われた。行きたかったけど、先約があったし、疲れていたので', '返事を保留した。'),
    ('親友から映画に誘われた。見たかったけど、先に約束があったし、翌朝も早かったので', '行かないと伝えた。'),
)
BOTH = (
    ('友人からランチに誘われた。先約があったし、翌朝が早かったので', '断った。'),
    ('親友から旅行に誘われた。次の日の朝が早かったし、先に予定が入っていたから', '断った。'),
)
REQUESTS = (
    ('仕事では、上司から会議の進行を頼まれた。翌朝が早いし、先約があったから', '断った。'),
    ('私生活では、友達に引っ越しの手伝いを頼まれた。前から予定が入っていたので', '返事を保留した。'),
)


@pytest.mark.parametrize('mode,notes,common,branches', [
    ('invitation_context', FILM, '先に入っていた予定',
     ('見たかったけれど、翌朝が早いこともあって、断りました。', '返事を保留しました。')),
    ('invitation_context', MORNING, '翌朝が早いこと',
     ('疲れていたこともあって、断りました。', '見たかったけれど、返事を保留しました。')),
    ('invitation_context', TWO_WISHES, '先に入っていた予定',
     ('行きたかったけれど、疲れていたこともあって、返事を保留しました。', '見たかったけれど、翌朝が早いこともあって、行かないと伝えました。')),
    ('request_context', REQUESTS, '先に入っていた予定',
     ('翌朝が早いこともあって、断りました。', '返事を保留しました。')),
])
def test_shared_reason_preserves_both_individual_choices(mode, notes, common, branches):
    saved = _choices_for_view(mode, notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert all(not n['context'] for n in plus['nodes'])
    assert f'二つの記録に共通する理由は、{common}です。' in detail
    for (memo, action), node, branch in zip(notes, premium['nodes'], branches, strict=True):
        event, situation = memo.split('。')
        assert event in text and situation.replace('けど、', 'けれど、') in text
        assert event + ('とき、' if 'では' in event else 'ときは、') + branch in detail
        assert node['title'] == action[:-1] and node['explanation'] == memo + '、' + action
        assert node['context'] == ['選んだ理由', memo[:-2]]
    assert not any(word in detail + text for word in ('いつも', '必ず', '行きませんでした', '参加しました'))
    assert map_projection_for_plan(saved, 'plus') == (plus, text)
    saved['nodes'][1]['explanation'] = saved['nodes'][0]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


def test_two_reworded_reasons_in_reverse_order_do_not_mean_two_different_decisions():
    saved = _choices_for_view('invitation_context', BOTH)
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '共通する理由は、先に入っていた予定と、翌朝が早いことです。' in detail
    assert '友人からランチに誘われたときも、親友から旅行に誘われたときも、断りました。' in detail
    assert len(premium['edges']) == 1 and '違います' not in detail
    assert [node['context'] for node in premium['nodes']] == [['選んだ理由', memo[:-2]] for memo, _ in BOTH]


@pytest.mark.parametrize('phrase', [
    '先約がなかったし、翌朝が早かったので',
    '先約があったし、翌朝は早くなかったので',
    '先約があったし、翌朝が早いかもしれないので',
    '先約があるらしいし、翌朝が早いので',
    '姉は先約があったし、翌朝が早いので',
    '先約があったし、友人は疲れていたから',
    '先約があったし、次の日は仕事が早かったので',
    '先約があったし、翌朝が早かったけど、見たかったので',
    '先約があったけど、疲れていたし、翌朝が早かったので',
    '先約があったし、翌朝が早かった。',
    '先約があったし、翌朝が早かったし、疲れていたので',
    '疲れていたし、翌朝が早かったので',
])
def test_shared_fragment_cannot_replace_a_complete_personal_reason(phrase):
    first = ('友人から映画に誘われた。' + phrase, '断った。')
    assert not _recorded_pairs((first, FILM[1]), 'invitation_context')


@pytest.mark.parametrize('second,reply', [
    ('行きたかったけど、', '断った。'),
    ('見たかったけど、', 'その場で断った。'),
])
def test_repeated_decision_retains_a_distinct_wish_or_qualification(second, reply):
    notes = (FILM[0], ('友人から映画に誘われた。' + second + '先約があったし、翌朝が早かったので', reply))
    saved = _choices_for_view('invitation_context', notes)
    plus, summary = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert len(plus['edges']) == 1 and plus['edges'] == premium['edges']
    assert '見たかったけれど、断りました。' in detail
    assert second[:-3] in summary and second[:-3] in detail
    if reply.startswith('その場で'):
        assert 'その場で断りました。' in detail and 'その場で断りました。' in summary
    for node, (memo, action) in zip(premium['nodes'], notes, strict=True):
        assert node['context'] == ['選んだ理由', memo[:-2]]
        assert node['title'] == action[:-1] and node['explanation'] == memo + '、' + action


def test_an_earlier_reply_is_not_a_wish_or_part_of_a_compound_reason():
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_choice_evidence import _request_reply
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import _request_comparison

    event = '上司から休日出勤を頼まれた。'
    earlier = event + '一度引き受けたけど、予定が入ったので'
    joint = event + '先約があったし、翌朝が早かったので'
    changed = _request_reply(earlier, '断った')
    assert changed.earlier == '引き受けた' and not changed.grounds
    assert not _request_comparison(['断った', '断った'], [earlier, joint])
    assert not _request_reply(event + '一度引き受けたけど、先約があったし、翌朝が早かったので', '断った')
