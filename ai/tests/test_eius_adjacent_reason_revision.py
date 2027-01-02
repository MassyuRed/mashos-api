"""A denial followed by its replacement edits exactly one reason in this note."""
import pytest

from emlis_choice_reason import read_choice_reason
from emlis_watashi_map_context import _current_choice
from test_eius_reason_withdrawals import RECORD, select

_CHOICE = _current_choice(RECORD)
_OLD = '家で休みたかった'
_NEW = '妹に会いたかった'
_LAST = '発表を見たかった'
_OTHER = '夕方の予定が入った'
_SINGLE = f'当番を断ったのは、{_OLD}からです。'
_LIST = f'当番を断った理由は二つあります。一つ目は、{_OLD}からです。二つ目は、{_OTHER}からです。'
_JOINED = f'当番を断ったのは、{_OLD}し、{_OTHER}からです。'
_SWAP = f'「{_OLD}」は違います。正しくは、{_NEW}からです。'
_AGAIN = f'「{_NEW}」は間違いでした。実際は、{_LAST}からです。'


@pytest.mark.parametrize('edit, literal', [
    (_SWAP, _NEW + 'からです。'),
    (f'「{_OLD}」だけは違います。正しくは、{_NEW}からです。', _NEW + 'からです。'),
    (f'「{_OLD}」の部分は誤りです。正確には{_NEW}からです。', _NEW + 'からです。'),
    (f'「{_OLD}」という理由は間違いです。\n正しくは、{_NEW}から。', _NEW + 'から。'),
    (f'「{_OLD}」ではありません。実際は、{_NEW}からなんです。', _NEW + 'からなんです。'),
    (f'「{_OLD}」じゃないです。正しくは「{_NEW}」です。', _NEW),
    (f'「{_OLD}」は違う。正しくは「{_NEW}からです。」', _NEW + 'からです。'),
])
def test_link_only_the_persons_next_reason_to_the_named_slot(edit, literal):
    for head in [_SINGLE, f'{_OLD}ので、私は当番を断りました。', f'私は当番を断りました。理由は、{_OLD}からです。']:
        assert read_choice_reason(_CHOICE, head + edit) == (('当番を断った', _NEW), literal)
        assert select(head + edit) == [literal]
    for head, retained in [(_LIST, _OTHER + 'からです。'), (_JOINED, _OTHER)]:
        note = head + edit
        assert read_choice_reason(_CHOICE, note) == (('当番を断った', (_NEW, _OTHER)), literal + '\n' + retained)
        assert select(note) == [literal + '\n' + retained]
        assert select(note, current=dict(RECORD, category=['趣味'])) == []


@pytest.mark.parametrize('first', [_SWAP, f'「{_OLD}」ではなく「{_NEW}からです。」です。'])
def test_another_correction_targets_the_latest_words_only(first):
    row = _LIST + first + _AGAIN
    assert select(row) == [_LAST + 'からです。\n' + _OTHER + 'からです。']
    assert select(row + '今の訂正を取り消します。') == [_NEW + 'からです。\n' + _OTHER + 'からです。']
    assert select(row + f'「{_LAST}」は誤りです。') == [_OTHER + 'からです。']
    assert select(row + f'「{_OLD}」は誤りです。') == []
    assert select(row + _AGAIN) == []
    assert select(row + '今の撤回を取り消します。') == []


def test_the_other_slot_can_change_between_two_edits():
    replace = f'「{_OTHER}」は違います。正確には、荷物の受取があったからです。'
    note = _LIST + _SWAP + replace + _AGAIN
    assert select(note) == [_LAST + 'からです。\n荷物の受取があったからです。']
    assert select(note + '二つ目の理由の訂正を取り消します。') == [_LAST + 'からです。\n' + _OTHER + 'からです。']
    assert select(note + '一つ目を最初の理由に戻します。') == [_OLD + 'からです。\n荷物の受取があったからです。']


@pytest.mark.parametrize('suffix', [
    f'正しくは、母が{_NEW}からです。', '正しくは、同僚に言われたからです。',
    f'正しくは、{_NEW}からですか？', f'正しくは、{_NEW}からだそうです。',
    f'正しくは、今は{_NEW}からです。', f'正しくは、{_NEW}からかもしれません。',
    f'先輩の話です。正しくは、{_NEW}からです。', f'正しくは、{_NEW}からです。別の日の話です。',
    f'正しくは「{_NEW}」と妹が言いました。', f'正しくは、{_OTHER}からです。',
    '正しくは、断りませんでした。', '正しくは、別の仕事が入ったからです。',
    f'正しくは、係を引き受けたのは、{_NEW}からです。',
])
def test_never_promote_a_guess_another_speaker_or_a_reason_about_a_different_choice(suffix):
    note = _LIST + f'「{_OLD}」は違います。' + suffix
    assert read_choice_reason(_CHOICE, note) is None
    assert select(note) == []


def test_only_a_matching_explicit_denial_qualifies():
    note = _SINGLE + f'「{_OLD}」ではありません。'
    assert read_choice_reason(_CHOICE, note) == (None, f'「{_OLD}」ではありません。')
    assert select(note) == []
    assert select(note + f'正しくは、先輩が{_NEW}からです。') == []
    assert select(_SINGLE + _SWAP.replace(_OLD, '休みたかった')) == []
    assert select(_SINGLE + _SWAP.replace(_OLD, _OLD + 'からだ')) == []
    assert select(_SINGLE + _SWAP.replace(_OLD, _OLD + 'からです。')) == [_NEW + 'からです。']
    assert select(_SINGLE.replace('当番', '案内') + _SWAP) == []
    assert select('姉が' + _SINGLE + '私が' + _SINGLE + _SWAP) == [_NEW + 'からです。']
    assert select('私が' + _SINGLE + '姉が' + _SINGLE + _SWAP) == []


@pytest.mark.parametrize('tail', [
    'だけではありません。', 'だけじゃないです。',
    f'だけではなく「{_NEW}」です。', f'だけじゃないです。正しくは「{_NEW}」です。',
])
def test_not_only_does_not_retract_the_quoted_reason(tail):
    note = _LIST + f'「{_OLD}」' + tail
    assert read_choice_reason(_CHOICE, note) is None
    assert select(note) == []
