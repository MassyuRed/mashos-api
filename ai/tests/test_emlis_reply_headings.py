"""A correction is local to the reply it describes, including an unsent one."""
import pytest

from cocolon_meaning_experience_engine.choice_conflicts import choice_conflicts
from test_emlis_premium_map_request_scope import _ACCEPT, request_map as request_map
from test_emlis_reply_scope import _reused


@pytest.mark.parametrize('edit', [
    '受付の件ですが、返事は保留中です。', '受付の件は、私は引き受けていません。',
    '受付については、引き受けたのは別の人です。', '受付の件については、返事は下書きです。',
    '撮影の件ですが、受付は断りました。', '受付については私ではなく妹が返事をしました。',
])
def test_a_heading_can_share_the_sentence_with_the_correction(request_map, edit):
    _reused('引き受けた', edit, expected=False)
    receive, original, add_pair, _, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    original['memo'] = edit.replace('受付', '機材の貸し出し')
    visible.return_value[original['id']].update(original)
    assert receive() is None


@pytest.mark.parametrize('edit', [
    '撮影の件です。私は断りました。補足は以上です。',
    'もう一点あります。撮影についてです。返事はまだ下書きです。',
    '撮影の件です。返事は保留です。配達の件です。私は断りました。',
    '撮影についてです。\n私は断りました。\n配達についてです。返事はまだです。',
])
def test_independent_headings_do_not_cancel_other_replies(request_map, edit):
    assert choice_conflicts(edit, '引き受けた', target='撮影')
    _reused('引き受けた', edit, expected=True)
    receive, _, add_pair, *_ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT])['text'] == receive(answers=[_ACCEPT])['text']


@pytest.mark.parametrize('edit', [
    '撮影の件です。補足です。私は断りました。',
    '撮影の件です。私は断りました。受付の件です。返事はまだです。',
    '撮影の件です。私は断りました。今も返事は保留です。',
    '「撮影の件です。」と書いた。私は断りました。',
    '撮影の件です。\n受付の返事は保留です。補足は以上です。',
    '機材貸出については、私は引き受けていません。',
])
def test_distant_or_quoted_headings_do_not_hide_disputes(edit):
    target = '機材の貸し出し' if '機材' in edit else '受付'
    assert choice_conflicts(edit, '引き受けた', target=target)


@pytest.mark.parametrize('edit', [
    '返信は下書きに保存しただけです。', 'お返事を下書きとして保存しただけ。',
    '返事は書いたけど、まだ送っていません。', '返信を書きましたが、送信していません。',
    '返答を作成しましたが、まだ未送信です。',
    '返事は用意したけれど、まだ出していない。',
])
def test_preparing_a_message_is_not_sending_it(request_map, edit):
    receive, _, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT]) is None
    saved.assert_not_awaited()
    visible.assert_not_awaited()
    for action in ('引き受けた', '断った'):
        _reused(action, edit, expected=False)
        assert choice_conflicts('受付の' + edit, action, target='受付')
        assert not choice_conflicts('配達の' + edit, action, target='受付')


@pytest.mark.parametrize('edit', [
    '姉の返信は下書きに保存しただけです。', '姉の件ですが、返事はまだです。',
    '撮影の件ですが、私は断りました。', '受付の件ですが、妹はまだ返事をしていません。',
    '受付の件ですが、引き受けたのは妹ですか？', '受付については引き受けていないと聞きました。',
    '「受付の件ですが、返事は保留中です」と書いてあった。',
    '返事は下書きに保存しただけではありません。', '返事を書きましたが、もう送りました。',
    '返事は書いたけど、まだ資料を送っていません。', '返信を書きましたが、送信していませんか？',
    '返信を書きましたが、送信していませんでした。今は送りました。',
])
def test_retain_the_writer_the_object_and_the_time(edit):
    assert not choice_conflicts(edit, '引き受けた', target='受付')
