"""Removing several stated reasons must not remove the others."""
import pytest

from emlis_choice_reason import read_choice_reason
from emlis_watashi_map_context import _current_choice
from test_eius_reason_withdrawals import RECORD, select

_CHOICE = _current_choice(RECORD)
_REASONS = ('友達に会いたかった', '家で休みたかった', '楽器を練習したかった', '本を読みたかった')
_HEADER = '当番を断った理由は四つです。'
_LIST = _HEADER + ''.join(k + 'つ目は、' + text + 'からです。' for k, text in zip('一二三四', _REASONS, strict=True))


@pytest.mark.parametrize('edit,kept', [
    ('一つ目と三つ目だけ撤回します。', [1, 3]),
    ('三つ目と一つ目の理由を取り下げます。', [1, 3]),
    ('２つ目と４つ目を取り消してください。', [0, 2]),
    ('一つ目、三つ目と四つ目を撤回しました。', [1]),
    ('一つ目と二つ目と三つ目だけを撤回します。', [3]),
])
def test_keep_only_the_literal_survivors(edit, kept):
    explanation = _LIST + edit
    alive = tuple(_REASONS[i] for i in kept)
    excerpts = '\n'.join(text + 'からです。' for text in alive)
    assert read_choice_reason(_CHOICE, explanation) == (
        ('当番を断った', alive[0] if len(alive) == 1 else alive), excerpts)
    assert select(explanation) == [excerpts]


@pytest.mark.parametrize('edit', [
    '一つ目と1つ目を撤回します。', '一つ目と五つ目を撤回します。', '前者と後者を取り下げます。',
    '二つ目か三つ目を撤回します。', '一つ目と三つ目を撤回したいです。', '一つ目と三つ目を撤回しますか？',
    '一つ目と三つ目を撤回します。違います。', '姉が一つ目と三つ目を撤回しました。',
    '一つ目と三つ目を撤回します。今の撤回を取り消します。', '一つ目と三つ目は撤回しません。',
])
def test_no_partial_application(edit):
    assert read_choice_reason(_CHOICE, _LIST + edit) is None
    assert select(_LIST + edit) == []
