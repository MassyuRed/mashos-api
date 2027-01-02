"""A disavowed action must not borrow an old reason or a saved comparison."""

import pytest

from cocolon_meaning_experience_engine.choice_conflicts import choice_conflicts
import emlis_interpretation_updates as updates
import emlis_watashi_map_context as context
from test_emlis_premium_map_request_scope import _ACCEPT, request_map as request_map


@pytest.mark.parametrize('edit', [
    '私は引き受けてはいません。', '受付を引き受けてはいないです。',
    '今回、私は引き受けてはいなかった。', '引き受けてはいませんでした。',
    '私は引き受けはしなかった。', '受付は引き受けはしませんでした。',
])
def test_only_the_dispute_survives_in_both_directions(edit):
    original = dict(memo_action='佐々木さんに受付を頼まれた。私は引き受けた。', category=['仕事'])
    edited = dict(original, memo=edit)
    row = dict(input_id='prior', id='note', revision=3, explanation='会場が近かったからです。')
    assert updates.select_explanations(original, [dict(input_id='prior', original=original)], [row]) == [row]
    for prior, current in ((original, edited), (edited, original)):
        history = [dict(input_id='prior', original=prior)]
        assert updates.select_explanations(current, history, [row]) == []
        objection = dict(row, explanation=None, disputed=True)
        assert updates.select_explanations(current, history, [row, objection]) == [objection]


@pytest.mark.parametrize('edit', [
    '私は引き受けてはいない。', '引き受けはしませんでした。',
    '私ではなく、姉が引き受けました。', 'わたしじゃなくて父が引き受けた。',
    '実際に引き受けたのは私の姉でした。', '引き受けたのは弟の方です。',
    '訂正、引き受けたのは友達です。',
])
def test_actor_and_contrastive_denials_block_a_later_map_comparison(request_map, edit):
    receive, original, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT]) is None
    original['memo'] = edit
    visible.return_value[original['id']].update(original)
    assert receive() is None
    assert receive(answers=[_ACCEPT]) is None


@pytest.mark.parametrize('edit', [
    '引き受けたのは姉ではなく私です。', '引き受けたのは姉の方ですか？',
    '「引き受けたのは私の姉です」と後輩が言った。', '姉も引き受けた。',
    '私ではなく姉が断った。', '展示を引き受けてはいません。',
    '引き受けてはいないかもしれない。', '引き受けたのは私の方です。',
    '私じゃなく姉が引き受けたら楽だった。', '引き受けてはいけません。',
])
def test_no_conflict_with_a_separate_task_or_non_assertion(edit):
    assert not choice_conflicts(edit, '引き受けた', target='受付')


@pytest.mark.parametrize('action, denial', [
    ('断った', '断ってはいません。'), ('買った', '買ってはいないんです。'),
    ('選んだ', '選んではいませんでした。'), ('見送った', '見送りはしなかった。'),
])
def test_negative_forms_cannot_supply_the_opposite_decision(action, denial):
    assert choice_conflicts(denial, action)


def test_existing_comparison_still_respects_an_explicit_withdrawal():
    note = '引き受けたのは私の妹です。'
    entry = dict(memo_action=_ACCEPT)
    assert context._answered_choice(entry, [note, 'まだ分かりません。', _ACCEPT]) is None
    assert context._answered_choice(entry, [note, '「引き受けたのは私の妹です」は誤りです。', _ACCEPT])


@pytest.mark.parametrize('phrase', [
    '佐々木さんに受付を頼まれた。早番なので引き受けた。',
    '佐々木さんに受付を頼まれた。私は時間があるので引き受けた。',
    '早番なので、私は受付を引き受けた。', '私は受付を引き受けました。',
])
@pytest.mark.parametrize('edit', ['引き受けてはいません。', '私は断りました。', '受付を引き受けてはいない。'])
def test_reason_between_request_and_reply_does_not_bypass_denial(phrase, edit):
    original = dict(memo_action=phrase, category=['仕事'])
    row = dict(input_id='prior', explanation='仕事の後でも間に合うからです。')
    prior = [dict(input_id='prior', original=original)]
    assert updates.select_explanations(original, prior, [row]) == [row]
    for field in ('memo', 'memo_action'):
        other = 'memo_action' if field == 'memo' else 'memo'
        edited = {field: phrase, other: edit, 'category': ['仕事']}
        assert updates.select_explanations(edited, prior, [row]) == []
        assert updates.select_explanations(original, [dict(input_id='prior', original=edited)], [row]) == []
        assert not updates._conflicting_reply(dict(edited, **{other: '撮影を引き受けてはいません。'}))


