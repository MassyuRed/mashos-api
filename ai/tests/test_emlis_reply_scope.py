"""A reply is the writer's own completed message about a particular request."""
import pytest

from cocolon_meaning_experience_engine.choice_conflicts import choice_conflicts
import emlis_interpretation_updates as updates
from test_emlis_premium_map_request_scope import _ACCEPT, request_map as request_map


def _reused(action, edit, *, expected):
    entry = dict(memo_action=f'藤野さんに受付を頼まれた。私は{action}。', category=['仕事'])
    changed = dict(entry, memo=edit)
    reason = dict(input_id='old', explanation='会場が駅から近かったからです。')
    objection = dict(reason, disputed=True, explanation=None)
    for old, now in ((entry, changed), (changed, entry)):
        history = [dict(input_id='old', original=old)]
        assert updates.select_explanations(now, history, [reason]) == ([reason] if expected else [])
        assert updates.select_explanations(now, history, [reason, objection]) == [objection]


@pytest.mark.parametrize('edit', [
    '返事はまだ下書きです。', '私は返答を下書きしただけです。', '返信は下書きのままです。',
    'お返事は未送信です。', '返事は今もまだ下書きのまま。', '返信はまだです。', '返事を書いただけです。',
    '私ではなく部長が返事をしました。', '私じゃなくて別の人が答えました。',
])
def test_a_draft_or_someone_elses_reply_cannot_support_a_comparison(request_map, edit):
    receive, original, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT]) is None
    saved.assert_not_awaited()
    visible.assert_not_awaited()
    original['memo'] = edit
    visible.return_value[original['id']].update(original)
    assert receive() is None
    assert receive(answers=[_ACCEPT]) is None
    for action in ('引き受けた', '断った'):
        _reused(action, edit, expected=False)


@pytest.mark.parametrize('edit', [
    '引き受けたのは別の人です。', '引き受けたのは部長でした。', '私ではなく先生が引き受けました。',
])
def test_reattribution_does_not_invalidate_the_other_action(request_map, edit):
    receive, _, add_pair, *_ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    for action, other in (('引き受けた', '断った'), ('断った', '引き受けた')):
        correction = edit if action == '引き受けた' else edit.replace('引き受けた', '断った').replace('引き受けました', '断りました')
        assert choice_conflicts(correction, action, target='受付')
        assert not choice_conflicts(correction, other, target='受付')
        _reused(action, correction, expected=False)
    assert receive(answers=[edit, _ACCEPT]) is None


@pytest.mark.parametrize('edit', [
    '撮影の件です。私は断りました。', '撮影についてです。返事をする予定です。',
    '撮影の件です。引き受けたのは別の人です。', '撮影の件です。返事をしたのは姉です。',
    '撮影の件です。私は引き受けていません。', '撮影の件です。返事はまだ下書きです。',
])
def test_another_request_keeps_a_separate_comparison(request_map, edit):
    assert choice_conflicts(edit, '引き受けた', target='撮影')
    assert not choice_conflicts(edit, '引き受けた', target='受付')
    receive, original, add_pair, _, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    before = receive()['text']
    answered = receive(answers=[_ACCEPT])['text']
    assert receive(answers=[edit, _ACCEPT])['text'] == answered
    original['memo'] = edit
    visible.return_value[original['id']].update(original)
    assert receive()['text'] == before
    assert receive(answers=[_ACCEPT])['text'] == answered


@pytest.mark.parametrize('edit', [
    '撮影の件です。私は断りました。', '撮影の件です。引き受けていません。',
    '撮影についてです。返事をする予定です。',
])
def test_a_decline_on_another_request_does_not_cancel_the_writers_explanation(edit):
    _reused('引き受けた', edit, expected=True)
    _reused('引き受けた', edit.replace('撮影', '受付'), expected=False)


@pytest.mark.parametrize('edit', [
    '撮影の件です。受付は断りました。', '撮影の件です。受付の返事はまだ下書きです。',
    '受付業務の件です。私は断りました。', '私の返事についてです。引き受けたのは別の人です。',
    '先日の件です。返事をしたのは母です。', '上司の件です。私は断りました。',
    '昨日の依頼の件です。引き受けていません。', '先輩の返事についてです。私は断りました。',
    '訂正の件です。私は断りました。', '返事の内容についてです。引き受けたのは別の人です。',
    '連絡の件です。返信は未送信です。', '変更の件です。私は断りました。',
])
def test_an_explicit_object_or_unclear_heading_must_not_hide_a_correction(edit):
    assert choice_conflicts(edit, '引き受けた', target='受付')


@pytest.mark.parametrize('heading', ['機材貸出', '貸出', '機材の貸出'])
def test_short_task_spelling_cannot_hide_a_correction(request_map, heading):
    edit = heading + 'の件です。引き受けたのは別の人です。'
    assert choice_conflicts(edit, '引き受けた', target='機材の貸し出し')
    assert not choice_conflicts(edit, '引き受けた', target='機材の運搬')
    receive, _, add_pair, *_ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT]) is None


@pytest.mark.parametrize('edit', [
    '返信は下書きのままでした。', '返事はまだ下書きですか？', '姉の返事は下書きのままです。',
    '「返答は未送信です」と同僚が言った。', '返事を下書きしただけではありません。',
    '返信は未送信かもしれない。', '演奏会の返信はまだです。', '作文は下書きです。',
    '返事を代わりに先生が送ってくれた。', '別の人も引き受けた。', '部長が断るかは知らない。',
    '返事は下書きでしたが、もう送りました。', '上司からの返信はまだです。',
])
def test_draft_scope_and_speaker_are_not_inferred_from_words(edit):
    for action in ('引き受けた', '断った'):
        assert not choice_conflicts(edit, action, target='受付')
