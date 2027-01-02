"""An earlier answer can disown a reported reply without reversing it."""
import pytest

from cocolon_meaning_experience_engine.choice_conflicts import choice_conflicts
from test_emlis_premium_map_request_scope import _ACCEPT, request_map as request_map
from test_emlis_reply_scope import _reused


@pytest.mark.parametrize('edit', [
    '引き受けたというのは、あくまで予想です。', '引き受けたと書いたのは推測です。',
    '引き受けたというのは私の思い込みでした。', '引き受けたというのは訂正します。',
    '「引き受けた」は間違いです。', '『引き受けました』と書いたのは誤りでした。',
    '「引き受けます」と返事したのは姉です。', '引き受けますと答えたのは妹です。',
    '「引き受けます」と書いたけど、まだ送信していません。',
    '『引き受けます』と下書きに保存しただけです。',
])
def test_only_the_named_reply_is_disputed_in_an_earlier_answer(request_map, edit):
    receive, original, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT]) is None
    saved.assert_not_awaited()
    visible.assert_not_awaited()
    original['memo'] = edit
    visible.return_value[original['id']].update(original)
    assert receive() is None
    for action, other in (('引き受けた', '断った'), ('断った', '引き受けた')):
        correction = edit if action == '引き受けた' else edit.replace('引き受けた', '断った').replace('引き受けま', '断りま')
        assert choice_conflicts(correction, action, target='受付')
        assert not choice_conflicts(correction, other, target='受付')
        assert not choice_conflicts('配達の件です。' + correction, action, target='受付')
        _reused(action, correction, expected=False)


@pytest.mark.parametrize('edit', [
    '受付の件です。返事はまだです。撮影の件です。返事はまだです。',
    '撮影の件です。私は断りました。受付の件です。私は断りました。',
    '撮影についてです。\n返事は保留です。\n受付の件です。\n返事は保留です。',
    '撮影の件です。引き受けたのは妹です。受付の件です。引き受けたのは妹です。',
])
def test_equal_wording_does_not_erase_the_second_correction(request_map, edit):
    for task in ('受付', '撮影'):
        assert choice_conflicts(edit, '引き受けた', target=task)
    assert not choice_conflicts(edit, '引き受けた', target='配達')
    _reused('引き受けた', edit, expected=False)
    receive, original, add_pair, _, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT])['text'] == receive(answers=[_ACCEPT])['text']
    original['memo'] = edit.replace('受付', '機材の貸し出し')
    visible.return_value[original['id']].update(original)
    assert receive() is None


@pytest.mark.parametrize('edit', [
    '引き受けたのは間違いでした。', '引き受けたのは予想外でした。',
    '引き受けたというのは予想ではありません。', '引き受けた理由は私の予想です。',
    '雨になると予想したので、引き受けました。', '「引き受けた」と聞いたのは妹です。',
    '「引き受けます」と答えたのは姉ですか？', '「引き受けます」と答えたのは妹のはずです。',
    '「引き受けます」と返事したのは姉ではなく私です。', '「引き受けます」と書いたけれど、まだ資料を送っていない。',
    '「引き受けた」は間違いだと聞きました。', '「引き受けます」と書いて、もう送信しました。',
    '「撮影を引き受けた」は誤りです。', '「引き受けたのは姉です。引き受けたのは姉です」と言った。',
    '「父が引き受けた」は間違いです。', '「引き受けます」と返事したのは私でした。',
])
def test_do_not_confuse_a_correction_with_guesses_about_reasons_or_regret(request_map, edit):
    assert not choice_conflicts(edit, '引き受けた', target='受付')
    receive, _, add_pair, *_ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT])['text'] == receive(answers=[_ACCEPT])['text']


@pytest.mark.parametrize('edit', [
    '「私は受付を引き受けた」という記録は違います。', '「受付を引き受けました」は間違いです。',
    '『受付を引き受けた』と書いたのは推測です。', '「受付を引き受けます」と答えたのは友達です。',
])
def test_a_quoted_task_and_reply_apply_only_to_that_task(edit):
    assert choice_conflicts(edit, '引き受けた', target='受付')
    assert not choice_conflicts(edit, '引き受けた', target='撮影')
    assert not choice_conflicts(edit, '断った', target='受付')


def test_full_withdrawal_of_a_guess_can_restore_the_comparison(request_map):
    receive, _, add_pair, *_ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    guess = '引き受けたというのは予想です'
    assert receive(answers=[guess, '「断ったというのは予想です」は誤りです。', _ACCEPT]) is None
    assert receive(answers=[guess, f'「{guess}」は誤りです。', _ACCEPT])['text'] == receive(answers=[_ACCEPT])['text']