@pytest.mark.parametrize('phrase', [
    '姉が受付を引き受けました。', '佐々木さんに受付を頼まれた。姉は早番なので引き受けた。',
    '同僚が休みなので、私は受付を引き受けました。', '私は受付を引き受けたと聞きました。',
])
def test_another_person_or_report_does_not_establish_a_conflict(phrase):
    assert not updates._conflicting_reply(dict(memo_action=phrase, memo='私は引き受けてはいません。'))


@pytest.mark.parametrize('edit, conflict', [
    ('私ではなく姉が受付を引き受けました。', True),
    ('私ではなく姉が撮影を引き受けました。', False),
    ('姉も受付を引き受けました。', False),
])
def test_the_correction_is_not_a_second_independent_action(edit, conflict):
    assert updates._conflicting_reply(dict(memo_action='私は受付を引き受けました。', memo=edit)) == conflict


@pytest.mark.parametrize('reply, correction', [
    ('断った', '断りませんでした。'), ('断りました', '断らなかった。'),
    ('断った', 'まだ断っていません。'), ('引き受けました', '私はまだ引き受けてない。'),
    ('断らなかった', '私は断りました。'), ('断りませんでした', '断った。'),
    ('引き受けませんでした', '引き受けました。'), ('引き受けなかった', '私は引き受けた。'),
    ('引き受けた', '私が引き受けたんじゃないんです。'), ('断りました', '断ったのではありません。'),
    ('引き受けなかった', '引き受けなかったのは母です。'),
    ('断りませんでした', '私ではなく姉が断りませんでした。'),
])
def test_declining_and_not_declining_cannot_share_an_explanation(reply, correction):
    original = dict(memo_action='南さんに受付を頼まれた。私は' + reply + '。', category=['仕事'])
    prior = dict(input_id='prev', original=original)
    note = dict(input_id='prev', id='note', revision=4, explanation='夕方に予定があったからです。')
    assert updates.select_explanations(original, [prior], [note]) == [note]
    for key in ('memo', 'memo_action'):
        other = 'memo' if key == 'memo_action' else 'memo_action'
        changed = {key: original['memo_action'], other: correction, 'category': original['category']}
        assert updates._conflicting_reply(changed)
        for now, past in ((changed, original), (original, changed)):
            history = [dict(prior, original=past)]
            assert updates.select_explanations(now, history, [note]) == []
            dispute = dict(note, explanation=None, disputed=True)
            assert updates.select_explanations(now, history, [note, dispute]) == [dispute]


@pytest.mark.parametrize('correction', [
    '姉は断らなかった。', '「まだ断っていない」と母に言われました。',
    '撮影は断りませんでした。', '私は断らなかったでしょうか。', '断ったのは会場が遠いからではありません。',
    'まだ断っていないかもしれない。', '断ったのは姉ではなく私です。', '断ったんじゃないですか？',
    'まだ断ったことがありませんか？', '断ったのではないかと思う。', '断らなかったら困る。',
])
def test_reason_or_different_party_does_not_retract_the_decision(correction):
    assert not choice_conflicts(correction, '断った', target='受付')


def test_not_declining_is_not_the_same_as_receiving_or_accepting():
    assert not choice_conflicts('断らなかった。', '引き受けた')
    assert not choice_conflicts('引き受けなかった。', '断った')
    assert not choice_conflicts('断りませんでした。', '断らなかった')
    assert not choice_conflicts('私は引き受けました。', '断らなかった')
    assert not choice_conflicts('断りました。', '引き受けなかった')


