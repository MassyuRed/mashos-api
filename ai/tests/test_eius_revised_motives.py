"""A reason may be revised while the other reasons still apply."""
import json

import pytest

from cocolon_meaning_experience_engine.natural_reply import _receive_explained_pair
from emlis_choice_reason import read_choice_reason
from emlis_interpretation_updates import guards, select_explanations
from emlis_watashi_map_context import _current_choice


RECORD = dict(memo='別の仕事が入ったので、私は当番を断りました。', category=['仕事'])
ONE = '一人で過ごしたかった'
TWO = '帰りの電車がなかった'
THREE = '約束を守りたかった'
NEW = '無理をしたくなかった'
PAIR = f'当番を断った理由は二つです。一つ目は、{ONE}からです。二つ目は、{TWO}からです。'
TRIPLE = PAIR.replace('二つです', '三つあります') + f'三つ目は、{THREE}からです。'
REVISE = f'訂正、一つ目の理由は、{NEW}からです。'
OTHER = '母が当番を断ったのは、家で休みたかったからです。'


def check(note, expected=None, *, withdrawal=False):
    reading = read_choice_reason(_current_choice(RECORD), note)
    row = dict(input_id='source', id='update', explanation=note, revision=3)
    history = [dict(input_id='source', original=RECORD)]
    rows = select_explanations(RECORD, history, [row])
    assert row['explanation'] == note
    assert select_explanations(dict(RECORD, category=['家庭']), history, [row]) == []
    assert guards(rows) == ([['update', 3]] if expected else [])
    if not expected:
        if withdrawal:
            assert reading and reading[0] is None
        else:
            assert reading is None
        return
    value, literal = reading
    assert value == ('当番を断った', expected[0] if len(expected) == 1 else expected)
    assert all(part in note for part in literal.splitlines())
    assert rows[0]['explanation'] == literal
    for reason in (ONE, TWO, THREE, NEW, '家で休みたかった'):
        assert (reason in literal) == (reason in expected)


@pytest.mark.parametrize('edit, expected', [
    ('一つ目だけを取り消します。', (TWO, THREE)),
    ('２つ目の理由を取り下げます。', (ONE, THREE)),
    ('みっつ目を撤回しました。', (ONE, TWO)),
    (f'「{TWO}」だけ取り消してください。', (ONE, THREE)),
    ('一つ目を取り消します。二つ目を撤回します。', (THREE,)),
    ('二つ目を取り消します。' + REVISE, (NEW, THREE)),
    (REVISE + '三つ目を撤回します。', (NEW, TWO)),
    (f'「{ONE}」ではなく、{NEW}からです。二つ目は取り下げます。', (NEW, THREE)),
    ('', (ONE, TWO, THREE)),
])
def test_edits_keep_original_numbers_and_separate_literal_excerpts(edit, expected):
    check(TRIPLE + edit, expected)
    check(TRIPLE.replace('三つあります。', '３つ。\n').replace('三つ目', '3つ目') + edit, expected)


@pytest.mark.parametrize('note', [
    PAIR + REVISE,
    PAIR + f'正確には、前者は{NEW}からです。',
    PAIR + f'「{ONE}」じゃなくて、{NEW}からです。',
    f'当番を断ったのは、{ONE}のと、{TWO}からです。' + REVISE,
    OTHER + '私が' + PAIR + REVISE,
    '私が' + PAIR + REVISE + OTHER,
    OTHER + '私が' + TRIPLE + REVISE + '三つ目を取り消します。' + OTHER.replace('母が', '姉が'),
])
def test_keep_the_revised_and_unrevised_reason_together_for_the_right_person(note):
    check(note, (NEW, TWO))


@pytest.mark.parametrize('ending', [
    '全部取り消します。', '理由はすべて撤回します。', '３つとも取り下げてください。', '三つとも取り消しました。',
    '二つ目を取り消します。一つ目を取り消します。三つ目を取り消します。',
    '一つ目を取り消します。両方撤回します。',
])
def test_no_stale_reason_after_a_complete_withdrawal(ending):
    check(TRIPLE + ending, withdrawal=True)


