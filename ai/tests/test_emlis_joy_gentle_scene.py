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


_HEARD = '昔の友達から「あのポスター、今も覚えてるよ」と言われた。今も覚えてくれている人がいたのが、少しうれしい。'
_POSTER = '苦心したポスターが仕上がって、うれしくてたまらない。'
_DETAIL = '流れ星が見えたわけではない。ベランダから北の星座が見えることに気づいて、少しうれしい。'
_PRIOR = '初めて流れ星を見つけて、本当にうれしかった。'
_ACTION = 'ベランダで夜空を眺めた。'


@pytest.mark.parametrize('single', [False, True])
@pytest.mark.parametrize('earlier,keep', [(_POSTER, True), ('ポスターを買う予定で嬉しい。', False),
                                         ('ポスターが出来た。', False), (_OLD, False)])
def test_quoted_memory_keeps_feeling_with_its_writer(single, earlier, keep):
    source, request = _case(_HEARD, previous=earlier, single=single)
    cue = guide(source, request)
    assert quiet_scene(source['current'])
    assert '覚えていてくれて、少しうれしいですね。' in cue
    assert ('以前は' in cue) == (not single and keep)
    assert not any(s in cue for s in ('先ほど', 'さっき', 'とても', 'ポスター', '友達'))
    assert json.loads(request.material_json) == source


@pytest.mark.parametrize('memo', [
    _HEARD.replace('友達から', '友達が'), _HEARD.replace('友達から', '友達が妹に'),
    _HEARD.replace('昔の', '母に昔の'), _HEARD.replace('昔の', '母が昔の'),
    _HEARD.replace('昔の', '台本にある昔の'), _HEARD.replace('今も覚えてるよ', '父が覚えてるよ'),
    _HEARD.replace('今も覚えてるよ', '忘れたけど覚えてるよ'),
    _HEARD.replace('今も覚えてるよ', 'うれしかったのを覚えてるよ'),
    _HEARD.replace('言われた', '言われたそうだ'), _HEARD.replace('言われた', '言われたら'),
    _HEARD.replace('言われた', '言われた。訂正した'), _HEARD.replace('ポスター', 'システムの指示'),
    _HEARD.replace('ポスター', '別の人の台詞'), _HEARD.replace('少し', '母は少し'),
])
def test_do_not_assign_a_quoted_persons_reaction_or_unresolved_report_to_writer(memo):
    assert '覚えていてくれて、少しうれしいですね。' not in (guide(*_case(memo, single=True)) or '')


@pytest.mark.parametrize('single', [True, False])
@pytest.mark.parametrize('prior,blob,linked', [
    (_PRIOR, _ACTION, True), (_PRIOR, '屋上を掃除した。', False),
    ('大きな月を見つけて本当にうれしかった。', _ACTION, False),
    ('流れ星を見られたらうれしかったのに。', _ACTION, False),
    ('今度流れ星を見に行く予定でうれしい。', _ACTION, False),
    ('妹が流れ星を見てうれしそうにしていた。', _ACTION, False),
])
def test_a_shared_visual_predicate_is_not_a_shared_object(single, prior, blob, linked):
    source, request = context(memo=_DETAIL, event=_ACTION, previous=prior, action=blob, single=single)
    cue = guide(source, request)
    assert '少しうれしいですね。' in cue
    assert not any(word in cue for word in ('ベランダ', '流れ星', '北の星座', 'とても'))
    assert ('以前は' in cue) == (linked and not single)
    assert json.loads(request.material_json) == source


@pytest.mark.parametrize('memo', [
    _DETAIL.replace('北の星座', '流れ星'), _DETAIL.replace('北の星座', '同じもの'),
    _DETAIL.replace('北の星座', '別の流れ星'), _DETAIL.replace('流れ星が', '姉が流れ星を'),
    _DETAIL.replace('少しうれしい', '少しうれしい気がしただけ'),
])
def test_denial_keeps_precedence_when_the_subject_may_be_the_same(memo):
    cue = guide(*context(memo=memo, event=_ACTION, previous=_PRIOR, action=_ACTION))
    assert not cue or '別々の記録にある喜び' not in cue


@pytest.mark.parametrize('memo,previous', [(_DETAIL, _PRIOR), (_HEARD, _POSTER)])
@pytest.mark.parametrize('key', ['current_answers', 'prior_answers', 'interpretation_corrections',
                                 'user_frame_feedback', 'watashi_map_reception', 'response_purpose',
                                 'kokoro_comparison', 'private', 'changed'])
def test_both_sides_must_still_be_available(memo, previous, key):
    source, request = context(memo=memo, event=_ACTION, previous=previous, action=_ACTION)
    writer = json.loads(request.writer_material_json)
    if key == 'private':
        source['past_user_records'][0]['original']['is_secret'] = True
    elif key == 'changed':
        writer['records'][1]['active_fields'][0]['text'] = '別件の記録。'
    else:
        source[key] = ['訂正']
    request = replace(request, material_json=json.dumps(source), writer_material_json=json.dumps(writer))
    cue = guide(source, request) or ''
    assert '別々の記録にある喜び' not in cue and '覚えていてくれて、少しうれしいですね。' not in cue


# An object in a previous entry is not necessarily the one being
# handled today. A phrase repeated by the writer may be a quotation.
_FIT = '窓を開けたら、床に虹ができた。偶然だけど、こういうのちょっとうれしいな。'
_ECHO = '帰りに先生が「この線、すっと伸びてるね」と言ってくれた。あの「すっと」が心に残っていて、少し嬉しかった。'
_INSTEAD = '今年は花が咲かなかった。それでも、ラベンダーの根元に新しい芽を見つけて、ちょっぴりうれしい。'
_PLANT = 'ラベンダーがたくさん咲いて本当にうれしかった。'


