"""A correction or withdrawal belongs to one reason, person and action."""
import pytest

import emlis_interpretation_updates as updates
from emlis_choice_reason import _reason
from emlis_watashi_map_context import _current_choice


RECORD = dict(memo='別の仕事が入ったので、私は当番を断りました。', category=['仕事'])
FIRST = '当番を断ったのは、友達に会いたかったからです。'
SECOND = '案内を引き受けたのは、新しいことを試したかったからです。'
REVISED = '当番を断ったのは、一人で過ごしたかったからです。'
SHORT = '当番の方は、一人で過ごしたかったからです。'
DROP = '当番の理由は取り消します。'
OTHER = '案内の説明だけを撤回します。'


def select(note, *, record=RECORD, current=None):
    original = dict(id='note', input_id='prev', revision=6, explanation=note)
    history = [dict(input_id='prev', original=record)]
    selected = updates.select_explanations(current or record, history, [original])
    assert original['explanation'] == note
    assert updates.guards(selected) == ([['note', 6]] if selected else [])
    return [r['explanation'] for r in selected]


@pytest.mark.parametrize('note, retained', [
    (FIRST + SECOND + OTHER + '訂正、' + REVISED, REVISED),
    (SECOND + FIRST + '訂正、' + SHORT + OTHER, SHORT),
    (SECOND + OTHER + FIRST + '正確には、' + REVISED, REVISED),
    (FIRST + SECOND + DROP + '訂正、' + REVISED + OTHER, REVISED),
    (FIRST + SECOND + '案内を引き受けた理由だけは取り下げます。' + '訂正、' + SHORT, SHORT),
    (REVISED + SECOND + '案内の理由を取り消した。', REVISED),
    (FIRST + SECOND + '訂正、' + REVISED + '案内の理由は撤回します。', REVISED),
    (SECOND + REVISED + '案内の説明だけ取り消してください。', REVISED),
    (SECOND + REVISED + '訂正、案内の理由は取り下げてほしいです。', REVISED),
    (SECOND + '案内の理由を撤回してください。' + REVISED, REVISED),
])
def test_only_the_still_confirmed_reason_is_read_again(note, retained):
    assert _reason(_current_choice(RECORD), note) == ('当番を断った', '一人で過ごしたかった')
    assert select(note) == [retained] and retained in note
    assert select(note, current=dict(RECORD, category=['家庭'])) == []


@pytest.mark.parametrize('note', [
    FIRST + DROP, FIRST + '当番を断った理由は取り消します。', DROP,
    FIRST + SECOND + DROP, FIRST + SECOND + OTHER + DROP,
    FIRST + SECOND + '訂正、' + SHORT + DROP,
    FIRST + SECOND + DROP + '訂正、' + SHORT, FIRST + SECOND + DROP + REVISED,
    FIRST + SECOND + '案内を断った理由を取り消します。',
    FIRST + SECOND + '別の案内の説明を取り下げます。', FIRST + SECOND + OTHER + OTHER,
    FIRST + SECOND + DROP + '訂正、' + REVISED.replace('断った', '引き受けた'),
    FIRST + SECOND + DROP + '訂正、' + REVISED.replace('一人で', '母が'),
    FIRST + SECOND + DROP + '正確には、その理由は家にいたかったからです。',
    FIRST + SECOND + '「当番の理由を取り消します」と言われた。',
    FIRST + SECOND + '当番の理由は取り消したらしいです。',
    FIRST + '当番の理由を取り消すか迷っています。',
    FIRST + '当番の理由は取り消します。今はまだ説明できません。',
    FIRST + SECOND + '案内の理由だけ取り消してください。' + '当番の理由は撤回しました。',
    FIRST + SECOND + '案内の理由を取り下げてほしいと母に言われました。',
    FIRST + SECOND + '案内の理由を取り下げてほしいかもしれません。',
])
def test_a_withdrawal_never_restores_a_stale_or_ambiguous_motive(note):
    assert not _reason(_current_choice(RECORD), note)
    assert select(note) == []


ASK = '先輩から受付を頼まれた。後輩から案内を頼まれた。'
BOTH = '先輩から受付を頼まれた。後輩から受付を頼まれた。'
NAMED = '南さんから受付を頼まれた。北さんから案内を頼まれた。'
SOURCE = '一人で準備を進めたかったからです。'


@pytest.mark.parametrize('requests, left, right', [
    (ASK, '先輩の方は', '後輩の方は'),
    (BOTH, '先輩の依頼は', '後輩の依頼は'),
    (ASK, '先輩からのお願いは、', '後輩からのお願いは、'),
    (NAMED, '南さんのほうは', '北さんのほうは'),
    (ASK, '受付の方は', '案内の方は'),
    (ASK, '受付は', '案内は'),
    (ASK, '受付だけ', '案内だけ'),
    ('先輩から会場の片付けを頼まれた。後輩から受付を頼まれた。', '会場の片付けは', '受付は'),
    (NAMED, '南さんからの依頼だけ', '北さんからの依頼だけ'),
])
def test_separately_named_replies_cannot_be_swapped(requests, left, right):
    original = dict(memo=requests + left + '断った。' + right + '引き受けた。', category=['仕事'])
    for reply in (left + '引き受けた。' + right + '断った。', right + '断った。' + left + '引き受けた。',
                  left + '断らなかった。' + right + '引き受けた。', left + '断った。', ''):
        assert not select(SOURCE, record=original, current=dict(original, memo=requests + reply))
    same = dict(original, memo=requests + right + '引き受けました。' + left + '断りました。')
    assert select(SOURCE, record=original, current=same) == [SOURCE]


@pytest.mark.parametrize('change', [
    '後輩の依頼は取り消された。', '後輩の方だけ取り下げられた。', '後輩の分だけ辞退した。',
    '案内の依頼はキャンセルになった。', '受付の方は撤回された。',
    '案内だけ辞退しました。', '受付はキャンセルになった。', '後輩からのお願いは撤回された。',
])
def test_partial_cancellation_changes_an_otherwise_identical_scene(change):
    original = dict(memo=ASK, category=['仕事'])
    now = dict(original, memo_action=change)
    assert select(SOURCE, record=original, current=now) == []
    assert select(SOURCE, record=now, current=original) == []
    assert select(SOURCE, record=original, current=dict(original, memo_action='返事は明日にする。')) == [SOURCE]


@pytest.mark.parametrize('then, now', [
    ('案内は辞退した。', '案内は辞退しなかった。'),
    ('受付は取り消された。', '受付は取り消されなかった。'),
    ('案内だけキャンセルした。', '案内だけキャンセルする予定だ。'),
])
def test_cancellation_stem_does_not_confirm_whether_it_happened(then, now):
    original = dict(memo=ASK, memo_action=then, category=['仕事'])
    assert select(SOURCE, record=original, current=dict(original, memo_action=now)) == []