# A pending decision does not tell us which answer the writer will choose.
@pytest.mark.parametrize('edit', [
    '私はまだ引き受けるか決めていません。',
    '引き受けるかどうか、まだ決めてないんです。',
    '断るかどうかはまだ決めていない。', '引き受けるか断るか迷っています。',
    '引き受けるかはまだ迷ってる。', '返事は保留中です。',
    '私の返事はまだ保留です。', 'その件の返答は保留中。',
    '今回、私は返事を保留しています。', 'まだ返事はしていない。',
    '私はまだ回答していません。', '返事はまだしていないんだ。',
    '今のところ、返答は保留です。', '今はまだ断るかどうか悩んでいます。',
])
def test_pending_reply_does_not_inherit_a_reason_or_an_answered_comparison(request_map, edit):
    receive, original, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT]) is None
    saved.assert_not_awaited()
    visible.assert_not_awaited()
    original['memo'] = edit
    visible.return_value[original['id']].update(original)
    assert receive() is None
    assert receive(answers=[_ACCEPT]) is None
    for reply in ('引き受けました', '断った'):
        entry = dict(memo_action='川上さんに受付を頼まれた。私は' + reply + '。', category=['仕事'])
        prior = dict(input_id='prior', original=entry)
        note = dict(input_id='prior', explanation='夕方は別の用事があったからです。')
        assert updates.select_explanations(entry, [prior], [note]) == [note]
        for now, old in ((dict(entry, memo=edit), entry), (entry, dict(entry, memo=edit))):
            history = [dict(prior, original=old)]
            assert updates.select_explanations(now, history, [note]) == []
            dispute = dict(note, explanation=None, disputed=True)
            assert updates.select_explanations(now, history, [note, dispute]) == [dispute]


@pytest.mark.parametrize('edit', [
    '受付を引き受けるかまだ迷っています。', '受付はまだ断るかどうか決めてない。',
    '受付の返事はまだ保留中。', '受付への回答を保留している。',
    '受付については返事を保留しています。', '今はまだ受付を引き受けるか決めていません。',
])
def test_pending_replies_must_refer_to_the_same_task(edit):
    assert choice_conflicts(edit, '断った', target='受付')
    assert choice_conflicts(edit, '引き受けた', target='受付')
    assert not choice_conflicts(edit, '引き受けた', target='案内')
    assert not choice_conflicts(edit, '買った', target='受付')


@pytest.mark.parametrize('edit', [
    '以前は返事を保留していた。', '最初はまだ返事をしていなかった。', 'その時はまだ断るか迷っている。',
    '今回も一度は返事を保留した。', 'まだ迷っている。', 'まだわかりません。',
    '姉はまだ引き受けるか決めていません。', '友達の返事はまだ保留中。', '別の件の返事は保留中です。',
    '返事は保留中ですか？', '返事を保留していない。', '返事はまだしていないかもしれない。',
    '引き受けるか迷っていたけど、今は決めた。', '「返事は保留中です」と答えるつもりだった。',
])
def test_a_previous_hesitation_or_someone_elses_reply_cannot_cancel_this_choice(edit):
    assert not choice_conflicts(edit, '引き受けた', target='受付')
    assert not choice_conflicts(edit, '断った', target='受付')
    assert context._answered_choice(dict(memo_action=_ACCEPT), [edit, _ACCEPT])


def test_only_a_request_decision_can_be_held_by_a_pending_reply():
    assert not choice_conflicts('私はまだ返事をしていません。', '選んだ')
    assert not choice_conflicts('返事はまだ保留中です。', '買った')
    entry = dict(memo_action=_ACCEPT)
    assert context._answered_choice(entry, ['返事は保留中です。', '「返事は保留中です」は誤りです。', _ACCEPT])


@pytest.mark.parametrize('index', [0, 1])
def test_past_pending_reply_blocks_only_its_own_saved_comparison(request_map, index):
    receive, original, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    past = visible.return_value[saved.return_value['nodes'][index]['record_refs'][0]]
    original_line = receive()['text']
    past['memo'] = '機材の運搬については返事を保留しています。'
    assert receive()['text'] == original_line
    past['memo'] = '機材の貸し出しへの返事は保留中です。'
    assert receive() is None
    assert receive(answers=[_ACCEPT]) is None
