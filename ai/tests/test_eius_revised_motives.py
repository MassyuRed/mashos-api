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


@pytest.mark.parametrize('note, expected', [
    (PAIR + REVISE + '今の訂正を取り消します。', (ONE, TWO)),
    (PAIR + REVISE + 'さっきの訂正だけを撤回します。', (ONE, TWO)),
    (PAIR + REVISE + f'訂正、一つ目は、{THREE}からです。一つ目を一つ前に戻します。', (NEW, TWO)),
    (PAIR + REVISE + f'訂正、一つ目は、{THREE}からです。一つ目を最初の理由に戻します。', (ONE, TWO)),
    (PAIR + REVISE + f'二つ目の理由を「{THREE}」に変更しました。一つ目の理由の訂正を取り消します。', (ONE, THREE)),
    (TRIPLE + f'二つ目の理由を「{NEW}から」に訂正します。三つ目は撤回します。', (ONE, NEW)),
    (TRIPLE + '二つ目を撤回します。二つ目の撤回を取り消します。三つ目だけ取り消します。', (ONE, TWO)),
    (TRIPLE + REVISE + '一つ目を取り下げます。今の取り下げを取り消します。', (NEW, TWO, THREE)),
    (TRIPLE + '一つ目を撤回します。二つ目を撤回します。一つ目の理由の撤回を取り消します。', (ONE, THREE)),
    (OTHER + '私が' + PAIR + REVISE + '先ほどの訂正を取り消してください。', (ONE, TWO)),
])
def test_restore_only_the_named_literal_in_original_order(note, expected):
    check(note, expected)
    _, literal = read_choice_reason(_current_choice(RECORD), note)
    assert [next(reason for reason in expected if reason in line) for line in literal.splitlines()] == list(expected)


@pytest.mark.parametrize('note', [
    PAIR + '今の訂正を取り消します。', PAIR + '一つ目を直前に戻します。',
    PAIR + REVISE + '二つ目を直前に戻します。', PAIR + REVISE + '今の撤回を取り消します。',
    PAIR + REVISE + '今の訂正を取り消します。今の訂正を取り消します。',
    PAIR + REVISE + '今の訂正を取り消しますか。', PAIR + REVISE + '今の訂正を取り消すかもしれません。',
    PAIR + REVISE + '二つ目を取り消します。今の訂正を取り消します。',
    PAIR + f'二つ目を「{THREE}」に変更しました。' + REVISE + '一つ目の訂正を取り消します。',
    PAIR + REVISE + f'二つ目を「{ONE}」に修正しました。一つ目を直前に戻します。',
    PAIR + f'一つ目を「同僚が{NEW}」に変更しました。', PAIR + f'三つ目を「{NEW}から」に訂正します。',
    PAIR + f'一つ目を「{TWO}」に訂正します。', PAIR + '一つ目を「来週は休みたかったから」に変更します。',
    '私が' + PAIR + REVISE + OTHER + '今の訂正を取り消します。',
    TRIPLE + '一つ目を撤回します。二つ目を撤回します。二つ目の撤回を取り消します。',
    TRIPLE + '三つとも撤回します。今の撤回を取り消します。',
    TRIPLE + '二つ目を取り消します。二つ目の訂正を取り消します。',
])
def test_do_not_reconstruct_a_missing_ambiguous_or_conflicting_reason(note):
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
    comma = draft.replace('からと約束', 'から、約束').replace('から、と後から', 'からと')
    assert receive(text=comma) == receive()
    assert receive(text=comma.replace('穏やか', '平穏')) == receive()
    assert '不安' in receive(text=comma.replace('穏やかな気持ち', '不安'))
    assert receive(text=comma, category='家庭') == comma
    assert receive(text=comma, now=RECORD['memo'].replace('私', '同僚')) == comma
    assert receive(category='家庭') == draft
    assert receive(prior=RECORD['memo'].replace('当番', '係')) == draft
    assert receive(now=RECORD['memo'].replace('私', '同僚')) == draft
    assert receive(now=RECORD['memo'].replace('断りました', '断りませんでした')) == draft
    assert receive(note=reasons.replace('約束', '先約')) == draft
    attributed = draft.replace('一人で', '母が一人で')
    assert receive(note='母が' + reasons, text=attributed) == attributed
    assert receive(text=draft + 'そう言われました。') == draft + 'そう言われました。'


FOUR = '家で休みたかった'
FOUR_REASONS = TRIPLE.replace('三つあります', '四つあります') + f'四つ目は、{FOUR}からです。'


@pytest.mark.parametrize('ending, expected', [
    ('', (ONE, TWO, THREE, FOUR)),
    ('四つ目だけ撤回します。', (ONE, TWO, THREE)),
    ('４つ目を取り消します。三つ目を撤回します。', (ONE, TWO)),
    ('二つ目を撤回します。四つ目を取り消します。二つ目を直前に戻します。', (ONE, TWO, THREE)),
    ('四つ目を取り消します。今の取り消しを取り消します。', (ONE, TWO, THREE, FOUR)),
    ('よっつ目を撤回しました。' + REVISE, (NEW, TWO, THREE)),
])
def test_four_independent_reasons(ending, expected):
    check(FOUR_REASONS + ending, expected)


