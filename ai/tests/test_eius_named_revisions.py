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
