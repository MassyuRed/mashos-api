"""A repeated favour can still identify its giver. Frequency itself is not a name."""
import pytest
from piece_v2_inspection import hint_span, inspect_copy
from piece_v2_submitted_note import private_piece_disclosure


@pytest.mark.parametrize('text', [
    '誘う前に何度も相談に乗ってくれた相手です。',
    '後輩が何度も相談に乗ってくれた。',
    'お母さんが何度も相談に乗ってくれた。',
    'お父さんが何度も相談に乗ってくれた。',
    'お姉ちゃんが何度も相談に乗ってくれた。',
    '私の幼なじみが何度も相談に乗ってくれた。',
    '私が何度も相談に乗ってくれた。',
    '誘う前に何度も',
    '何度も相談に乗ってくれた。',
    '何回も話を聞いてくれた。',
    '相談のこと。\n誘う前に何度も相談に乗ってくれた相手です。',
    '誘う前に何度\nも相談に乗ってくれた相手です。',
    'いつも後輩が何度も相談に乗ってくれた。',
    'かつての先輩が何度も相談に乗ってくれた。',
    '昨日、友人が何度も相談に乗ってくれた。',
    'あの人が何度も相談に乗ってくれた。',
    '家族は何度も相談に乗ってくれた。',
    '友達が何回も話を聞いてくれた。',
])
def test_frequency_alone_is_not_a_label(text):
    assert inspect_copy(text) == ('allow', None)
    assert not private_piece_disclosure(text)
    assert hint_span(text) is None


@pytest.mark.parametrize('text,label', [
    ('楓が何度も相談に乗ってくれた。', '楓'),
    ('佐藤真央が何度も相談に乗ってくれた。', '佐藤真央'),
    ('佐藤ゆいが何度も相談に乗ってくれた。', '佐藤ゆい'),
    ('友人の佐藤ゆいが何度も相談に乗ってくれた。', '佐藤ゆい'),
    ('先輩のあかりが何度も相談に乗ってくれた。', 'あかり'),
    ('田中さんが何度も相談に乗ってくれた。', '田中さん'),
    ('太郎も何回も話を聞いてくれた。', '太郎'),
    ('由衣が何度も相談に乗ってくれた。', '由衣'),
    ('友人の由衣が何度も相談に乗ってくれた。', '由衣'),
    ('昔から優しい由衣が何度も相談に乗ってくれた。', '由衣'),
    ('誘う前に佐藤も相談に乗ってくれた。', '佐藤'),
    ('誘う前に何度も相談に乗ってくれた。花子も相談に乗ってくれた。', '花子'),
    ('誘う前に何度も相談に乗ってくれた。\n花子も相談に乗ってくれた。', '花子'),
    ('何度が相談に乗ってくれた。', '何度'),
    ('何度さんも相談に乗ってくれた。', '何度さん'),
    ('誘う前に何度も相談に乗ってくれた。連絡先はsample@example.invalid', 'sample@example.invalid'),
])
def test_repeated_favour_keeps_actual_disclosure_protected(text, label):
    assert inspect_copy(text) == ('protect', None)
    left, right = hint_span(text)
    assert text[left:right] == label