@pytest.mark.parametrize('ending', ['後者だけ取り消します。', '三つとも撤回します。', '五つ目だけ撤回します。'])
def test_ambiguous_list_instruction_is_not_guessed(ending):
    check(FOUR_REASONS + ending)


def test_remove_four_reasons_without_removing_the_decision():
    check(FOUR_REASONS + '４つとも取り下げます。', withdrawal=True)


@pytest.mark.parametrize('ending', ['撤回します。', 'これは取り消します。', 'それを取り下げました。', '今の理由を撤回します。'])
def test_withdraw_a_single_explanation_without_repeating_the_subject(ending):
    check(f'当番を断ったのは、{ONE}からです。' + ending, withdrawal=True)


@pytest.mark.parametrize('ending', ['撤回しますか？', '取り消しません。', 'それを撤回しそうです。'])
def test_dont_assume_the_meaning_of_an_uncertain_edit(ending):
    check(f'当番を断ったのは、{ONE}からです。' + ending)


@pytest.mark.parametrize('link', ['し、', 'のと、', 'ことと、', 'からです。それと、', 'からです。あと、',
                                  'からです。さらに、', 'からです。それに、'])
def test_only_the_remaining_explanation_reaches_the_next_record(link):
    note = f'当番を断ったのは、{ONE}{link}{THREE}からです。'
    check(note, (ONE, THREE))
    check(note + f'「{THREE}」だけ撤回します。', (ONE,))
    check(note + f'「{ONE}」だけ撤回します。', (THREE,))
    check(note + f'「{ONE}」ではなく、{NEW}からです。', (NEW, THREE))
    check(note + '「別の理由」だけ撤回します。')
    check(note + f'「{THREE}」だけ撤回します。今の撤回を取り消します。', (ONE, THREE))


def test_no_new_reason_starts_inside_a_destination_or_a_time():
    single = '母のところへ寄りたかった'
    check(f'当番を断ったのは、{single}からです。', (single,))
    many = f'当番を断ったのは、{ONE}し、{single}のと、{THREE}からです。'
    check(many, (ONE, single, THREE))
    check(many + f'「{single}」を撤回しました。', (ONE, THREE))
    check(many + '後者だけ撤回します。')
    check(many + f'「{single}」を撤回しますか？')


@pytest.mark.parametrize('note,remaining', [
    (f'当番を断ったのは、{ONE}からです。', ()),
    (f'当番を断ったのは、{ONE}し、{TWO}からです。', (TWO,)),
    (PAIR, (TWO,)), (TRIPLE, (TWO, THREE)),
])
def test_quoted_replacement_targets_the_current_words_only(note, remaining):
    updated = note + f'「{ONE}」を「{NEW}」に訂正します。'
    check(updated, (NEW, *remaining))
    check(updated + '今の訂正だけ取り消します。', (ONE, *remaining))
    check(updated + f'「{NEW}」の部分だけ撤回します。', remaining, withdrawal=not remaining)
    check(updated + f'「{ONE}」を撤回します。')
    check(updated + f'「{ONE}」を「{NEW}」に変更しました。')
    check(note + f'「{ONE}」を「母が{NEW}」に訂正します。')
    check(note + f'「{ONE}」を「{NEW}」に訂正しますか？')


@pytest.mark.parametrize('edit', [
    f'『{ONE}』を撤回します。', f'「{ONE}」を「母が{NEW}」に訂正します。',
    f'「{ONE}」を「{NEW}」に変更しません。', f'「{ONE}」の部分を撤回しますか？',
])
def test_unresolved_edits_never_reuse_the_original_as_a_current_reason(edit):
    check(f'当番を断ったのは、{ONE}からです。' + edit)


@pytest.mark.parametrize('ending', ['から', 'からです', 'からです。'])
def test_quoted_causal_ending_selects_only_the_current_personal_reason(ending):
    other = f'先輩が当番を断ったのは、{ONE}からです。'
    personal = '私が' + TRIPLE
    edit = f'「{ONE}{ending}」だけ取り消します。'
    check(other + personal + edit, (TWO, THREE))
    check(personal + edit + other, (TWO, THREE))
    check(personal + other + edit)
    check(other + personal + REVISE + edit)
    check(personal + edit + '今の取り消しを取り消します。', (ONE, TWO, THREE))
    check(personal + f'「{ONE}{ending}」ではなく、{NEW}からです。', (NEW, TWO, THREE))


@pytest.mark.parametrize('start', [
    f'当番を断ったのは、{ONE}からです。',
    f'当番を断ったのは、{ONE}し、{THREE}からです。「{THREE}から」だけ撤回します。',
])
def test_cited_causal_phrase_can_be_corrected_and_retracted(start):
    changed = start + f'「{ONE}からです」を「{NEW}から」に訂正します。'
    if 'し、' in start:
        # A shared から belongs to the second literal only.
        check(start, (ONE,))
        check(changed)
        return
    check(changed, (NEW,))
    check(changed + f'「{NEW}から」を取り下げます。', withdrawal=True)
    check(changed + f'「{NEW}からです」を取り下げます。')
    check(changed + f'「{ONE}からです」だけ撤回します。')


@pytest.mark.parametrize('suffix', ['からだ', 'からなんです', 'からではない', 'からではありません。', '。'])
def test_a_quoted_ending_must_itself_be_present_in_the_active_clause(suffix):
    check(PAIR + f'「{ONE}{suffix}」だけ撤回します。')
