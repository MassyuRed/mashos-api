"""A second selected feeling has a degree but may have no recorded cause."""
from dataclasses import replace
import json

import pytest

from cocolon_meaning_experience_engine.observation_focus import focus_messages, receive_focus
from test_emlis_diary_alignment import request_for
from test_emlis_combined_answer_reception import _replay
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_q2_application import run


_MEMO = '細い線が端まで残ってうれしい。'
_ACTION = '試しに一枚刷った。'


def _input(memo=_MEMO, action=_ACTION, *, joy='weak', other='悲しみ', level='strong', reverse=False):
    request = request_for(memo, action)
    source = json.loads(request.material_json)
    writer = json.loads(request.writer_material_json)
    moods = ['喜び', other]
    details = [dict(type=other, strength=level), dict(type='喜び', strength=joy)]
    if reverse:
        moods.reverse()
        details.reverse()
    for entry in (source['current'], writer['records'][0]['metadata']):
        entry.update(emotions=moods, emotion_details=details)
    return replace(request, material_json=json.dumps(source), writer_material_json=json.dumps(writer))


def _guide(request):
    messages = [dict(role='system', content='ordinary'), dict(role='user', content=request.writer_material_json)]
    result = focus_messages(messages, request)
    assert result[1:] == messages[1:]
    assert receive_focus('返事です。', result) == '返事です。'
    return result[0]['content']


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('joy,level,first,second', [
    ('weak', 'strong', '少しうれしい', '大きな悲しみ'),
    ('strong', 'weak', 'とてもうれしい', '少しの悲しみ'),
    ('medium', 'medium', 'うれしい', '悲しみ'),
])
def test_strength_belongs_to_each_feeling_not_field_order(reverse, joy, level, first, second):
    cue = _guide(_input(joy=joy, level=level, reverse=reverse))
    assert first in cue and second in cue and cue.index(first) < cue.index(second)
    assert '理由' in cue and '結び' in cue
    assert '細い線' not in cue and '刷った' not in cue
    if joy == level:
        assert not any(t in cue for t in ('とても', '強い', '少し', '大きな'))


def test_the_text_can_name_the_sadness_instead():
    cue = _guide(_input('小さな売店が閉まって寂しかった。', '駅で電車を待った。'))
    assert 'とても寂しかった' in cue and '少しの喜び' in cue


@pytest.mark.parametrize('other', ['不安', '怒り', '平穏'])
def test_unnamed_feeling_need_not_be_sadness(other):
    cue = _guide(_input(action='', other=other))
    assert '少しうれしい' in cue and '悲し' not in cue
    assert ('穏やか' if other == '平穏' else other) in cue


@pytest.mark.parametrize('change', [
    dict(memo='紙いっぱいに広がってうれしくなかった。'),
    dict(memo='紙いっぱいに広がってうれしい。余白がなくて悲しい。'),
    dict(memo='妹が最後までできてうれしい。'),
    dict(memo='最後までできて、少しうれしかった。'),
    dict(action='「悲しかった」と聞いた。'),
    dict(action='もう一緒に刷れなくなるのは寂しい。'),
    dict(action='初めて刷ったけど、さっきのは訂正。'),
    dict(memo='この線が残ったらうれしい。'),
    dict(level='unknown'), dict(other='自己理解'), dict(other='喜び'),
])
def test_leave_other_speakers_explicit_degrees_and_second_explanations_to_full_writer(change):
    assert _guide(_input(**change)) == 'ordinary'


@pytest.mark.parametrize('field', [
    'current_answers', 'prior_answers', 'past_user_records', 'interpretation_corrections',
    'user_frame_feedback', 'response_purpose', 'watashi_map_reception', 'kokoro_comparison',
])
def test_does_not_replace_a_more_informed_reply(field):
    request = _input()
    material = dict(json.loads(request.material_json), **{field: [{}]})
    assert _guide(replace(request, material_json=json.dumps(material))) == 'ordinary'


@pytest.mark.parametrize('field', ['memo', 'memo_action', 'emotion_details', 'created_at', 'category', 'is_secret'])
def test_current_authorized_view_must_match(field):
    request = _input()
    material = json.loads(request.material_json)
    material['current'][field] = True if field == 'is_secret' else 'changed'
    assert _guide(replace(request, material_json=json.dumps(material))) == 'ordinary'


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_save_and_reopen_without_supplying_a_reason_for_the_second_feeling(tier, natural_questions, qdb, monkeypatch):
    user, key, _, _ = natural_questions(tier=tier, memo=_MEMO)
    details = [dict(type='悲しみ', strength='strong'), dict(type='喜び', strength='weak')]
    assert 'code' not in qdb.query(
        "update public.emotions set memo_action=$2,category=$3,emotions=$4,emotion_details=$5 where id=$1",
        [key, _ACTION, ['趣味'], ['悲しみ', '喜び'], json.dumps(details)])
    reply = '細い線が端まで残って、少しうれしいのですね。大きな悲しみも伝わってきました。'
    calls = []
    owner = _replay(monkeypatch, reply, calls)
    owner.natural_questions_enabled = False
    saved = run(owner.start(user, key))
    assert saved['state'] == 'COMPLETED' and run(owner.get(user, key)) == saved
    assert saved['current_observation']['text'] == reply
    material, = calls
    assert material['records'][0]['metadata']['emotion_details'] == details


@pytest.mark.parametrize('tail', ['', '片づけたとき、大きな悲しみを感じたのですね。', '大きな悲しみも伝わってきて、心に届きました。',
                                  '書いてくださった大きな悲しみも届きました。'])
def test_do_not_locate_the_second_feeling_in_the_action_or_claim_it_was_described(tail):
    from cocolon_meaning_experience_engine.observation_voice import respectful_observation
    request = _input(action='道具を片づけた。')
    first = '細い線が端まで残って、少しうれしいんですね。'
    assert respectful_observation(first + tail, request, initial=True) == first + '大きな悲しみも伝わってきました。'
    assert respectful_observation(first + tail, request, initial=False) == first + tail


def test_never_copy_the_object_of_the_named_loss_to_the_other_feeling():
    from cocolon_meaning_experience_engine.observation_voice import respectful_observation
    request = _input('お店が閉まって悲しかった。', '港から船に乗った。')
    first = 'お店が閉まって、とても悲しかったんですね。'
    added = '船に乗った際に感じた喜びも伝わってきました。'
    assert respectful_observation(first + added, request, initial=True) == first + '少しうれしい気持ちもあるのですね。'
    direct = first + 'うれしい気持ちも少しあったのですね。'
    assert respectful_observation(direct, request, initial=True) == direct
