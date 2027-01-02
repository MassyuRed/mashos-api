"""A reaction can follow the scene in a second sentence."""
from dataclasses import replace
import json

import pytest

from test_emlis_joy_context import context, guide


_SCENE = {
    'memo': '虫眼鏡で見たら、花びらの中にも模様があった。ちょっとうれしい。',
    'event': '庭で水仙の鉢を日に当てた。',
    'previous': '育ててきた水仙、ようやく咲いた！うれしい！',
    'action': '庭で水仙の写真を撮った。',
}
_CUE = '二つの思考欄'


def _guide(**changes):
    return guide(*context(**dict(_SCENE, **changes))) or ''


@pytest.mark.parametrize('degree', ['ちょっと', 'ほんの少し', 'ちょっぴり', '少しだけ'])
def test_a_scene_and_distinct_reaction_can_recall_a_prior_joy(degree):
    memo = _SCENE['memo'].replace('ちょっと', degree)
    source, request = context(**dict(_SCENE, memo=memo))
    cue = guide(source, request)
    assert _CUE in cue and degree + 'うれしい' in cue
    assert all(term not in cue for term in ('水仙', '花びら', '虫眼鏡', '模様'))
    assert json.loads(request.material_json) == source
    assert _CUE not in _guide(single=True, memo=memo)


@pytest.mark.parametrize('changes', [
    dict(event='庭で薔薇の鉢を日に当てた。'),
    dict(previous='初めて満開の薔薇を見られてうれしい！'),
    dict(action='庭で薔薇の写真を撮った。'),
    dict(event='公園で別の花の写真を撮った。', previous='公園で薔薇が咲いてうれしい！', action='公園で薔薇の写真を撮った。'),
    dict(event='昨日の写真を拡大した。', previous='昨日の写真がきれいでうれしい！', action='昨日の写真を印刷した。'),
    dict(event='三時間の作業を終えた。', previous='三時間の作業ができてうれしい！', action='三時間の作業をした。'),
    dict(previous='水仙がやっと咲いたらうれしいかも。'),
    dict(previous='水仙が咲いたのがうれしくない。'),
    dict(previous='水仙が咲いてうれしいと妹が言った。'),
    dict(previous='「水仙が咲いてうれしい」と聞いた。'),
    dict(previous='水仙が咲いた。'),
    dict(previous='水仙が咲いた！うれしい。というのは嘘。'),
    dict(action='母が水仙の鉢を買った。'),
    dict(memo='窓から見たら開いていた。ちょっとうれしい。やっぱり違う。'),
    dict(memo='窓から見たら開いていた。少しうれしそうだった。'),
    dict(memo='窓から見たら開いていた。母が少しうれしそうだった。'),
    dict(memo='窓から見たら開いていた。少しうれしいかもしれない。'),
    dict(memo='窓から見たら開いていた。少しうれしくなかった。'),
    dict(event='妹が水仙に水をやった。'),
    dict(strength='strong'), dict(strength='medium'), dict(same_day=True),
])
def test_a_shared_word_alone_or_conflicting_source_cannot_license_history(changes):
    assert _CUE not in _guide(**changes)


@pytest.mark.parametrize('key', [
    'prior_answers', 'current_answers', 'interpretation_corrections', 'user_frame_feedback',
    'watashi_map_reception', 'response_purpose', 'kokoro_comparison',
])
def test_never_supersede_a_more_complete_reading(key):
    source, request = context(**_SCENE)
    source[key] = [{}]
    assert _CUE not in (guide(source, replace(request, material_json=json.dumps(source))) or '')


@pytest.mark.parametrize('index', [0, 1])
def test_exact_public_sources_only(index):
    source, request = context(**_SCENE)
    data = json.loads(request.writer_material_json)
    data['records'][index]['active_fields'][1]['text'] = '別の活動'
    assert _CUE not in (guide(source, replace(request, writer_material_json=json.dumps(data))) or '')
    current = source['current'] if not index else source['past_user_records'][0]['original']
    current['is_secret'] = True
    assert _CUE not in (guide(source, replace(request, material_json=json.dumps(source))) or '')


def test_current_action_is_not_an_extra_reason_for_joy():
    cue = _guide(single=True, memo='絵筆で細い線も引けて、少しうれしかった。', event='絵筆で葉の絵を描いた。')
    assert '行動欄の出来事を喜びの理由に加えません' in cue
    assert '少しうれしい' in cue and '細い線' not in cue and '葉の絵' not in cue


def test_when_the_object_is_missing_the_action_can_supply_it():
    cue = _guide(single=True, memo='新しい絵筆で細く描けて、少しうれしかった。', event='新しい絵筆で葉の輪郭を描いた。')
    assert '行動欄の出来事を喜びの理由に加えません' not in cue
    assert '少しうれしい' in cue


def test_the_previous_action_cannot_replace_the_stated_joy():
    cue = _guide(memo='水彩筆で細い線も引けて、少しうれしかった。', event='水彩筆で葉の絵を描いた。',
                 previous='水彩筆を使えた！うれしい！', action='新品の水彩筆を箱から出した。')
    assert '別の動作と入れ替えません' in cue
    assert '水彩筆' not in cue and '少しうれしい' in cue


def test_one_short_noun_does_not_enable_the_earlier_comparison():
    cue = _guide(memo='絵筆で細い線も引けて、少しうれしかった。', event='絵筆で葉の絵を描いた。',
                 previous='絵筆を使えた！うれしい！', action='新品の絵筆を箱から出した。')
    assert '以前の話には触れず' in cue
    assert '別の動作と入れ替えません' not in cue


def test_observed_change_keeps_the_scene_even_if_the_reaction_is_a_separate_sentence():
    case = dict(memo='水槽の金魚の背中が白くなってた。ちょっとうれしい。', event='餌をやった。',
                previous='水槽の金魚に初めて模様ができた！うれしい。', action='写真を撮った。')
    assert '本人の思考欄' in _guide(**case, single=True)
    assert _CUE in _guide(**case)
    assert _CUE not in _guide(**dict(case, previous='水槽に新しい魚が増えた。うれしい。'))
    assert _CUE not in _guide(**dict(case, memo='水槽の金魚の背中が白くなったらいいな。ちょっとうれしい。'))
