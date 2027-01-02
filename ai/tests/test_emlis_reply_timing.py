"""A correction belongs to one request and one stage of its reply."""
import pytest

from cocolon_meaning_experience_engine.choice_conflicts import choice_conflicts
import emlis_interpretation_updates as updates
from test_emlis_premium_map_request_scope import _ACCEPT, request_map as request_map


@pytest.mark.parametrize('edit', [
    '受付の返事は今も保留中です。', '受付は現時点でまだ返答をしていません。',
    '受付への回答は、今でも保留しています。', '受付は、今のところ引き受けるか決めていない。',
    '受付の件です。まだ返事をしていません。', '私は今も受付の返事を保留にしています。',
])
def test_a_current_hold_blocks_only_this_request(request_map, edit):
    for action in ('引き受けた', '断った'):
        original = dict(memo_action=f'川上さんに受付を頼まれた。私は{action}。', category=['仕事'])
        note = dict(input_id='prior', explanation='夕方には予定があったからです。')
        dispute = dict(note, explanation=None, disputed=True)
        assert not choice_conflicts(edit, action, target='撮影')
        for field in ('memo', 'memo_action'):
            changed = {field: edit, 'memo_action' if field == 'memo' else 'memo': original['memo_action'],
                       'category': original['category']}
            assert updates._conflicting_reply(changed)
            for now, old in ((changed, original), (original, changed)):
                history = [dict(input_id='prior', original=old)]
                assert updates.select_explanations(now, history, [note]) == []
                assert updates.select_explanations(now, history, [note, dispute]) == [dispute]

    receive, original, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive()
    original['memo'] = edit.replace('受付', '機材の貸し出し')
    visible.return_value[original['id']].update(original)
    assert receive() is None
    assert receive(answers=[_ACCEPT]) is None


@pytest.mark.parametrize('edit', [
    '撮影の件です。まだ返事をしていません。', '配達についてです。返事は保留です。',
    'その時はまだ引き受けていませんでした。今はもう引き受けました。',
    '当時はまだ引き受けていなかった。現在は引き受けた。',
    '姉は今も返事を保留しています。',
    '受付への返事はまだでした。',
])
def test_a_prior_hold_or_another_request_preserves_the_comparison(request_map, edit):
    receive, original, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    expected = receive()['text']
    answered = receive(answers=[_ACCEPT])['text']
    assert receive(answers=[edit, _ACCEPT])['text'] == answered
    original['memo'] = edit
    visible.return_value[original['id']].update(original)
    assert receive()['text'] == expected
    assert receive(answers=[_ACCEPT])['text'] == answered
    assert not updates._conflicting_reply(dict(memo_action='川上さんに受付を頼まれた。私は引き受けた。', memo=edit))


@pytest.mark.parametrize('edit', [
    'あの時は引き受けなかった。今はもう引き受けました。',
    'その時はまだ引き受けていませんでした。今は姉が引き受けました。',
    'その時はまだ引き受けていませんでした。今は撮影を引き受けました。',
    'その時はまだ引き受けていませんでした。今はもう引き受けましたか？',
    '撮影の件です。受付の返事は今も保留です。', '先日の件です。返事は保留中です。',
])
def test_a_different_or_uncertain_completion_does_not_erase_a_denial(edit):
    assert choice_conflicts(edit, '引き受けた', target='受付')


def test_declining_is_also_time_specific():
    edit = 'その時はまだ断っていませんでした。今はもう断りました。'
    assert not choice_conflicts(edit, '断った', target='受付')
    assert choice_conflicts('その時はまだ断っていませんでした。', '断った', target='受付')


@pytest.mark.parametrize('edit', ['「返事は今も保留中です」と言われた。', '返事は今でも保留中ですか？'])
def test_a_quote_or_question_is_not_a_correction(request_map, edit):
    assert not choice_conflicts(edit, '引き受けた', target='受付')
    receive, original, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT])['text'] == receive(answers=[_ACCEPT])['text']
    # The original record must independently pass the source eligibility check.
    original['memo'] = edit
    visible.return_value[original['id']].update(original)
    assert receive() is None


@pytest.mark.parametrize('target,heading', [
    ('受付', '先日について'), ('受付', '昨日の件'), ('受付', '受付の仕事の件'),
    ('機材の貸し出し', '機材の件'),
])
def test_an_abbreviation_or_date_cannot_prove_a_separate_request(target, heading):
    assert choice_conflicts(heading + 'です。返事は保留です。', '引き受けた', target=target)
