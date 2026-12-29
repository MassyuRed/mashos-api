"""Only the explicitly named decision receives a revised reason."""
import pytest

import emlis_interpretation_updates as updates
from emlis_choice_reason import _reason
from emlis_watashi_map_context import _current_choice


FIRST = '当番を断ったのは、家族と過ごしたかったからです。'
OTHER = '係を引き受けたのは、新しいことを試したかったからです。'
LAST = '当番を断ったのは、一人で休みたかったからです。'
EARLIER = dict(memo='別の仕事が入ったので、私は当番を断りました。', category=['仕事'])
HISTORY = [dict(input_id='one', original=EARLIER)]


@pytest.mark.parametrize('note', [
    FIRST + OTHER + '訂正、' + LAST,
    OTHER + FIRST + 'いや、' + LAST + '正確には、係を引き受けたのは、経験を積みたかったからです。',
    FIRST + '訂正、' + LAST + '正確には、' + FIRST + 'やっぱり、' + LAST,
    FIRST + '訂正、' + LAST + OTHER,
])
def test_reread_and_future_context_follow_the_named_action(note):
    row = dict(input_id='one', id='note', revision=3, explanation=note)
    assert _reason(_current_choice(EARLIER), note) == ('当番を断った', '一人で休みたかった')
    chosen = updates.select_explanations(EARLIER, HISTORY, [row])
    assert chosen == [dict(row, explanation=LAST)]
    assert row['explanation'] == note
    assert updates.guards(chosen) == [['note', 3]]
    assert not updates.select_explanations(dict(EARLIER, category=['学校']), HISTORY, [row])


@pytest.mark.parametrize('suffix', [
    '訂正、休みたかったから。', LAST, '訂正、先輩が' + LAST,
    '訂正、' + LAST.replace('一人で', '妹が'), '訂正、' + LAST.replace('断った', '引き受けた'),
    '訂正、' + LAST.replace('断った', '断らなかった'), '訂正、「' + LAST + '」',
    '訂正、' + LAST + 'でも、やっぱり違った。', '訂正、' + LAST.replace('当番', '別の当番'),
    '訂正、' + LAST.replace('からです', 'かもしれない'),
    '訂正、' + LAST.replace('からです', 'からじゃないです'),
    '訂正、' + LAST.replace('からです', 'からだと聞いた'),
])
def test_no_inference_from_a_disputed_or_unattributed_motive(suffix):
    note = FIRST + OTHER + suffix
    assert not _reason(_current_choice(EARLIER), note)
    assert not updates.select_explanations(EARLIER, HISTORY, [dict(input_id='one', explanation=note)])


def test_two_feelings_do_not_require_an_unrelated_choice():
    note = '緊張したのは本番が初めてだったから。楽しかったのはみんなと話せたから。'
    row = dict(input_id='one', explanation=note)
    scene = dict(memo='同僚と一緒に発表会に参加した。')
    history = [dict(input_id='one', original=scene)]
    assert updates.select_explanations(scene, history, [row]) == [row]


FRONT = '家族と過ごしたかったので、私は当番を断りました。'
FRONT_OTHER = '経験を積みたかったので、私は係を引き受けました。'
FRONT_LATEST = '一人で休みたかったので、私は当番を断りました。'


@pytest.mark.parametrize('note,retained', [
    (FIRST + 'いや、一人で休みたかったから。', '一人で休みたかったから。'),
    (FIRST + '正確には、一人で休みたかったんです。', '一人で休みたかったんです。'),
    (FRONT + FRONT_OTHER + '訂正、' + FRONT_LATEST, FRONT_LATEST),
    (FIRST + FRONT_OTHER + '正確には、' + FRONT_LATEST, FRONT_LATEST),
    (FRONT + OTHER + 'いや、' + LAST, LAST),
    (FRONT + '訂正、' + FRONT_LATEST + OTHER + 'いや、' + FRONT_OTHER, FRONT_LATEST),
])
def test_retains_only_the_literal_reason_for_the_linked_decision(note, retained):
    row = dict(input_id='one', id='note', revision=7, explanation=note)
    assert _reason(_current_choice(EARLIER), note) == ('当番を断った', '一人で休みたかった')
    chosen = updates.select_explanations(EARLIER, HISTORY, [row])
    assert chosen == [dict(row, explanation=retained)]
    assert row['explanation'] == note
    assert retained in note
    assert updates.guards(chosen) == [['note', 7]]
    assert not updates.select_explanations(dict(EARLIER, category=['家庭']), HISTORY, [row])


