"""Conflicting speaker and action evidence in the memo or in earlier answers."""
import pytest

import emlis_watashi_map_context as context
import emlis_interpretation_updates as updates
from test_emlis_premium_map_request_scope import _ACCEPT, request_map  # noqa: F401


@pytest.mark.parametrize('denial', [
    '買ったのは私ではありませんでした。', '私は買っていませんでした。',
    '私は買わなかったんです。', '私が買ったわけではありません。',
    '買ったのは父でした。', '私は買っていないです。', '買わなかったのです。',
])
def test_denials_in_either_source(denial):
    end = '予算があったので、私は机を買いました。'
    row = dict(memo_action='私は机を買った。')
    assert context._answered_choice(row, [denial, end]) is None
    assert context._answered_choice(dict(row, memo=denial), [end]) is None
    assert context._answered_choice(row, ['椅子を買っていませんでした。', end])


@pytest.mark.parametrize('memo,match', [
    ('引き受けたのは兄です。', False), ('私は引き受けていません。', False),
    ('機材の貸し出しを引き受けたのは私じゃなかった。', False),
    ('私は断りました。', False), ('機材の運搬を引き受けたのは兄です。', True),
])
def test_both_fields_must_support_comparison(request_map, memo, match):
    receive, original, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    original['memo'] = memo
    visible.return_value[original['id']].update(original)
    assert bool(receive()) == match
    assert bool(receive(answers=[_ACCEPT])) == match


@pytest.mark.parametrize('memo,match', [
    ('私は断りました。', False), ('私は引き受けていません。', False),
    ('引き受けたのは私ではありませんでした。', False), ('受付を引き受けたのは兄です。', False),
    ('', True),
])
def test_history_does_not_restore_a_disputed_decision(memo, match):
    original = dict(memo_action='佐々木さんに受付を頼まれた。私は引き受けた。', category=['仕事'])
    note = dict(input_id='prior', explanation='会場が近かったからです。')
    for prior, current in ((original, dict(original, memo=memo)), (dict(original, memo=memo), original)):
        history = [dict(original=prior, input_id='prior')]
        assert bool(updates.select_explanations(current, history, [note])) == match
        dispute = dict(note, disputed=True, explanation=None)
        assert updates.select_explanations(current, history, [note, dispute]) == [dispute]


@pytest.mark.parametrize('memo', ['「私は断りました」と姉は言った。', '私は断りましたか？'])
def test_quote_and_question_are_not_new_decisions(memo):
    from cocolon_meaning_experience_engine.choice_conflicts import choice_conflicts
    assert not choice_conflicts(memo, '引き受けた')
