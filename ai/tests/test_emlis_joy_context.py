"""Synthetic checks for attribution, intensity, tentative conclusions and elapsed time."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.joy_context import prompts, receive
from cocolon_meaning_experience_engine.kokoro_history import SOURCE_CONTEXT_VERSION
from test_emlis_personal_detail import pair


_NOTE = 'その字のよさを分かってくれる人がいて、ちょっとうれしかった。'
_EVENT = '看板を見て友達が「ここがいいね」って。'
_PAST = '手書きの看板を一枚撮った。'
_COMPARISON = '先ほどは手書きの看板を撮りましたが、今日は友達と一緒でしたね。'


def context(memo=_NOTE, event=_EVENT, strength='weak', *, single=False, same_day=False,
            previous='文字の形が好きだな。', action=_PAST):
    source, request = pair(memo, event, previous, action)
    writer = json.loads(request.writer_material_json)
    writer['source_context_version'] = SOURCE_CONTEXT_VERSION
    for i, row in enumerate([source['current'], source['past_user_records'][0]['original']]):
        day = 12 if same_day or not i else 11
        row.update(created_at=f'2026-12-{day}T03:00:00Z', category=['趣味'])
        if not i:
            row['emotion_details'][0]['strength'] = strength
        writer['records'][i]['metadata'].update({k: row[k] for k in ('created_at', 'category', 'emotion_details')})
    if single:
        source.pop('past_user_records')
        writer['records'].pop()
        request = replace(request, eius_record_ids=())
    return source, replace(request, material_json=json.dumps(source), writer_material_json=json.dumps(writer))


def guide(source, request):
    messages = [dict(role='system', content='before'), dict(role='user', content=request.writer_material_json)]
    result = prompts(messages, source, request)
    assert messages[0]['content'] == 'before'
    if result:
        assert result[1] == messages[1]
        return result[0]['content']


@pytest.mark.parametrize('single', [True, False])
def test_intensity_without_new_sources(single):
    source, request = context(single=single)
    cue = guide(source, request)
    assert cue and '程度' in cue and ('以前' in cue) != single
    assert not any(word in cue for word in ('友達', '看板', '手書き'))
    assert json.loads(request.material_json) == source


@pytest.mark.parametrize('variant', [
    dict(strength='medium'), dict(strength='strong'), dict(memo='分かってくれる人がいてちょっとうれしくない。'),
    dict(memo='姉は「同じところがちょっとうれしい」と言っていた。'), dict(memo='今日はちょっとうれしい。'),
    dict(memo='好みが違うけれど、すごくうれしい。'), dict(event='看板の前で写真を撮った。'),
    dict(event='看板を見て「ここがいいね。'), dict(same_day=True),
    dict(event='「いいね」と言ったそうだ。', memo='同じところが好きだそうだ。少しうれしい。'),
])
def test_only_explicit_small_shared_joy(variant):
    assert not guide(*context(**variant))


@pytest.mark.parametrize('field', [
    'current_answers', 'prior_answers', 'interpretation_corrections', 'user_frame_feedback',
    'watashi_map_reception', 'response_purpose', 'kokoro_comparison',
])
def test_answers_comparisons_and_corrections_keep_their_own_author(field):
    source, request = context()
    source[field] = [{}]
    assert not guide(source, request)
    assert not receive(_COMPARISON, source, request)


@pytest.mark.parametrize('change', [
    dict(eius_context_json='{}'), dict(eius_reread=True), dict(eius_record_ids=('other',)),
    dict(writer_material_json=None), dict(long_entry=True),
])
def test_unavailable_or_different_source(change):
    source, request = context()
    assert not guide(source, replace(request, **change))


@pytest.mark.parametrize('position', [0, 1])
@pytest.mark.parametrize('field', ['created_at', 'memo_action', 'memo', 'category', 'emotion_details', 'is_secret'])
def test_check_both_views(position, field):
    source, request = context()
    row = source['past_user_records'][0]['original'] if position else source['current']
    row[field] = True if field == 'is_secret' else 'different'
    request = replace(request, material_json=json.dumps(source))
    assert not guide(source, request)
    assert not receive(_COMPARISON, source, request)


def test_first_time_requires_shared_activity():
    event = '今日は初めてギターの最後まで弾けた。'
    assert '初めて' in guide(*context('やった！', event, 'strong', action='ギターを少し弾いた。'))
    assert not guide(*context('やった！', event, 'strong'))
    assert not guide(*context('やった！', '弟が' + event, 'strong', action='ギターを少し弾いた。'))


def test_choice_is_tentative():
    assert 'かも' in guide(*context('青にして正解だったかも。', '窓に紙を貼った。', 'medium'))
    assert not guide(*context('青にして正解だった。', '窓に紙を貼った。', 'medium'))
    assert not guide(*context('青にして正解だったかも。', '窓に紙を貼った。', 'medium', single=True))


def test_a_reference_to_the_previous_day_needs_an_exclusive_detail():
    assert receive(_COMPARISON, *context()) == _COMPARISON.replace('先ほど', '以前')
    assert not receive(_COMPARISON, *context(same_day=True))
    assert not receive(_COMPARISON, *context(event='手書きの看板を一枚撮った。'))
    assert not receive(_COMPARISON, *context(previous='さっき写真を撮った。'))
    assert not receive('「' + _COMPARISON + '」という話ですね。', *context())
    assert not receive('先ほどは手書きの看板を撮りましたね。', *context())


def test_do_not_change_words_inside_a_quote():
    text = '「ここがいいね」という言葉に、あなたの感性が重なりましたね。'
    assert receive(text, *context()) == text.replace('あなたの', 'ご自身の')
    assert not receive(text.replace('いいね', 'いいですよね'), *context())
    quoted = '「あなたの看板が好き」という言葉が心に残ったのですね。'
    assert not receive(quoted, *context(event='友達が「あなたの看板が好き」って。'))


def test_an_admitted_draft_does_not_decide_for_the_writer():
    memo = 'きれいに刷れてうれしい。深緑の紙を選んで正解だったかも。'
    event = '深緑の紙に鳥を刷った。'
    first = '深緑の紙に鳥が映えますね。'
    draft = first + 'この色を選んで正解でしたね。'
    material = context(memo, event, 'medium', single=True)
    expected = first + '「深緑の紙を選んで正解だったかも」と感じられたのですね。'
    assert receive(draft, *material) == expected
    assert not receive(expected, *material)
    assert not receive(draft.replace('深緑', '青色'), *material)
    assert not receive(draft, *context(memo.replace('かも', ''), event, 'medium'))
    assert not receive(draft, *context('友達は' + memo, event, 'medium'))
    assert not receive(draft + 'また楽しみですね。', *material)
