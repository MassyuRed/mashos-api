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


# The identity of the person who answered and the status of the answer
# are independent of the explanation that the system once associated with it.
@pytest.mark.parametrize('edit', [
    'まだ返事を出していない。', '今のところ、返事はまだです。', 'まだ返事もしていません。',
    '返事はこれからです。', 'その件については、まだ回答を出していません。',
    '私はこれから返答する予定です。', '今も返事をしていないんです。',
    '私の返事はまだなんです。', 'まだ返事を送っていません。', '返事をするのはこれからです。',
    '返事をしたのは私ではありません。', '実際に答えたのは姉です。',
    '返事をしたのは私ではなく部長です。', '私ではなく先輩が返事をした。',
    '返答したのは僕じゃなくて、田中さんだった。', '回答したのは別の人です。',
])
def test_no_inherited_reason_or_premium_comparison_for_an_unmade_or_misattributed_reply(request_map, edit):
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
        _check_disputed_source(edit, action)


def _check_disputed_source(edit, action):
    clean = dict(memo_action=f'川上さんに受付を頼まれた。私は{action}。', category=['仕事'])
    reason = dict(input_id='old', explanation='地図を見たら会場が近かったからです。')
    objection = dict(reason, explanation=None, disputed=True)
    assert updates.select_explanations(clean, [dict(input_id='old', original=clean)], [reason]) == [reason]
    for field in ('memo', 'memo_action'):
        other = 'memo' if field == 'memo_action' else 'memo_action'
        changed = {**clean, field: edit, other: clean['memo_action']}
        assert updates._conflicting_reply(changed)
        for past, current in ((changed, clean), (clean, changed)):
            history = [dict(input_id='old', original=past)]
            assert updates.select_explanations(current, history, [reason]) == []
            assert updates.select_explanations(current, history, [reason, objection]) == [objection]


@pytest.mark.parametrize('edit, action', [
    ('もし引き受けたらという仮の話です。', '引き受けた'),
    ('断ったと書いたのは例え話です。', '断った'),
    ('引き受けたのは仮の話です。', '引き受けた'),
    ('仮に断ったらという話です。', '断った'),
    ('引き受けたと返事したのは兄です。', '引き受けた'),
    ('断ると答えたのは私ではありません。', '断った'),
    ('これから引き受けると返事をする予定です。', '引き受けた'),
    ('私は断ると返事するつもりです。', '断った'),
])
def test_hypothetical_intended_or_misattributed_choice_is_not_a_completed_choice(edit, action):
    _check_disputed_source(edit, action)
    other = '引き受けた' if action == '断った' else '断った'
    assert not choice_conflicts(edit, other, target='受付')
    assert not choice_conflicts(edit, '買った', target='受付')
    assert not choice_conflicts(edit, '断らなかった', target='受付')


@pytest.mark.parametrize('edit', [
    '受付の返事はまだです。', '受付については返答したのは別の人です。',
    '受付への回答を送っていません。', '受付を引き受けたと書いたのは仮の話です。',
    '受付を引き受けると返事する予定です。', '受付への返事をしたのは母です。',
])
def test_the_new_conflict_must_address_the_same_decision(edit):
    assert choice_conflicts(edit, '引き受けた', target='受付')
    assert not choice_conflicts(edit, '引き受けた', target='撮影')
    assert not choice_conflicts(edit, '引き受けた')
    assert not choice_conflicts(edit, '選んだ', target='受付')


@pytest.mark.parametrize('edit', [
    '返事をしたのは姉ではなく私です。', '私の代わりに母が返事をしました。',
    '返事をしたのは私ではなく姉ですか？', '私ではなくて姉が答えたらどうなっただろう。',
    '返事をしたのは妹かもしれない。', '友達からの返事はまだです。', '姉も返事をした。',
    '「返事はこれからです」と言うつもりだった。', '母の返事はまだです。', '私が返事をした。',
    'その時は返事はまだです。', '当時は返事はこれからです。', '返事はまだでした。',
    '返事はまだだったけど今は答えた。', '引き受けると返事するつもりでした。',
    '引き受けたのは仮の話ではありません。', 'もし断ったらと心配した。', '仮に引き受けたら？',
    'もし引き受けたらという話をした後で実際に引き受けた。', '別件の回答を出していない。',
    '引き受けた理由を伝えるのはこれからです。', '明日作業をする予定です。', '返事はまだですか？',
    '返答したのは友人ではなく私です。', '機材の運搬の返事はこれからです。',
])
def test_a_draft_another_task_or_someone_elses_delay_does_not_change_the_writers_decision(edit):
    for action in ('引き受けた', '断った'):
        assert not choice_conflicts(edit, action, target='受付')
    assert context._answered_choice(dict(memo_action=_ACCEPT), [edit, _ACCEPT])


@pytest.mark.parametrize('index', [0, 1])
def test_no_reuse_of_the_same_earlier_evidence_if_the_reported_response_is_not_the_writers(request_map, index):
    receive, _, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    past = visible.return_value[saved.return_value['nodes'][index]['record_refs'][0]]
    original = receive()['text']
    past['memo'] = '機材の運搬への返事をしたのは弟です。'
    assert receive()['text'] == original
    past['memo'] = '機材の貸し出しへの返事をしたのは弟です。'
    assert receive() is None
    assert receive(answers=[_ACCEPT]) is None


