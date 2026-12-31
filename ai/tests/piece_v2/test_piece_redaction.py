"""A server copy can only change the selected text of its own base."""
import asyncio
from hashlib import sha256

import pytest

from piece_v2_contract import PieceContractError
from piece_v2_redaction import (REPLACEMENTS, bind_request, replace_selected,
                                validate_selection)


def _selection(text, start, end, replacement='○○'):
    return dict(kind='memo', text_hash=sha256(text.encode()).hexdigest(),
                ranges=[dict(start=start, end=end, replacement=replacement)])


@pytest.mark.parametrize('value', sorted(REPLACEMENTS))
def test_same_spelling_only_selected_occurrence_is_hidden(value):
    text = '葵と🍡を買った。\n葵に言えた！'
    start = len(text[:text.rindex('葵')].encode('utf-16-le')) // 2
    assert replace_selected(text, _selection(text, start, start+1, value)) == (
        '葵と🍡を買った。\n' + value + 'に言えた！')


@pytest.mark.parametrize('text,offset', [
    ('🌄', 1), ('は\u3099', 1), ('✌️', 1), ('🍀🌸', 3),
    ('👨‍👩‍👧', 2), ('👨‍👩‍👧', 3), ('👋🏽', 2), ('🇯🇵', 2),
    ('ｶﾞ', 1), ('1️⃣', 1),
])
def test_refuse_split_visible_character(text, offset):
    with pytest.raises(PieceContractError):
        replace_selected(text, _selection(text, 0, offset))
    assert replace_selected(text, _selection(text, 0, len(text.encode('utf-16-le'))//2)) == '○○'


@pytest.mark.parametrize('start,end,value', [
    (-1, 1, '…'), (1, 1, '…'), (2, 1, '…'), (False, 1, '…'), (0, True, '…'),
    (1, 22, '…'), (0, 1, '自由文'), (0, 1, ['…']), (1, 2, '○○'), (0, 1, '○○\n'),
])
def test_no_silent_changes_for_invalid_selection(start, end, value):
    with pytest.raises(PieceContractError):
        replace_selected('元 の文', _selection('元 の文', start, end, value))


def test_unsorted_overlaps_limit_noops_and_stale_text():
    text = '友人と食べた'
    a, b, c = (_selection(text, i, j)['ranges'][0] for i, j in [(0, 2), (1, 3), (3, 5)])
    change = _selection(text, 0, 2)
    for ranges in ([], [a, b], [c, a], [a, a], [dict(a, text='別の本文')], [a]*65):
        with pytest.raises(PieceContractError):
            validate_selection(dict(change, ranges=ranges))
    with pytest.raises(PieceContractError):
        replace_selected(text, _selection(text, 0, 2, '友人'))
    with pytest.raises(PieceContractError) as err:
        replace_selected('家族と食べた', change)
    assert err.value.code == 'PIECE_HASH_MISMATCH'


def test_no_external_override_of_record_source():
    change = _selection('帰り道', 0, 1)
    change.update(kind='saved', id='22222222-1111-1111-1111-111111111111', version=1)
    with pytest.raises(PieceContractError) as err:
        asyncio.run(bind_request(dict(redaction=change, source_ref={}, requested_format=None,
                                      visual_selection={}), 'owner'))
    assert err.value.code == 'PIECE_REQUEST_INVALID'
