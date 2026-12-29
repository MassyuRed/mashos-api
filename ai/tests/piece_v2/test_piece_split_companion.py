"""A line break must not turn an unlabelled companion into two ordinary words."""

import pytest
from piece_v2_submitted_note import private_note_details, saved_submitted_note
from test_b05_diary_meeting import _request


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('words', [
    '三角\n晴代と旅行。',
    '三角\r\n晴代と旅行。',
    '三角晴代\nと旅行。',
    '三角　晴代と映画。',
    '三角\n晴代とご飯。',
    '三角\n晴代と一緒に出かける。',
    '阿部\nえりと遊ぶ。',
    'ミ\nカに会えるといいな。',
    'み\nきと遊ぶ。',
    '友達のミ\nカと映画。',
    'ミ\nカと話した。',
])
def test_name_split_inside_a_companion_phrase(words, tier):
    memo = 'もうすぐ休み。' + words
    assert private_note_details(memo)
    assert saved_submitted_note(_request(memo, None, tier).source) is None


@pytest.mark.parametrize('words', [
    '明日\n家族と旅行。',
    '来週\n友達と映画。',
    '友\n達に会えるといいな。',
    '家族\nとご飯。',
    '友だち\nと遊ぶ。',
    '明日\n両親と食事。',
])
def test_named_relationship_survives_the_same_line_break(words):
    memo = 'もうすぐ休み。' + words
    assert not private_note_details(memo)
    note = saved_submitted_note(_request(memo, None, 'free').source)
    assert note is not None
    assert note.body_blocks == tuple(memo.splitlines())
