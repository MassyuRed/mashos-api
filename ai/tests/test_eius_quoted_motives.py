"""Only the currently stated motive can be disputed or replaced."""
import pytest

from emlis_choice_reason import read_choice_reason
from emlis_watashi_map_context import _current_choice
from test_eius_reason_withdrawals import RECORD, select

_CHOICE = _current_choice(RECORD)
_OLD = '一人で過ごしたかった'
_NEW = '次の演奏に備えたかった'
_KEEP = '電車の時間が重なった'
_SINGLE = f'当番を断ったのは、{_OLD}からです。'
_PAIR = f'当番を断った理由は二つです。一つ目は、{_OLD}からです。二つ目は、{_KEEP}からです。'
_JOINED = f'当番を断ったのは、{_OLD}し、{_KEEP}からです。'


@pytest.mark.parametrize('withdrawal', [
    f'「{_OLD}」は間違いです。', f'「{_OLD}」は違います。', f'「{_OLD}」という部分は誤りです。',
    f'「{_OLD}」の方は違う。', f'「{_OLD}」という理由だけを取り消します。',
])
def test_disowning_a_quoted_reason_never_sends_it_back_to_the_writer(withdrawal):
    for note in [_SINGLE, f'{_OLD}ので、私は当番を断りました。', f'当番を断りました。理由は、{_OLD}からです。']:
        assert read_choice_reason(_CHOICE, note + withdrawal) == (None, withdrawal)
        assert select(note + withdrawal) == []
    for note, remaining in [(_PAIR, _KEEP + 'からです。'), (_JOINED, _KEEP)]:
        assert read_choice_reason(_CHOICE, note + withdrawal) == (('当番を断った', _KEEP), remaining)
        assert select(note + withdrawal) == [remaining]


@pytest.mark.parametrize('edit, retained', [
    (f'「{_OLD}」ではなく「{_NEW}」です。', _NEW),
    (f'「{_OLD}」じゃなくて、「{_NEW}から」です。', _NEW + 'から'),
    (f'「{_OLD}」は誤りで、「{_NEW}からです。」', _NEW + 'からです。'),
    (f'「{_OLD}」の部分は間違いで「{_NEW}」でした。', _NEW),
])
def test_replacement_uses_only_literal_personal_words_in_the_original_slot(edit, retained):
    assert select(_SINGLE + edit) == [retained]
    for note, last in [(_PAIR, _KEEP + 'からです。'), (_JOINED, _KEEP)]:
        revised = note + edit
        active = retained + '\n' + last
        assert read_choice_reason(_CHOICE, revised) == (('当番を断った', (_NEW, _KEEP)), active)
        assert select(revised) == [active]
        assert select(revised + f'「{_NEW}」は違います。') == [last]
        assert select(revised + f'「{_OLD}」は違います。') == []
        assert select(revised + f'「{_NEW}」は違います。今の撤回を取り消します。') == [active]
        assert select(revised, current=dict(RECORD, category=['趣味'])) == []


@pytest.mark.parametrize('dispute', [
    f'「{_OLD}」は違いますか？', f'「{_OLD}」は間違いではありません。', f'「{_OLD}」は間違いかもしれない。',
    f'「{_OLD}」は誤りだと母が言いました。', f'「{_OLD}」は訂正します。',
    f'「{_OLD}」ではなく「母が{_NEW}」です。', f'「{_OLD}」ではなく「{_NEW}」と聞いた。',
    '「過ごしたかった」は誤りです。',
    f'「{_OLD}からだ」は間違いです。', f'「{_OLD}」ではなく「{_NEW}」ですか？',
    f'「{_OLD}」は違います。やっぱり違います。', f'「{_OLD}」は間違いです。今の訂正を取り消します。',
])
def test_no_partial_or_unresolved_edit_becomes_an_active_motive(dispute):
    for note in [_SINGLE, _PAIR]:
        assert read_choice_reason(_CHOICE, note + dispute) is None
        assert select(note + dispute) == []


def test_the_author_and_target_must_still_match():
    assert select(_PAIR + f'「{_OLD}」は誤りで、「{_KEEP}」です。') == []
    correction = f'「{_OLD}」は違います。'
    other = f'先輩が当番を断ったのは、{_OLD}からです。'
    assert select(other + '私が' + _PAIR + correction) == [_KEEP + 'からです。']
    assert select('私が' + _PAIR + other + correction) == []
    assert select(_PAIR.replace('当番', '案内') + correction) == []


@pytest.mark.parametrize('wish', [
    '町の人と話したかった', '同僚と話したくなかった', '先生と話したいと思った',
    '妹と話したくないと思った', '山田さんと話したかった', '同級生たちと話したかった',
])
def test_a_conversation_partner_is_not_the_speaker_of_a_report(wish):
    note = _PAIR.replace(_OLD, wish)
    assert select(note + f'「{wish}」は違います。') == [_KEEP + 'からです。']
    revised = _PAIR + f'「{_OLD}」ではなく「{wish}」です。'
    assert select(revised) == [wish + '\n' + _KEEP + 'からです。']


@pytest.mark.parametrize('unclear', [
    '姉が同僚と話したかった', '先生と話したかったと聞いた', '行くと話したかった', 'ありがとうと話したかった',
    '町の人と話したかったらしい', '妹と話したかったかもしれない', '「休む」と話したかった', '母は先生と話したかった',
    '先輩と話した', '仮に先生と話したかった', '行く予定だと話したかった',
])
def test_a_report_or_another_persons_intention_is_not_a_personal_wish(unclear):
    assert select(_PAIR + f'「{_OLD}」ではなく「{unclear}」です。') == []
