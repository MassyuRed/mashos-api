"""Keep a shared schedule distinct from the actual words and choices in each scene."""
import pytest

from test_analysis_ordinary_structures import _choices_for_view, _recorded_pairs, map_projection_for_plan


COMMITMENT = (
    ('友人から美術館に誘われた。行きたかったけど、先約があったので', '断った。'),
    ('同僚から昼食に誘われた。先に予定が入っていたから', '返事を保留した。'),
)
MORNING = (
    ('友達から夕食に誘われた。翌朝が早いので', '断った。'),
    ('同僚から映画に誘われた。見たかったけど、次の日は朝が早かったので', '返事を保留した。'),
)
SETTINGS = (
    ('仕事では、上司から会議の進行を頼まれた。先約があったから', '断った。'),
    ('私生活では、友達に引っ越しの手伝いを頼まれた。前から予定が入っていたので', '返事を保留した。'),
)
REPEATED = (
    ('友人からランチに誘われた。翌朝が早かったので', '断った。'),
    ('親友から旅行に誘われた。次の日の朝が早かったから', '断った。'),
)
WISHES = (
    ('同僚から夕食に誘われた。行きたかったけど、先約があったので', '返事を保留した。'),
    ('親友から映画に誘われた。見たかったけど、先に約束があったので', '行かないと伝えた。'),
)


@pytest.mark.parametrize('mode,notes,shared', [
    ('invitation_context', COMMITMENT, '先に入っていた予定'),
    ('invitation_context', MORNING, '翌朝が早いこと'),
    ('request_context', SETTINGS, '先に入っていた予定'),
    ('invitation_context', REPEATED, '翌朝が早いこと'),
    ('invitation_context', WISHES, '先に入っていた予定'),
])
def test_schedule_paraphrases_keep_the_two_distinct_reasons(mode, notes, shared):
    saved = _choices_for_view(mode, notes)
    plus, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert plus['edges'] == premium['edges'] and len(plus['edges']) == 1
    assert all(not n['context'] for n in plus['nodes'])
    assert shared in detail and '違います' not in detail
    if notes == REPEATED:
        assert '友人からランチに誘われたときも、親友から旅行に誘われたときも、翌朝が早いことを理由に断りました。' in detail
    for (thought, action), node in zip(notes, premium['nodes'], strict=True):
        event, situation = thought.split('。')
        assert event in text and event in detail
        desire, _, reason = situation.rpartition('けど、')
        assert desire in text and desire in detail and reason in text
        assert 'どちらの記録でも「' + reason[:-2] + '」' not in detail
        assert node['title'] == action[:-1]
        assert node['context'] == ['選んだ理由', thought[:-2]]
        assert node['explanation'] == thought + '、' + action
    assert not any(word in text + detail for word in ('必ず', 'いつも', '参加しました', '起きました', '同じ予定'))
    assert map_projection_for_plan(saved, 'plus') == (plus, text)
    saved['nodes'][1]['explanation'] = saved['nodes'][0]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('first,reason', [
    (COMMITMENT[0], '予定があったので'),
    (COMMITMENT[0], '先に予定が入っていなかったので'),
    (COMMITMENT[0], '先に予定が入っていたかもしれないので'),
    (COMMITMENT[0], '姉に先に予定が入っていたので'),
    (COMMITMENT[0], '先に予定が入っていたけど、行きたかったので'),
    (COMMITMENT[0], '先に予定が入っていた。'),
    (MORNING[0], '今朝が早かったので'),
    (MORNING[0], '朝が早かったので'),
    (MORNING[0], '次の日は朝が早くなかったので'),
    (MORNING[0], '次の日は朝が早かったかもしれないから'),
    (MORNING[0], '次の日は仕事が早かったので'),
    (MORNING[0], '母は次の日の朝が早かったので'),
    (MORNING[0], '先に予定が入っていたので'),
])
def test_schedule_requires_a_shared_time_and_causal_first_person_statement(first, reason):
    second = ('同僚から映画に誘われた。' + reason, '返事を保留した。')
    assert not _recorded_pairs((first, second), 'invitation_context')


def test_rewording_alone_is_not_a_change_of_mind():
    notes = (
        ('友人から映画に誘われた。先約があったので', '断った。'),
        ('友人から映画に誘われた。先に予定が入っていたので', '断った。'),
    )
    saved = _choices_for_view('invitation_context', notes)
    _, text = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert '一方' not in text + detail and '違います' not in detail
    assert '先約があった' in text and '先に予定が入っていた' in text
    assert 'どちらも先に入っていた予定を理由に断りました。' in detail
    assert [n['context'] for n in premium['nodes']] == [
        ['選んだ理由', '先約があった'], ['選んだ理由', '先に予定が入っていた'],
    ]