@pytest.mark.parametrize('note', [
    FIRST + '訂正、母が休みたかったから。',
    FIRST + '訂正、休みたかったから。いや、練習したかったから。',
    FIRST + 'いや、一人で休みたかったから。今は違います。',
    FRONT + FRONT_OTHER + '訂正、休みたかったから。',
    FRONT + FRONT_OTHER + 'いや、' + FRONT_LATEST.replace('私は', '先輩が'),
    FRONT + FRONT_LATEST,
    FRONT + '訂正、' + FRONT_LATEST.replace('断りました', '断りませんでした'),
    FRONT + '訂正、' + FRONT_LATEST.replace('当番', '別の当番'),
    FRONT + '訂正、' + FRONT_LATEST.replace('一人で', '妹が'),
    FRONT + '訂正、' + FRONT_LATEST + '実は違います。',
    FRONT + '訂正、' + FRONT_LATEST.replace('ので', 'のかもしれないので'),
])
def test_unresolved_retraction_not_propagated(note):
    assert not _reason(_current_choice(EARLIER), note)
    assert not updates.select_explanations(EARLIER, HISTORY, [dict(input_id='one', explanation=note)])


PAIR = '私は当番を断りました。その理由は、家族と過ごしたかったからです。'
PAIR_OTHER = '経験を積みたかった。それで、係を引き受けました。'
CORRECT = '当番を断りました。\n理由は、一人で休みたかったからです。'
CAUSE = '一人で休みたかった。だから、私は当番を断りました。'
NAMED = '当番を断った理由は、一人で休みたかったからです。'


@pytest.mark.parametrize('note,retained', [
    (PAIR + PAIR_OTHER + '訂正、' + CORRECT, CORRECT),
    (PAIR_OTHER + FIRST + 'いや、' + CAUSE, CAUSE),
    (PAIR + OTHER + '訂正、' + NAMED + '正確には、' + PAIR_OTHER, NAMED),
    (PAIR + PAIR_OTHER + '訂正、' + CAUSE + '正確には、' + CORRECT, CORRECT),
    (NAMED + PAIR_OTHER, NAMED),
])
def test_adjacent_causal_sentences_remain_an_intact_explanation(note, retained):
    row = dict(input_id='one', id='note', revision=9, explanation=note)
    assert _reason(_current_choice(EARLIER), note) == ('当番を断った', '一人で休みたかった')
    assert updates.select_explanations(EARLIER, HISTORY, [row]) == [dict(row, explanation=retained)]
    assert retained in note and row['explanation'] == note
    assert not updates.select_explanations(dict(EARLIER, category=['家庭']), HISTORY, [row])


@pytest.mark.parametrize('revision', [
    CORRECT.replace('一人で', '母が'), CORRECT.replace('当番', '妹が当番'),
    CORRECT.replace('断りました', '断りませんでした'), CORRECT.replace('からです', ''),
    '一人で休みたかったからです。', CAUSE.replace('だから、', '翌日、'),
    NAMED.replace('理由は', '理由を聞くと'), NAMED.replace('です。', 'だそうです。'),
    '「' + CAUSE + '」と友人が言った。', CORRECT + 'でも今は違います。',
    CORRECT.replace('。', '。別の話もした。', 1),
])
def test_no_causal_link_across_speakers_or_other_events(revision):
    note = PAIR + PAIR_OTHER + '訂正、' + revision
    assert not _reason(_current_choice(EARLIER), note)
    assert not updates.select_explanations(EARLIER, HISTORY, [dict(input_id='one', explanation=note)])


@pytest.mark.parametrize('basis', ['自分の担当だった', '自分の担当ではなかった'])
@pytest.mark.parametrize('phrasing', [
    '当番を断った理由は、{}からです。',
    '当番を断りました。その理由は、{}からです。',
    '{}。それで、私は当番を断りました。',
])
def test_the_confirmed_assignment_belongs_to_only_one_of_two_replies(basis, phrasing):
    retained = phrasing.format(basis)
    note = PAIR + PAIR_OTHER + '訂正、' + retained
    row = dict(input_id='one', id='note', revision=10, explanation=note)
    assert _reason(_current_choice(EARLIER), note) == ('当番を断った', basis)
    assert updates.select_explanations(EARLIER, HISTORY, [row]) == [dict(row, explanation=retained)]
    assert not updates.select_explanations(dict(EARLIER, category=['学習']), HISTORY, [row])


@pytest.mark.parametrize('basis', [
    '担当を確認した', '先輩の担当だった', '自分の担当かどうか確認した',
    '自分の担当だったらしい', '自分の担当かもしれなかった', '自分の担当だったと聞いた',
])
def test_checking_a_duty_does_not_establish_the_writers_reason(basis):
    note = PAIR + PAIR_OTHER + f'訂正、当番を断った理由は、{basis}からです。'
    assert not _reason(_current_choice(EARLIER), note)
    assert not updates.select_explanations(EARLIER, HISTORY, [dict(input_id='one', explanation=note)])


def test_a_role_does_not_change_an_existing_assignment_or_explain_a_purchase():
    choice = _current_choice(EARLIER)
    stated = (choice[0], '自分の担当だったので、当番を断った。', *choice[2:])
    assert not _reason(stated, '当番を断った理由は、自分の担当ではなかったからです。')
    assert not _reason(('録音機', '', None, '買った', '買いました'), '録音機を買ったのは、自分の担当だったからです。')