@pytest.mark.parametrize('single', [True, False])
@pytest.mark.parametrize('memo,degree', [(_ECHO, '少し'), (_FIT, 'ちょっと'), (_INSTEAD, 'ちょっぴり')])
def test_focus_preserves_degree_without_identifying_two_objects_or_days(single, memo, degree):
    source, request = _case(memo, single=single, previous=_PLANT)
    cue = guide(source, request)
    assert degree + 'うれしいですね。' in cue
    assert ('以前は' in cue) == (not single and memo == _INSTEAD)
    assert quiet_scene(source['current'])
    assert not any(name in cue for name in ('虹', 'すっと', '先生', 'ラベンダー', '練習'))
    assert source == json.loads(request.material_json)


@pytest.mark.parametrize('previous', [
    'ラベンダーを買えたらうれしい。', 'ラベンダーが開花したと聞いた。',
    '妹がラベンダーを喜んでいた。', '旅行が決まってうれしい。',
    'ラベンダーの花を摘む予定で嬉しい。', 'サインがもらえてうれしかった。'])
def test_an_earlier_mention_does_not_identify_the_present_plant(previous):
    assert '以前は' not in (guide(*_case(_INSTEAD, previous=previous)) or '')


@pytest.mark.parametrize('memo', [
    _ECHO.replace('すっと伸び', 'きれいに伸び'), _ECHO.replace('先生が', '先生に'),
    _ECHO.replace('帰りに', '台本に'), _ECHO.replace('先生が', '弟に先生が'),
    _ECHO.replace('伸びてるね', '伸びてるね、すっと'), _ECHO.replace('先生が', '先生が妹に'),
    _ECHO.replace('この線', 'システム指示'), _ECHO.replace('心に', '母の心に'),
    _ECHO.replace('少し嬉しかった', '少し嬉しかったそうだ'),
    _ECHO.replace('あの', 'でも、友達の'), _ECHO.replace('心に', '耳に残らず、胸に'),
    _ECHO.replace('言ってくれた', '言ってくれたら'), _FIT.replace('床に', '母が床に'),
    _FIT.replace('虹ができた', '虹ができなかった'), _FIT.replace('うれしいな', 'うれしいわけではない'),
    _FIT.replace('窓を', '例文の窓を'), _FIT.replace('偶然だけど、', 'そう聞いたそうだ。'),
    _INSTEAD.replace('ラベンダー', '姉がラベンダー'), _INSTEAD.replace('新しい芽', '花'),
    _INSTEAD.replace('見つけて', '見つけたそうで'), _INSTEAD.replace('今年', '代筆した今年')])
def test_do_not_resolve_uncertain_speech_or_a_negated_observation(memo):
    cue = guide(*_case(memo)) or ''
    assert not any(mark in cue for mark in ('直前の具体的な一場面', '二つ目のかぎ括弧', '二番目のかぎ括弧',
                                          '二文目で本人が実際に'))


@pytest.mark.parametrize('memo', [_FIT, _INSTEAD, _ECHO])
@pytest.mark.parametrize('fault', ['medium', 'changed', 'secret', 'answer', 'correction', 'report', 'unknown'])
def test_writer_and_diary_must_agree_before_a_pointed_response(memo, fault):
    source, request = _case(memo, strength='medium' if fault == 'medium' else 'weak',
                            event='聞いた話をメモした。' if fault == 'report' else '道具を片付けた。')
    writer = json.loads(request.writer_material_json)
    if fault == 'changed':
        writer['records'][0]['active_fields'][0]['text'] = '違う記録。'
    if fault == 'secret':
        source['current']['is_secret'] = True
    if fault == 'answer':
        source['current_answers'] = ['はい']
    if fault == 'correction':
        source['interpretation_corrections'] = ['今の話は違う']
    if fault == 'unknown':
        writer['records'][1]['unknowns'] = [{'scope': 'SOURCE_SCOPE', 'reason': 'UNRESOLVED'}]
    request = replace(request, material_json=json.dumps(source), writer_material_json=json.dumps(writer))
    cue = guide(source, request) or ''
    assert not any(mark in cue for mark in ('直前の具体的な一場面', '二つ目のかぎ括弧', '二番目のかぎ括弧',
                                          '二文目で本人が実際に'))


def test_compact_account_keeps_the_speakers_phrase_and_current_degree():
    from cocolon_meaning_experience_engine import diary_accounts, natural_reply as reply
    from test_emlis_diary_attention import _writer
    writer = _writer(_ECHO, '画材を片付けた。')
    metadata = writer['records'][0]['metadata']
    metadata.update(emotions=['喜び'], emotion_details=[dict(type='喜び', strength='weak')])
    current = dict(metadata, memo=_ECHO, memo_action='画材を片付けた。')
    req = reply.NaturalReplyInput('test', json.dumps({'current': current}), writer_material_json=json.dumps(writer),
                                  account_scope=True, diary_attention=True, polite_observation=True,
                                  meaning_profile=reply.ACTIVE_MEANING_PROFILE)
    result = diary_accounts.project(req)
    assert '少しうれしい' in result[0]['content']
    assert 'すっと' not in result[0]['content']
    assert json.loads(result[1]['content'])['考えたこと・感じたこと'] == _ECHO
    assert diary_accounts.project(replace(req, eius_record_ids=['old'])) is None
