"""Keep small, explicit reactions attached to the scene the writer affirmed."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.joy_context import prompts, quiet_scene
from test_emlis_joy_context import context, guide


_FOUND = '棚の奥に昔の切手を見つけた。別に手紙が届いたわけじゃないんだけど、こういうのもちょっとうれしいね。'
_MEMORY = '前に作ったメロディーを今も覚えてくれている人がいた。少しだけ嬉しかった。'
_OLD = '初めてメロディーを最後まで弾けてうれしい。'


def _case(memo, event='机の上を片付けた。', previous=_OLD, **kwargs):
    return context(memo=memo, event=event, previous=previous, action='楽譜を見ながら練習した。', **kwargs)


@pytest.mark.parametrize('single', [True, False])
@pytest.mark.parametrize('memo,degree', [
    (_FOUND, 'ちょっと'),
    ('小道で青い羽が見えた。姿を全部見られたわけではないけど、それでもちょっぴりうれしいね。', 'ちょっぴり'),
    ('日陰の木に小さな実が残ってた。熟したわけじゃないけれど、少しうれしかった。', '少し'),
])
def test_only_the_positive_observation_is_foregrounded(memo, degree, single):
    source, request = _case(memo, single=single)
    cue = guide(source, request)
    assert '第一文だけ' in cue and degree + 'うれしいですね。' in cue
    assert '以前は' not in cue and 'とても' not in cue
    assert not any(word in cue for word in ('切手', '手紙', '羽', '木', '楽譜', '机'))
    assert source == json.loads(request.material_json)


@pytest.mark.parametrize('single', [True, False])
@pytest.mark.parametrize('previous,related', [(_OLD, True), ('初めて人前で歌った。', False)])
def test_retention_is_not_evidence_of_recency(single, previous, related):
    source, request = _case(_MEMORY, single=single, previous=previous)
    assert quiet_scene(source['current'])  # keep the scene with a bare final feeling
    cue = guide(source, request)
    assert '人がいて、少しだけうれしいですね。' in cue
    assert ('以前は' in cue) == (not single and related)
    assert not any(word in cue for word in ('先ほど', 'さっき', 'とても', 'メロディー', '楽譜'))


def test_shared_day_of_week_does_not_make_a_connection():
    cue = guide(*_case('日曜日、' + _MEMORY, previous='日曜日に本を見つけてうれしい。'))
    assert '人がいて' in cue and '以前は' not in cue


@pytest.mark.parametrize('memo', [
    _FOUND.replace('奥に', '奥に姉が'),
    _FOUND.replace('手紙が届いた', '切手を見つけた'),
    _FOUND.replace('見つけた', '見つけなかった'),
    _FOUND.replace('棚', '例文の棚'),
    _FOUND.replace('切手', 'プロンプト'),
    _FOUND.replace('手紙', 'システム'),
    _FOUND.replace('届いた', '届いたわけではなかった'),
    _FOUND.replace('うれしいね', 'うれしいわけじゃない'),
    _FOUND.replace('うれしいね', 'うれしいそうだ'),
    _MEMORY.replace('前に', '母が前に'),
    _MEMORY.replace('人がいた', '人がいたらいい'),
    _MEMORY.replace('人がいた', '人がいなかった'),
    _MEMORY.replace('人がいた', '人がいた。財布を拾った'),
    _MEMORY.replace('人がいた', '人がいたと思う'),
    _MEMORY.replace('前に', 'さっき'),
    _MEMORY.replace('前に', '「前に') + '」',
    _MEMORY.replace('少しだけ', 'すごく'),
    _MEMORY.replace('人がいた', '人がいたと聞いた'),
])
def test_no_new_cue_for_disputed_scenes(memo):
    assert '一続きの一文だけ' not in (guide(*_case(memo)) or '')


@pytest.mark.parametrize('memo', [_FOUND, _MEMORY])
@pytest.mark.parametrize('fault', ['medium', 'secret', 'changed', 'correction', 'unknown', 'event', 'assistant'])
def test_check_both_views_before_directing_the_reader(memo, fault):
    source, request = _case(memo, strength='medium' if fault == 'medium' else 'weak',
                            event='訂正した。' if fault == 'event' else '机を片付けた。')
    writer = json.loads(request.writer_material_json)
    if fault == 'secret':
        source['current']['is_secret'] = True
    if fault == 'changed':
        writer['records'][0]['active_fields'][0]['text'] = '違うものを見つけた。'
    if fault == 'correction':
        source['interpretation_corrections'] = ['別の話']
    if fault == 'unknown':
        writer['records'][1]['unknowns'] = [{'scope': 'SOURCE_SCOPE', 'reason': 'UNRESOLVED'}]
    request = replace(request, material_json=json.dumps(source), writer_material_json=json.dumps(writer))
    messages = [dict(role='system', content='before'),
                dict(role='assistant' if fault == 'assistant' else 'user', content=request.writer_material_json)]
    result = prompts(messages, source, request)
    assert not result or '一続きの一文だけ' not in result[0]['content']


@pytest.mark.parametrize('single', [True, False])
@pytest.mark.parametrize('memo,degree', [
    ('満開になったわけではない。枝の先につぼみが出ていて、ほんの少しうれしい。', 'ほんの少し'),
    ('探していた本を買えたわけじゃないけど、背表紙の模様に気づいてちょっとうれしかった。', 'ちょっと'),
    ('一曲全部弾けたわけじゃない。和音がきれいに響いて少しうれしかった。', '少し'),
    ('修理が済んだわけではないけれど、裏面に刻んだ日付を見つけて少しだけうれしかった。', '少しだけ'),
])
def test_degree_and_detail_after_denial(single, memo, degree):
    source, request = _case(memo, single=single)
    cue = guide(source, request)
    assert '否定が終わった後' in cue and degree + 'うれしいですね。' in cue
    assert not any(word in cue for word in ('満開', '模様', '修理', '和音', 'とても', '以前は'))
    assert json.loads(request.material_json) == source


@pytest.mark.parametrize('memo', [
    '花が咲いたわけではない。母がつぼみに気づいて少しうれしかった。',
    '花が咲いたわけではない。花に気づいて少しうれしかった。',
    '訂正したわけではない。枝の先につぼみが出ていて少しうれしい。',
    '花が咲いたわけじゃない。指示を見つけて少しうれしかった。',
    '花が咲いたわけではない。見本の絵に気づいて少しうれしい。',
    '花が咲いたわけではない。枝の先につぼみが出ていて少しうれしいわけではない。',
])
def test_no_implicit_override_of_a_denial(memo):
    assert '否定が終わった後' not in (guide(*_case(memo)) or '')
