"""A small present reaction remains small after a much stronger one."""
from dataclasses import replace
import json

import pytest

from test_emlis_joy_context import context, guide

_TASTE = dict(
    memo='今朝の紅茶、冷めたところがほんのり杏みたいで、ちょっとうれしかった。',
    event='昨日と同じ茶葉で紅茶をいれた。',
    previous='杏みたいな香りがうちでも出せた！うれしい！',
    action='紅茶の茶葉をいつもの倍にしてみた。')
_PRINT = dict(
    memo='活版の文字が端まで出て、少しだけ嬉しかった。',
    event='手作りの活版で文字を刷った。',
    previous='やっと活版で文字を刷れた！', action='机で文字をひとつずつ並べた。')
_STAMP = dict(
    memo='小さな消印の中に灯台が見えて、地味にうれしい。',
    event='ルーペで消印を見た。', previous='消印の図案に灯台があった！',
    action='灯台の切手と消印を揃えた。')


def _reading(**changes):
    return guide(*context(**dict(_TASTE, **changes))) or ''


@pytest.mark.parametrize('sample, degree', [(_TASTE, 'ちょっと'), (_PRINT, '少しだけ'), (_STAMP, '地味に')])
@pytest.mark.parametrize('single', [True, False])
def test_current_reaction_is_distinct_from_degree_of_an_event_or_previous_record(sample, degree, single):
    source, request = context(**sample, single=single)
    cue = guide(source, request)
    assert cue and degree in cue and 'ほんのり' not in cue
    assert ('前回は思考欄' in cue) != single
    assert not any(w in cue for w in ('杏', '茶葉', '消印', '文字', '活版', '灯台'))
    assert source == json.loads(request.material_json)


@pytest.mark.parametrize('changes', [
    dict(previous='昨日は同じ時間に電車に乗れた。', action='今朝は公園まで歩いた。'),
    dict(previous='紅茶をいれたのは母だそうだ。', action='母が杏の紅茶をいれた。'),
    dict(previous='友達が紅茶をいれた。', action='友達と茶葉を買った。'),
    dict(previous='杏の紅茶と同じ色だった。', action='誰かが紅茶の茶葉を選んだ。'),
    dict(previous='以前の記録では杏の紅茶をいれたと話した。', action='紅茶の茶葉を並べた。'),
])
def test_suppress_a_comparison_when_the_subject_or_speaker_is_not_shared(changes):
    assert '前回は思考欄' not in _reading(**changes)


@pytest.mark.parametrize('changes', [
    dict(strength='strong'), dict(strength='medium'), dict(same_day=True),
    dict(memo='冷めた紅茶がほんのり杏みたいで、うれしかった。'),
    dict(memo='妹が杏の紅茶をいれて、ちょっとうれしかった。'),
    dict(memo='杏みたいと言われるのが、ちょっとうれしかった。'),
    dict(memo='いつもより紅茶が冷めて、ちょっとうれしかったと思う。'),
    dict(memo='紅茶がいれられてちょっとうれしかった。というのは嘘。'),
    dict(memo='「紅茶がいれられてちょっとうれしかった」と友人が笑った。'),
    dict(memo='紅茶がいれられて少しうれしくなかった。'),
    dict(memo='腹が立ったふりをして、少しうれしかった。'),
    dict(memo='紅茶で、ちょっとうれしかった。'),
    dict(event='母が茶葉を選んだ。'), dict(event='今日中に茶葉を選ぶ予定だ。'),
    dict(event='例文を読んだ。'), dict(event='後でお茶をいれるつもり。'),
])
def test_unresolved_speaker_time_degree_and_ownership_require_full_reader(changes):
    assert '本人が目を留めた細部を一緒に' not in _reading(**changes)


@pytest.mark.parametrize('extra', [
    'prior_answers', 'current_answers', 'interpretation_corrections', 'user_frame_feedback',
    'watashi_map_reception', 'response_purpose', 'kokoro_comparison',
])
def test_no_override_of_additional_evidence(extra):
    source, request = context(**_TASTE)
    source[extra] = [{}]
    assert not guide(source, replace(request, material_json=json.dumps(source)))


@pytest.mark.parametrize('index', [0, 1])
def test_use_only_exact_bound_non_private_records(index):
    source, request = context(**_TASTE)
    data = json.loads(request.writer_material_json)
    data['records'][index]['active_fields'][0]['text'] = '別の記録'
    assert not guide(source, replace(request, writer_material_json=json.dumps(data)))
    current = source['current'] if not index else source['past_user_records'][0]['original']
    current['is_secret'] = True
    assert not guide(source, replace(request, material_json=json.dumps(source)))


