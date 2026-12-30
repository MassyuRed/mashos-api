"""Keep only an independently supported opening when the comparison is unusable."""
import json
from types import SimpleNamespace

import pytest

from cocolon_meaning_experience_engine.observation_voice import polite_text, respectful_observation


POINT = '自分から分担を頼めたことがうれしかった'
OPENING = '仕事の場面で、' + POINT + 'のですね。'
PLAIN = '以前は一人で進めていましたが、今回は役割を決めて進めることができた。'
MEMO = '今日は資料を二人で読み直した。早く終わったことより、今回は' + POINT + '。'


def request_for(memo=MEMO, *, active=None, role='ORIGINAL_INPUT', strength='medium', **extra):
    meta = dict(category=['仕事'], emotions=['喜び'], created_at='2026-12-30T10:00:00+00:00',
                emotion_details=[dict(type='喜び', strength=strength)])
    prior = dict(original=dict(memo='昨日は一人で確認した。'))
    source = dict(current=dict(meta, memo=memo, memo_action=''), past_user_records=[prior])
    source.update(extra)
    field = dict(source_role=role, field_path='memo', text=memo if active is None else active)
    writer = dict(records=[dict(scope='CURRENT_INPUT', metadata=meta, active_fields=[field]),
                           dict(scope='PAST_RECORD')])
    return SimpleNamespace(material_json=json.dumps(source), writer_material_json=json.dumps(writer))


def test_history_comparison_does_not_erase_the_original_appraisal():
    reply = OPENING + '\n\n' + PLAIN + '今の気持ちが伝わってきます。'
    assert polite_text(reply) is None
    assert respectful_observation(reply, request_for(), initial=True) == OPENING
    complete = OPENING + '以前は一人で確認していたのですね。'
    assert respectful_observation(complete, request_for(), initial=True) == complete
    other = '今日は自分で楽譜を選べたことが嬉しかった'
    assert respectful_observation(other + 'んですね。' + PLAIN, request_for(other), initial=True) == other + 'んですね。'


@pytest.mark.parametrize('change', [
    dict(memo='今日は一人で確認した。', past_user_records=[dict(original=dict(memo=MEMO))]),
    dict(memo='「' + MEMO + '」と同僚が言った。'),
    dict(memo='同僚の話。' + MEMO),
    dict(memo='後輩はこう続けた。' + MEMO),
    dict(memo=MEMO.replace('自分から', '同僚が自分から')),
    dict(memo=MEMO.replace('頼めた', '頼めなかった')),
    dict(memo=MEMO + 'やっぱり違う。'),
    dict(memo=MEMO.replace('今回は', '以前は')),
    dict(memo=MEMO.replace('分担', '交代')),
    dict(strength='weak'), dict(strength='strong'), dict(active='別の記録。'),
    dict(role='USER_ANSWER'), dict(current_answers=[dict(text='交代の話です。')]),
    dict(interpretation_corrections=[dict(text='違います。')]),
    dict(watashi_map_reception={'map': 'present'}), dict(past_user_records=[]),
])
def test_missing_binding_or_contradiction_keeps_the_original_fallback(change):
    result = respectful_observation(OPENING + PLAIN, request_for(**change), initial=True)
    assert result != OPENING and '役割を決めて' not in result


def test_no_other_topic_or_address_and_no_correction_response():
    req = request_for()
    wrong = OPENING.replace('仕事', '学習')
    assert respectful_observation(wrong + PLAIN, req, initial=True) != wrong
    assert respectful_observation(OPENING + PLAIN, req, initial=False) != OPENING
    req.eius_context_json = '[{"record":2}]'
    assert respectful_observation(OPENING + PLAIN, req, initial=True) != OPENING
    req.eius_context_json = None
    req.recipient_display_name_call = 'そらさん'
    assert respectful_observation(OPENING + PLAIN, req, initial=True) != OPENING


@pytest.mark.parametrize('extra', [
    dict(response_purpose={'stage': 'PRE_QUESTION'}),
    dict(initial_observation_follow={'excerpt': POINT}),
    dict(records=[dict(scope='PAST_RECORD')]),
])
def test_writer_boundaries_still_apply(extra):
    req = request_for()
    req.writer_material_json = json.dumps(dict(json.loads(req.writer_material_json), **extra))
    assert respectful_observation(OPENING + PLAIN, req, initial=True) != OPENING