@pytest.mark.parametrize('note', [
    TRIPLE + '両方取り消します。', TRIPLE + '後者だけを取り消します。', TRIPLE + 'もう一つを撤回します。',
    TRIPLE + '訂正、最初は違います。', TRIPLE + '全部取り消しますか。', TRIPLE + '全部取り消すかもしれません。',
    TRIPLE + '一つ目を取り消します。' + REVISE, TRIPLE + '三つとも取り消します。' + REVISE,
    TRIPLE + '二つ目を撤回します。二つ目を撤回します。', TRIPLE + f'「{NEW}」を撤回します。',
    TRIPLE.replace('三つ目', '二つ目'), TRIPLE.replace('三つあります', '二つあります'),
    TRIPLE.replace(THREE, '母が' + THREE), TRIPLE.replace(THREE, ONE), TRIPLE.replace(THREE, '一人で過ごしたくなかった'),
    TRIPLE.replace('断った', '断らなかった'), TRIPLE.replace('当番', '受付'),
    PAIR + REVISE.replace(NEW, TWO), PAIR + REVISE.replace(NEW, '友人が' + NEW),
    PAIR + REVISE.replace(NEW, '一人で過ごしたいと聞いた'), PAIR + REVISE.replace(NEW, '来週は' + NEW),
    PAIR + REVISE.replace('一つ目', '三つ目'), PAIR + REVISE.replace('一つ目', '友人の一つ目'),
    PAIR + REVISE + 'と母が言っていました。', PAIR + REVISE + '別の話です。', PAIR + '三つとも取り下げます。',
    OTHER + PAIR + REVISE, '私が' + PAIR + OTHER + REVISE, OTHER + '私が' + PAIR + '私が' + PAIR,
    '私が' + PAIR + REVISE + OTHER.replace('当番', '受付'),
])
def test_a_mismatch_is_not_a_correction_or_an_explicit_withdrawal(note):
    check(note)


def test_later_observation_keeps_the_declining_person_and_the_two_occasions_distinct():
    reasons = '一人で休みたかったからです。\n約束を守りたかったからです。'
    draft = ('前回は、一人で休みたかったからと約束を守りたかったから、と後から教えてくれたんですね。'
             '今回は、別の仕事が入ったので当番を断られました。穏やかな気持ちだったんですね。')

    def receive(*, prior=RECORD['memo'], now=RECORD['memo'], category='仕事', note=reasons, text=draft):
        scenes = {
            '今回お返事する記録': {'本人の言葉': [now], '場面': [category], '本人が選んだ気持ち': [dict(type='平穏', strength='medium')]},
            '以前の記録とその補足': [{'本人の言葉': [prior], '場面': ['仕事'], '本人が後から教えてくれたこと': [note]}],
        }
        return _receive_explained_pair(text, [{'content': '「穏やかな気持ちだったんですね」'},
                                              {'content': json.dumps(scenes, ensure_ascii=False)}])

    assert receive() == ('前回、当番を断ったのは、一人で休みたかったのと、約束を守りたかったからだったんですね。'
                         '今回は、別の仕事が入ったので当番を断り、そのときは穏やかな気持ちだったんですね。')
    assert receive(category='家庭') == draft
    assert receive(prior=RECORD['memo'].replace('当番', '係')) == draft
    assert receive(now=RECORD['memo'].replace('私', '同僚')) == draft
    assert receive(now=RECORD['memo'].replace('断りました', '断りませんでした')) == draft
    assert receive(note=reasons.replace('約束', '先約')) == draft
    attributed = draft.replace('一人で', '母が一人で')
    assert receive(note='母が' + reasons, text=attributed) == attributed
    assert receive(text=draft + 'そう言われました。') == draft + 'そう言われました。'