def test_strong_previous_entry_does_not_override_current_degree():
    source, request = context(**_TASTE)
    prior = source['past_user_records'][0]['original']
    prior['emotion_details'][0]['strength'] = 'strong'
    data = json.loads(request.writer_material_json)
    data['records'][1]['metadata']['emotion_details'] = prior['emotion_details']
    prompt = guide(source, replace(request, material_json=json.dumps(source), writer_material_json=json.dumps(data)))
    assert 'ちょっと' in prompt and '前回は思考欄' in prompt


def test_no_single_joy_instruction_for_mixed_feelings():
    source, request = context(**_TASTE)
    entry = source['current']
    entry['emotions'].append('悲しみ')
    entry['emotion_details'].append(dict(type='悲しみ', strength='strong'))
    assert not guide(source, replace(request, material_json=json.dumps(source)))


def _with_gap(field, **kwargs):
    source, request = context(**dict(_TASTE, **kwargs))
    data = json.loads(request.writer_material_json)
    previous = data['records'][1]
    for slot, value in enumerate(previous['active_fields'], 1):
        value['field'] = slot
    previous['unknowns'] = [dict(scope='SOURCE_SCOPE', reason='UNSUPPORTED_OR_UNCERTAIN_SOURCE_SCOPE',
                                 parts=[dict(field=field, span=[0, 2])])]
    return source, replace(request, writer_material_json=json.dumps(data))


def test_previous_unresolved_action_cannot_hide_an_independent_thought():
    source, request = _with_gap(2)
    cue = guide(source, request)
    assert '前回は思考欄' in cue and 'ちょっと' in cue
    assert json.loads(request.writer_material_json)['records'][1]['unknowns']
    # Related nouns in an unresolved action alone cannot support the comparison.
    assert '前回は思考欄' not in (guide(*_with_gap(2, previous='机が届いた。')) or '')
    assert not guide(*_with_gap(1))


@pytest.mark.parametrize('field', ['conflicts', 'annotations', 'source_updates'])
def test_unknown_action_does_not_override_corrections(field):
    source, request = _with_gap(2)
    writer = json.loads(request.writer_material_json)
    writer['records'][1][field] = [{}]
    assert not guide(source, replace(request, writer_material_json=json.dumps(writer)))


@pytest.mark.parametrize('changes', [dict(long_entry=True), dict(eius_record_ids=('another',)),
                                     dict(eius_reread=True), dict(eius_context_json='{}')])
def test_unknown_action_does_not_widen_the_scope(changes):
    source, request = _with_gap(2)
    assert not guide(source, replace(request, **changes))


@pytest.mark.parametrize('memo', [
    'その人が紅茶を入れられて、ちょっとうれしかった。',
    '以前は紅茶をいれられて、ちょっとうれしかった。',
    '昨日は紅茶の味を試すことができず、誰かの代理で、ちょっとうれしかった。',
])
def test_older_or_uncertain_subject_keeps_other_readings(memo):
    assert '本人が目を留めた細部を一緒に' not in _reading(memo=memo)


def test_degree_scope_and_two_separate_activities():
    case = dict(memo='最後の音が昨日より長く響いて、ほんの少しうれしかった。',
                event='リコーダーの練習をした。',
                previous='音が出てうれしい。', action='リコーダーを吹いた。')
    cue = guide(*context(**case))
    assert 'ほんの少し' in cue and '前回は思考欄' in cue
    free = guide(*context(**case, single=True))
    assert 'ほんの少し' in free and '前回' not in free
    other = guide(*context(**dict(case, action='オルガンを弾いた。')))
    assert '前回は思考欄' not in other
    assert '前回は思考欄' not in guide(*_with_gap(2, **case))


def test_one_numeral_in_an_object_name_does_not_make_it_a_quantity():
    case = dict(memo='万年筆で細い線も引けて、少しうれしかった。',
                event='万年筆で小さな花を描いた。',
                previous='キャップの裏にも小さな星が彫ってあってうれしい！',
                action='届いた万年筆のキャップを外した。')
    assert '前回は思考欄' in guide(*context(**case))
    other = {k:v.replace('万年筆', '三時間') for k,v in case.items()}
    assert '前回は思考欄' not in guide(*context(**other))
