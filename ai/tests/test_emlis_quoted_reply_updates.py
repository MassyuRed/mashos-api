"""Read corrections where they were made, including repeated quoted wording."""
import pytest

import emlis_interpretation_updates as updates

from cocolon_meaning_experience_engine.choice_conflicts import choice_conflicts
from test_emlis_premium_map_request_scope import _ACCEPT, request_map as request_map
from test_emlis_reply_scope import _reused


@pytest.mark.parametrize('correction', [
    '「引き受けた」は誤りです。',
    '『引き受けた』と書いたのは私の思い込みでした。',
    '「引き受けます。」と返事したのは妹です。',
    '「引き受けます」と書いたけど、まだ送信していません。',
    '「引き受けた」ではなく「断った」です。',
])
def test_matching_each_copy_to_its_heading(request_map, correction):
    edit = f'撮影の件です。{correction}\n受付の件です。{correction}'
    for task in ('撮影', '受付'):
        assert choice_conflicts(edit, '引き受けた', target=task)
        assert not choice_conflicts(edit, '断った', target=task)
    assert not choice_conflicts(edit, '引き受けた', target='配達')
    _reused('引き受けた', edit, expected=False)

    receive, _, add_pair, _, _, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT])['text'] == receive(answers=[_ACCEPT])['text']
    assert receive(answers=[edit + correction, _ACCEPT]) is None


@pytest.mark.parametrize('edit', [
    '「撮影」の件です。私は断りました。',
    '『撮影』についてです。返事は保留です。',
    '「撮影」の件ですが、私は引き受けていません。',
    '『撮影』については、「引き受けた」は間違いです。',
    '「撮影」の件です。返事はまだです。「撮影」の件です。私は断りました。',
    '「撮影」の件です。返事はまだです。「受付の件です。返事はまだです。」は文例です。',
])
def test_only_the_label_is_quoted(request_map, edit):
    assert choice_conflicts(edit, '引き受けた', target='撮影')
    _reused('引き受けた', edit, expected=True)
    _reused('引き受けた', edit.replace('撮影', '受付'), expected=False)
    receive, _, add_pair, _, _, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT])['text'] == receive(answers=[_ACCEPT])['text']


@pytest.mark.parametrize('edit', [
    '「引き受けた」ではなく「断った」です。',
    '「私は引き受けました。」は誤りで、「私は断りました。」です。',
    '「引き受けた」ではなく「まだ返事をしていない」です。',
    '「引き受けた」ではなく「妹が引き受けた」です。',
    '「私は引き受けた」ではなく「同僚が引き受けた」でした。',
    '『引き受けた』ではなく『断りました』です。',
    '「引き受けた」ではなく「引き受けませんでした」です。',
    '「引き受けた」ではなく「まだ引き受けていません」です。',
])
def test_correcting_the_reply_prevents_an_old_reason_from_returning(request_map, edit):
    receive, _, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT]) is None
    saved.assert_not_awaited()
    visible.assert_not_awaited()
    _reused('引き受けた', edit, expected=False)
    # A change of participants can itself make two scenes ineligible
    # for reuse. Check the separate decision conflict independently.
    separate = '撮影の件です。' + edit
    assert not updates._conflicting_reply(dict(
        memo_action='藤野さんに受付を頼まれた。私は引き受けた。', memo=separate))
    assert receive(answers=[separate, _ACCEPT])['text'] == receive(answers=[_ACCEPT])['text']


@pytest.mark.parametrize('action,edit', [
    ('引き受けた', '「受付を引き受けた」ではなく「受付を断った」です。'),
    ('引き受けた', '「受付を引き受けた」ではなく「断りました」でした。'),
    ('引き受けた', '「引き受けた」ではなく「私は受付をお断りしました」です。'),
    ('断った', '「受付を断った」ではなく「受付を引き受けた」です。'),
    ('断った', '「私は受付を断りました」は誤りで「母が受付を断った」です。'),
])
def test_explicit_task_and_polarity_survive_a_replacement(action, edit):
    assert choice_conflicts(edit, action, target='受付')
    assert not choice_conflicts(edit, action, target='撮影')
    other = '断った' if action == '引き受けた' else '引き受けた'
    assert not choice_conflicts(edit, other, target='受付')
    _reused(action, edit, expected=False)


@pytest.mark.parametrize('text', [
    '友人から「返事は保留です。返事は保留です。」と聞いた。',
    '先輩が「撮影の件です。『引き受けた』は誤りです。受付の件です。『引き受けた』は誤りです。」と書いていた。',
    '「私は断りました。\n私は断りました。」と同僚が書いていた。',
    '『「引き受けた」ではなく「断った」です。』と書いてあった。',
    '「引き受けた」ではなく「断った」ですか？',
    '「引き受けた」ではなく「断った」と妹が答えた。',
    '「引き受けた」ではなく「引き受けました」です。',
    '「引き受けた」ではなく「断ったかもしれない」です。',
    '「引き受けた」ではなく「断りたかった」です。',
    '「引き受けた」ではなく「妹も引き受けた」です。',
    '「引き受けた」ではなく「妹が断った」です。',
    '「引き受けた」ではなく「私は断らなかった」です。',
    '「母が引き受けた」ではなく「父が引き受けた」です。',
    '「撮影を引き受けた」ではなく「撮影を断った」です。',
    '「引き受けた理由は距離」ではなく「時間」です。',
    '「受付を引き受けた」ではなく「撮影を断った」です。',
    '「まだ返事をしていない」ではなく「引き受けた」です。',
    '「受付の件です。私は断りました。」の例を読んだ。',
    '「受付」の件ですが、私は断りましたか？',
    '「引き受ける」ではなく「断る」です。',
    '「引き受けた」ではなく「断らなかった」です。',
    '「引き受けた」ではなく「断るつもり」です。',
    '「引き受けた」ではなく「返信は保留でした」です。',
    '姉は「引き受けた。私は断りました。私は断りました。',
    '私は断りました。返事は保留です。』',
])
def test_no_conflict_from_other_speakers_unfinished_or_ambiguous_edits(text):
    assert not choice_conflicts(text, '引き受けた', target='受付')


def test_repeated_wording_inside_reported_speech_stays_there():
    edit = '「撮影」の件です。返事はまだです。姉は「受付の件です。返事はまだです。」と話した。'
    assert choice_conflicts(edit, '引き受けた', target='撮影')
    assert not choice_conflicts(edit, '引き受けた', target='受付')
    assert choice_conflicts('「機材の貸し出し」の件ですが、返事は保留です。', '引き受けた', target='機材の貸し出し')
