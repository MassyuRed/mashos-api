"""Keep the owner of an explicit choice distinct from a conversation partner."""
import pytest

from emlis_choice_reason import read_choice_reason
from emlis_watashi_map_context import _current_choice
from test_eius_reason_withdrawals import RECORD, select


_CHOICE = _current_choice(RECORD)
_OLD = '一人で過ごしたかった'
_KEEP = '電車の時間が重なった'
_SINGLE = f'当番を断ったのは、{_OLD}からです。'
_PAIR = f'当番を断った理由は二つです。一つ目は、{_OLD}からです。二つ目は、{_KEEP}からです。'


@pytest.mark.parametrize('record,original,edit,action,reason', [
    ('休日だったので、私は当直を引き受けた。', '当直を引き受けました。理由は、今月の仕事が少なかったからです。',
     '「今月の仕事が少なかった」は誤りです。正しくは、新人に教えたかったからです。', '当直を引き受けた', '新人に教えたかった'),
    ('担当が交代したので、私は設営を断った。', '設営を断ったのは、自分の担当ではなかったからです。',
     '「自分の担当ではなかった」ではありません。正しくは、前の担当者と話したかったからです。', '設営を断った', '前の担当者と話したかった'),
])
def test_old_reason_can_be_retracted_without_becoming_a_new_reason(record, original, edit, action, reason):
    row = dict(memo=record, category=['仕事'])
    text = original + edit
    literal = reason + 'からです。'
    assert read_choice_reason(_current_choice(row), text) == ((action, reason), literal)
    assert select(text, record=row) == [literal]
    assert select(text, record=row, current=dict(row, category=['生活'])) == []
    assert select(text + f'「{reason}」は誤りです。', record=row) == []


@pytest.mark.parametrize('reason', [
    '今週の予定が多かった', '先月の仕事量が少なかった', '残業が多かった',
    '今月の自分の仕事が少なかった', '私の仕事が多かった', 'その日の予約が多かった',
    '前の担当者と話したかった', '新しい担当の方と話したくなかった',
    '責任者と話したいと思った', '当時の先生と話したかった', '以前の上司と話したくないと思った',
    '前任者と話したかった', '次の担当者と話したかった', '先月の仕事の量が多かった',
])
def test_revision_is_bound_to_one_slot_and_literal_wording(reason):
    replacement = f'「{_OLD}」は違います。正確には、{reason}からです。'
    text = _PAIR + replacement
    keep = _KEEP + 'からです。'
    literal = reason + 'からです。\n' + keep
    assert read_choice_reason(_CHOICE, text) == (('当番を断った', (reason, _KEEP)), literal)
    assert select(text) == [literal]
    assert select(text + f'「{reason}」だけ撤回します。') == [keep]
    assert select(text + f'「{_OLD}」だけ撤回します。') == []
    assert select(text.replace('当番', '案内')) == []
    assert select(text.replace('断った', '引き受けた')) == []
    assert select(text + '今の訂正を取り消します。') == [_OLD + 'からです。\n' + keep]


@pytest.mark.parametrize('reason', [
    '母の仕事が少なかった', '姉の今月の仕事が少なかった', '担当者の予定が多かった', '先生は先週の仕事が少なかった',
    '先輩が仕事が多かった', '新人の仕事が多かった', '私が思うに仕事が多かった', '残業が多かったらしい',
    '仕事が少なかったのではなかった', '仕事が少なかったと聞いた', '仕事が多かったはず', 'もしも仕事が多かった',
    '前の担当者が話したかった', '前の担当者も話したかった', '前の担当者は弟と話したかった',
    '弟が前の担当者と話したかった', '担当者と話したかったと聞いた', '前の担当者と話したかったらしい',
    '先生が責任者と話したいと思った', '仮に担当者と話したかった', '前の担当者と話した',
    '「前の担当者」と話したかった', '担当者だと話したかった', '次の担当者になると話したかった',
    '今のままでいいと話したかった', '相談するなら前の担当者と話したかった', '引き受けると話したかった',
])
def test_report_or_unknown_owner_is_not_the_writers_motive(reason):
    note = _SINGLE + f'「{_OLD}」は違います。正しくは、{reason}からです。'
    assert read_choice_reason(_CHOICE, note) is None
    assert select(note) == []


@pytest.mark.parametrize('first,second', [
    ('今月の仕事が少なかった', '今月の仕事が多かった'),
    ('新しい担当者と話したかった', '新しい担当者と話したくなかった'),
])
def test_two_incompatible_claims_are_not_jointly_presented(first, second):
    text = _PAIR.replace(_OLD, first).replace(_KEEP, second)
    assert read_choice_reason(_CHOICE, text) is None
    assert select(text) == []


def test_same_volume_on_different_days_is_not_a_contradiction():
    today, yesterday = '今日の仕事が少なかった', '昨日の仕事が多かった'
    note = _PAIR.replace(_OLD, today).replace(_KEEP, yesterday)
    assert select(note) == [note]


def test_a_superseded_duty_is_only_a_reference_and_is_not_reactivated():
    row = dict(memo='担当が変わったので、私は当番を断った。', category=['仕事'])
    choice = _current_choice(row)
    old = '当番を断ったのは、自分の担当ではなかったからです。'
    revised = old + '「自分の担当ではなかった」は違います。正しくは、責任者と話したかったからです。'
    assert read_choice_reason(choice, old) is None
    assert select(revised, record=row) == ['責任者と話したかったからです。']
    for note in [revised + '今の訂正を取り消します。', revised.replace('「自分の担当ではなかった」', '「自分の担当だった」'),
                 revised.replace('責任者と', '姉が責任者と'), revised.replace('当番', '当直'),
                 revised.replace('断った', '引き受けた'), revised.replace('責任者と話したかった', '自分の担当だった')]:
        assert read_choice_reason(choice, note) is None
        assert select(note, record=row) == []


def test_do_not_rewrite_a_workload_already_stated_in_the_diary():
    row = dict(memo='今月の仕事が多かったので、私は当番を断った。', category=['仕事'])
    note = _SINGLE + f'「{_OLD}」は違います。正しくは、今月の仕事が少なかったからです。'
    assert _current_choice(row)
    assert read_choice_reason(_current_choice(row), note) is None
    assert select(note, record=row) == []
