"""The same intention may explain two different replies without establishing its outcome."""
import pytest

from analysis_cumulative_service import map_projection_for_plan
from test_analysis_ordinary_structures import _choices_for_view, _recorded_pairs


SHIFTS = (
    ('上司に休日出勤を頼まれた。後輩が自分の希望を言えるように', '返事を保留した。'),
    ('上司に休日出勤を頼まれた。後輩が自分の希望を言えるように', '後輩が予定を確認したいと伝えた後で、引き受けた。'),
)
TASKS = (
    ('先輩に受付を頼まれた。新人に考える時間を残したかったので', '返事を保留した。'),
    ('同僚から当番を頼まれた。新人に考える時間を残したかったので', '新人が断った後で、引き受けた。'),
)


@pytest.mark.parametrize('joined', [True, False])
@pytest.mark.parametrize('entries', [SHIFTS, TASKS])
def test_writer_and_other_speaker_are_distinct_in_text_and_chart(entries, joined):
    notes = tuple((memo + '、' + action, '') for memo, action in entries) if joined else entries
    assert not _recorded_pairs(notes, 'reply_explanation')
    saved = _choices_for_view('reply_purpose', notes)
    plus, brief = map_projection_for_plan(saved, 'plus')
    premium, detail = map_projection_for_plan(saved, 'premium')
    edge, = saved['edges']
    assert edge['explanation'] == saved['overview']['summary'] == saved['overview']['primary_structures'][0]['description']
    assert edge['label'] == '返事に共通する目的'
    assert plus['edges'] == premium['edges'] and all(not n['context'] for n in plus['nodes'])
    assert [n['title'] for n in plus['nodes']] == ['返事を保留した', '引き受けた']
    for (memo, action), node in zip(entries, premium['nodes'], strict=True):
        assert node['explanation'] == memo + '、' + action
        assert node['context'] == ['行動の目的', memo.split('。')[1].removesuffix('ので')]
        assert node['context'][1] in node['explanation']
    if entries == SHIFTS:
        assert '後輩が自分の希望を言えるようにしたい' in brief
        assert '後輩が予定を確認したいと伝えた後で、あなたは引き受けました。' in brief
        assert 'あなたが引き受けたのは、後輩が予定を確認したいと伝えた後です。' in detail
        assert 'どちらも後輩が自分の希望を言えるようにするためでした。' in detail
        assert premium['nodes'][1]['title'] == '後輩が予定を確認したいと伝えた後で、あなたは引き受けた'
        assert not any(t in brief + detail for t in ('予定を確認した後', '確認を促した', '希望を言えました'))
    else:
        assert '新人に考える時間を残したい' in brief
        assert '先輩に受付を頼まれたとき、返事を保留しました。' in detail
        assert '同僚から当番を頼まれたとき、あなたが引き受けたのは、新人が断った後です。' in detail
        assert '新人が断った後で、あなたは引き受けた' in premium['nodes'][1]['title']
    assert map_projection_for_plan(saved, 'plus') == (plus, brief)
    saved['nodes'][1]['explanation'] = saved['nodes'][0]['explanation']
    assert map_projection_for_plan(saved, 'premium') == map_projection_for_plan(saved, 'plus')


@pytest.mark.parametrize('first,second', [
    ('残したくて', '残したかったから'), ('残すために', '残したかったので'), ('確保したくて', '確保するために'),
])
def test_different_connectives_retain_each_original_span(first, second):
    notes = (
        (f'母に買い物を頼まれた。妹に考える時間を{first}、返事を保留した。', ''),
        (f'父に掃除を頼まれた。妹に考える時間を{second}、妹が返事をしてから、断った。', ''),
    )
    saved = _choices_for_view('reply_purpose', notes)
    premium, body = map_projection_for_plan(saved, 'premium')
    assert 'あなたが断ったのは、妹が返事をしてからです。' in body
    assert all(n['context'][1] in text for n, (text, _) in zip(premium['nodes'], notes, strict=True))


def test_waiting_for_someone_to_say_they_want_to_check_is_not_a_confirmed_schedule():
    memo = '先輩に休日出勤を頼まれた。後輩が自分で予定を確認したいと言えるように、'
    notes = ((memo + '返事を保留した。', ''), (memo + '後輩が自分で予定を確認したいと言えたのを見届けてから、引き受けた。', ''))
    saved = _choices_for_view('reply_purpose', notes)
    premium, body = map_projection_for_plan(saved, 'premium')
    assert '確認したいと言えたのを見届けてから' in body and '確認した後' not in body
    assert all(n['context'] == ['行動の目的', '後輩が自分で予定を確認したいと言えるように'] for n in premium['nodes'])


@pytest.mark.parametrize('sentence', [
    '後輩に自分の希望を言えるように、引き受けた。',
    '後輩が自分の希望を言えるといいな。引き受けた。',
    '後輩が自分の希望を言えたので、引き受けた。',
    '後輩が自分の希望を言えるように、同僚が断った後で、引き受けた。',
    '後輩が自分の希望を言えるように、後輩が断りそうだったので、引き受けた。',
    '後輩が自分の希望を言えるように、後輩が断った後で、先輩が引き受けた。',
    '後輩が自分の希望を言えるように、後輩が断った後で、引き受けようと思った。',
    '後輩が自分の希望を言えるように、後輩が断った後で、引き受けたらしい。',
    '後輩が自分の希望を言えるように、後輩が断った後で、別の仕事を引き受けた。',
    '後輩が自分の希望を言えるように、後輩が引き受けた。',
    '後輩が自分の希望を言えるように、いったん返事を保留しました。',
    '後輩が自分の希望を言えるように、返事を一度保留した。',
    '新人が自分の希望を言えるように、引き受けた。',
    '後輩が断りやすいように、引き受けた。',
    '後輩が断った後で、引き受けた。',
])
def test_do_not_borrow_a_purpose_or_a_reply_from_a_different_person_or_scene(sentence):
    other = ('上司に休日出勤を頼まれた。' + sentence, '')
    assert not _recorded_pairs((SHIFTS[0], other), 'reply_purpose')


@pytest.mark.parametrize('quote', ['「予定を確認したい」', '「自分で予定を確認してから返事をしたい」'])
def test_a_direct_quote_belongs_to_the_speaker_without_assuming_any_follow_through(quote):
    memo, _ = SHIFTS[1]
    second = (memo + f'、後輩が{quote}と言ったのを聞いてから、私は引き受けた。', '')
    saved = _choices_for_view('reply_purpose', (SHIFTS[0], second))
    premium, detail = map_projection_for_plan(saved, 'premium')
    assert f'後輩が{quote}と言ったのを聞いてから' in detail
    assert f'後輩が{quote}と言ったのを聞いてから、あなたは引き受けた' == premium['nodes'][1]['title']
    assert '予定を確認した後' not in detail


@pytest.mark.parametrize('quote', ['「予定を確認したい', '予定を確認したい」', '「明日は休むと決めた」'])
def test_unsupported_or_unclosed_quotes_do_not_establish_a_sequence(quote):
    memo, _ = SHIFTS[1]
    second = (memo + f'、後輩が{quote}と伝えた後で、引き受けた。', '')
    assert not _recorded_pairs((SHIFTS[0], second), 'reply_purpose')
