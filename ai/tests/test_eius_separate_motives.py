"""A choice can have two purposes, only one of which is withdrawn."""
import pytest

from emlis_choice_reason import _reason
from emlis_interpretation_updates import select_explanations
from emlis_watashi_map_context import _current_choice


RECORD = dict(memo='来客の予定が入ったので、私は当番を断りました。', category=['仕事'])
HEADER = '当番を断った理由は二つあります。'
FIRST = '家族との約束を守りたかったからです。'
SECOND = '休む時間がなかったからです。'
ORDERED = HEADER + '一つ目は、' + FIRST + '二つ目は、' + SECOND
OTHER = '母が当番を断ったのは、授業があったからです。'
MINE = '私が当番を断ったのは、' + FIRST


def expect(note, reason=None, literal=None, record=RECORD):
    choice = _current_choice(record)
    assert choice
    actual = _reason(choice, note)
    if reason:
        assert actual == (choice[0] + 'を' + choice[3], reason)
    else:
        assert actual is None
    history = [dict(input_id='matched', original=record)]
    row = dict(input_id='matched', explanation=note)
    result = select_explanations(record, history, [row])
    assert [r['explanation'] for r in result] == ([literal] if literal else [])
    assert row['explanation'] == note
    if literal:
        assert literal in note
        assert select_explanations(dict(record, category=['家庭']), history, [row]) == []


@pytest.mark.parametrize('label', ['一つ目', 'ひとつ目', '前者', '１つ目の理由', '「家族との約束を守りたかった」の方'])
@pytest.mark.parametrize('suffix', ['だけ取り消します。', 'は、撤回しました。', 'を取り下げてください'])
def test_only_the_first_was_withdrawn(label, suffix):
    expect(ORDERED + '訂正、' + label + suffix, '休む時間がなかった', SECOND)


@pytest.mark.parametrize('label', ['二つ目', '後者', '２つ目の理由', 'もう一つの理由', '「休む時間がなかった」'])
@pytest.mark.parametrize('suffix', ['だけ取り消します。', 'を撤回します。', 'は取り下げます'])
def test_only_the_second_was_withdrawn(label, suffix):
    expect(ORDERED + label + suffix, '家族との約束を守りたかった', FIRST)


def test_both_still_belong_to_the_same_decision():
    for note in (ORDERED, ORDERED.replace('二つあります。', '2つ。\n').replace('一つ目', '１つ目').replace('二つ目', '２つ目'),
                 MINE + 'もう一つは' + SECOND):
        expect(note, ('家族との約束を守りたかった', '休む時間がなかった'), note)
    expect(MINE + 'もう一つの理由は' + SECOND + '後者を取り消します。', '家族との約束を守りたかった', MINE)
    expect(MINE + 'もう一つの理由は' + SECOND + '前者を取り下げました。', '休む時間がなかった', SECOND)


@pytest.mark.parametrize('note', [
    ORDERED + '両方取り下げてください。', ORDERED + 'どちらも撤回します。', ORDERED + '二つとも取り消します。',
    ORDERED + '一つ目は取り消すかもしれません。', ORDERED + '一つ目も違うかな。', ORDERED + '一つ目は取り消すか考えています。',
    ORDERED + '母が一つ目の理由を取り消した。', ORDERED + '「後者を取り消します」と言われました。',
    ORDERED + '後者を取り消します。訂正、前者です。', ORDERED + '三つ目を取り消します。',
    ORDERED + '「一人になりたかった」を取り消します。', ORDERED + '一つ取り消します。',
    ORDERED.replace('当番', '受付'), ORDERED.replace('断った', '断らなかった'), ORDERED.replace('断った', '引き受けた'),
    ORDERED.replace('一つ目', '二つ目'), ORDERED.replace(SECOND, FIRST), ORDERED.replace(FIRST, '母が' + FIRST),
    ORDERED.replace(FIRST, 'あかりは' + FIRST), ORDERED.replace(SECOND, '友達が休みたかったからです。'),
    ORDERED.replace(SECOND, '後輩に休む時間がなかったからだそうです。'),
    ORDERED.replace(FIRST, '家族との約束を守りたかったかもしれないからです。'),
    ORDERED.replace(SECOND, '休む時間がなかったからではありません。'),
    ORDERED.replace(FIRST, '「休みたかった」と言っていたからです。'),
    ORDERED.replace(SECOND, 'そのためです。'), ORDERED.replace('当番', '母が当番'),
    OTHER, OTHER + OTHER, OTHER + MINE.removeprefix('私が'), MINE + MINE, OTHER + MINE.replace('私', '妹'),
    OTHER + MINE.replace('断った', '引き受けた'), MINE + OTHER + 'やっぱり違います。',
    '「' + OTHER + MINE + '」と書いてありました。', OTHER + MINE.replace('私が', '自分の母が'),
])
def test_no_reason_is_restored_by_position_alone(note):
    expect(note)


@pytest.mark.parametrize('who', ['母', '先輩', '後輩', '山田さん', '友達'])
@pytest.mark.parametrize('writer_first', [True, False])
def test_only_explicit_first_person_in_two_speakers(who, writer_first):
    other = OTHER.replace('母', who)
    note = MINE + other if writer_first else other + MINE
    expect(note, '家族との約束を守りたかった', MINE)


@pytest.mark.parametrize('action', ['断った', '断らなかった', '引き受けた', '引き受けなかった'])
def test_choice_polarity_is_preserved(action):
    record = dict(RECORD, memo='別の仕事が入ったので、私は当番を' + action + '。')
    expect(ORDERED.replace('断った', action) + '後者を取り消します。', '家族との約束を守りたかった', FIRST, record)


@pytest.mark.parametrize('link', ['のと、', 'のと', 'ことと、'])
def test_two_linked_causes_in_one_sentence(link):
    note = '当番を断ったのは、先約があった' + link + '無理をしたくなかったからです。'
    expect(note, ('先約があった', '無理をしたくなかった'), note)
    expect(note + '「先約があった」だけ取り消します。', '無理をしたくなかった', '無理をしたくなかった')
    expect(note + '前者を取り下げます。', '無理をしたくなかった', '無理をしたくなかった')
    expect(note + '後者を撤回します。', '先約があった', '先約があった')
    expect(note.replace('先約', '母が先約'))
    expect(note.replace('無理', '父が無理'))
    expect(note.replace('無理', '疲れていたのと、無理'))
    expect(note.replace('先約があった', '無理をしたかった'))
    expect(note + '「違う」を取り消します。')


@pytest.mark.parametrize('verb,polite', [('買った', '買いました'), ('買わなかった', '買いませんでした'),
                                         ('選んだ', '選びました'), ('見送った', '見送りました')])
def test_another_purpose_may_survive_even_when_the_decision_was_negative(verb, polite):
    record = dict(memo=f'予備の電池が手元にあったので、私は録音機を{polite}。', category=['趣味'])
    note = f'録音機を{verb}理由は二つあります。一つ目は、講義を聞き直したかったからです。二つ目は、手持ちの機材を使いたかったからです。'
    expect(note + '一つ目を取り下げます。', '手持ちの機材を使いたかった', '手持ちの機材を使いたかったからです。', record)


def test_unknown_labels_and_unrelated_lists_do_not_change_other_context():
    note = '一つ目は嬉しかった。二つ目は悔しかった。'
    row = dict(input_id='matched', explanation=note)
    assert select_explanations(RECORD, [dict(input_id='matched', original=RECORD)], [row]) == [row]