@pytest.mark.parametrize('edit', [
    '引き受けたというのはもしもの話です。', '引き受けたというのは仮の話だった。',
    'まだ返事すらしていません。', '返答さえしていないんです。',
    '私はまだ何も答えていません。', '僕はまだ何も答えてない。',
])
def test_explicit_silence_or_a_hypothetical_past_action_in_the_record(request_map, edit):
    _check_disputed_source(edit, '引き受けた')
    if '引き受けた' in edit:
        assert not choice_conflicts(edit, '断った', target='受付')
    else:
        _check_disputed_source(edit, '断った')
    receive, original, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    original['memo'] = edit
    visible.return_value[original['id']].update(original)
    assert receive() is None
    assert receive(answers=[_ACCEPT]) is None


@pytest.mark.parametrize('edit', [
    '私はまだ何も答えていません。', '私はまだ何も答えてない。',
])
def test_a_missing_answer_to_a_question_is_not_an_unanswered_request(edit):
    # An earlier answer with no request target can refer to the question itself.
    assert not choice_conflicts(edit, '引き受けた')
    assert context._answered_choice(dict(memo_action=_ACCEPT), [edit, _ACCEPT])
    assert not choice_conflicts('Emlisの問いを開いた。' + edit, '引き受けた', target='受付')
    assert not choice_conflicts('質問を読み直した。' + edit, '断った', target='受付')


@pytest.mark.parametrize('edit', [
    '姉はまだ何も答えていません。', '問いにはまだ何も答えていません。', '質問の回答すらしていません。',
    '私はまだ何も答えていませんか？', '私はまだ何も答えていなかった。', 'まだ仕事すらしていません。',
    '返事をいつ送ったかは覚えていない。', '期限までに返事を送っていません。', 'まだ資料を送っていません。',
    '返答を送ったのは翌朝です。', '別の件への返事すらしていません。', '「まだ返事すらしていない」と聞いた。',
    '返事をどう書いたかは覚えていません。', 'まだ何も始めていない。', '引き受けたというのはもしもの話ではない。',
    '撮影を引き受けたというのはもしもの話です。', '私はまだ理由を答えていません。',
    '連絡した日についてはまだ何も答えていません。', '作業の予定はまだです。',
    '私はまだ何も答えていませんでしたが、午後に返事をしました。',
])
def test_an_unanswered_question_or_undone_work_does_not_withdraw_a_reply(edit):
    assert not choice_conflicts(edit, '引き受けた', target='受付')
    assert not choice_conflicts(edit, '断った', target='受付')
    assert context._answered_choice(dict(memo_action=_ACCEPT), [edit, _ACCEPT])


@pytest.mark.parametrize('edit', [
    '現在もまだ返答はしていません。', '私は現在も返答を保留中です。', '現時点でも、まだ返事はしていない。',
    '現在は引き受けるかどうか決めていない。',
])
def test_current_delay_reaches_both_readers_without_deciding_the_answer(request_map, edit):
    receive, _, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    assert receive(answers=[edit, _ACCEPT]) is None
    saved.assert_not_awaited()
    visible.assert_not_awaited()
    for action in ('引き受けた', '断った'):
        _check_disputed_source(edit, action)


@pytest.mark.parametrize('edit, action', [
    ('お断りしたのはたとえ話です。', '断った'),
    ('お断りしたと書いたのは仮の話でした。', '断った'),
    ('お引き受けしたというのはもしもの話です。', '引き受けた'),
    ('お引き受けしたのはあくまで例え話だ。', '引き受けた'),
])
def test_polite_hypothesis_denies_only_the_named_action(request_map, edit, action):
    _check_disputed_source(edit, action)
    opposite = '断った' if action == '引き受けた' else '引き受けた'
    assert not choice_conflicts(edit, opposite, target='受付')
    assert choice_conflicts('受付を' + edit, action, target='受付')
    assert not choice_conflicts('撮影を' + edit, action, target='受付')
    receive, _, add_pair, saved, visible, _ = request_map
    add_pair('機材の貸し出し', ['n1', 'n2'], contrast=True)
    index = 1 if action == '断った' else 0
    past = visible.return_value[saved.return_value['nodes'][index]['record_refs'][0]]
    past['memo'] = '機材の運搬を' + edit
    assert not choice_conflicts(past['memo'], action, target='機材の貸し出し')
    # The whole-record qualification guard still withholds a comparison
    # for の話, even when the hypothetical concerns a different task.
    if 'の話' in edit:
        assert receive() is None
    else:
        assert receive()
    past['memo'] = '機材の貸し出しを' + edit
    assert receive() is None
    assert receive(answers=[_ACCEPT]) is None


@pytest.mark.parametrize('edit', [
    '現在も上司からの返答はまだです。', '現在は準備が終わっていない。', '現在も他の件の返事をしていない。',
    '現在も質問への回答はしていません。', '現在は返事の締め切りを覚えていない。', '現在も返事はまだですか？',
    '現時点ではまだ返答していないそうです。', '現在も返信していないと聞きました。',
    '姉がお断りしたのはたとえ話です。', 'お断りしたのは仮の話ではない。', 'お断りしたのは忙しかったからです。',
    'お引き受けしたのは仮の話でしょうか。', 'お引き受けしたものはまだ完成していません。',
    '「お断りしたのは仮の話です」と同僚が言った。', 'お引き受けしたいと思っている。', 'お断りしたのは妹の依頼です。',
])
def test_polite_request_and_current_time_need_the_same_explicit_scope(edit):
    for action in ('引き受けた', '断った'):
        assert not choice_conflicts(edit, action, target='受付')
    assert context._answered_choice(dict(memo_action=_ACCEPT), [edit, _ACCEPT])
