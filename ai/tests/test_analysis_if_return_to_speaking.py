"""A request to be heard after two changes of speaker belongs to the writer."""
from dataclasses import replace
import json

import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_reflection_context import RELEVANT_ANSWER, RELEVANT_ID, UNRELATED_ANSWER, saved_map
from test_analysis_if_routes import EngineStatus, OWNER, commitment, if_route, response, source


PAST = ('最初は私が弟に朗読会で緊張することを相談した。次は弟が私に進路を相談し、私の意見を聞きたいと言った。'
        '最後にまた私が朗読会のことを相談する番になった。')
WISH = PAST + '今度は私が弟に自分の話だけ聞いてほしい。'
LIMITS = ('弟に助言を求めない。', '弟に判断を任せない。')
STEPS = (
    ('希望を伝える自分', '話を聞いてほしいという希望を弟に伝えます。', '希望'),
    ('気持ちを書き出す自分', '話す前に自分の気持ちを書き出します。', '気持ち'),
    ('都合を確かめる自分', '弟に今話せるかどうか、都合を確かめます。', '都合'),
)


@pytest.mark.parametrize('step', [
    '朗読会の相談で、弟が意見を聞きたいと言った時、私は自分の話をします。',
    '弟の話を聞きます。', '弟の相談に乗ります。', '弟に助言を求めます。', '弟の意見を聞きます。',
    '弟からアドバイスをもらいます。', '弟に解決策を教えてもらいます。', '弟にどうしたらいいかを尋ねます。',
])
def test_reject_an_earlier_role_or_a_request_for_advice(step):
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] += step
    out = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert out.status is EngineStatus.QUESTION_PENDING and out.artifact is None
    assert '弟' in out.clarification_request['prompt_private']


@pytest.mark.parametrize('step', [
    '弟に助言を求めません。', '弟の意見を聞くことはしません。', '弟に意見を求められたことを振り返ります。',
    '弟が意見を聞きたいと言ったことを振り返ります。', '弟に話を聞いてもらいます。', '自分の言葉で弟に希望を伝えます。',
])
def test_distinguish_talking_and_negation_from_asking_for_help(step):
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] = step
    assert if_route.admit_if_model_response(prepared, response(prepared, data)).status is EngineStatus.GENERATED


@pytest.mark.parametrize('wish,limits', [
    (PAST + '友人が弟に自分の話だけ聞いてほしい。', LIMITS),
    (PAST + '弟は「私に話だけ聞いてほしい」と言った。', LIMITS),
    (PAST + '私は弟に話を聞いてほしかった。', LIMITS),
    (PAST + '私は弟に話を聞いてほしくない。', LIMITS),
    (WISH + '今は私が弟の話を聞きたい。', LIMITS),
    (WISH, ('弟に助言を求められるまで待つ。', LIMITS[1])),
    (WISH, ('別の友人に助言を求めない。', LIMITS[1])),
    (WISH, (*LIMITS, '弟にはもう連絡しない。')),
])
def test_do_not_project_a_role_from_earlier_or_quoted_words(wish, limits):
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    assert '本人が話す側' not in prepared.messages()[0]['content']


@pytest.mark.parametrize('answer', [True, False])
@pytest.mark.parametrize('joined', [True, False])
def test_keep_the_final_wish_with_or_without_a_prior_reflection(saved_map, answer, joined):
    limits = ('弟に助言を求めない、弟に判断を任せない。',) if joined else LIMITS
    base = saved_map['projection']['projection_of']
    req = scenario(WISH, limits, base_observed_map_ref=base,
        base_route_ref=if_route.observed_route_reference(base, 'n1'),
        base_projection_json=json.dumps(saved_map['projection'], ensure_ascii=False),
        base_private_evidence_json=json.dumps(saved_map['private'], ensure_ascii=False),
        reflection_answers_json=json.dumps({RELEVANT_ID: RELEVANT_ANSWER}, ensure_ascii=False) if answer else '')
    prepared = if_route.prepare_if_model_request(req)
    messages = prepared.messages()
    assert '本人が話す側' in messages[0]['content']
    assert (RELEVANT_ANSWER in prepared.messages_json) == answer
    assert UNRELATED_ANSWER not in prepared.messages_json
    messages[0]['content'] = messages[0]['content'].removesuffix(if_route._IF_ASK_TO_LISTEN)
    if joined:
        messages[0]['content'] = messages[0]['content'].removesuffix(if_route._IF_MULTIPLE_LIMITS)
    key = commitment([if_route.if_request_binding(req), json.loads(prepared.base_seed_json), messages])[7:]
    old = replace(prepared, request_ref='analysis-if-request:' + key, messages_json=if_route._json(messages))
    assert if_route.prepare_if_model_request(req, response=response(old, options(old, STEPS))) == old
    raw = response(prepared, options(prepared, reversed(STEPS)))
    outcome = if_route.admit_if_model_response(prepared, raw)
    assert outcome.status is EngineStatus.GENERATED
    stored = outcome.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert RELEVANT_ANSWER not in stored['content_text']
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, (_, _, point) in zip(stored['safe_projection']['scenarios'], reversed(STEPS), strict=True):
        step = row['nodes'][1]['visible_label']
        assert point in step and step.endswith('？') and step in stored['content_text']
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(limits), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(outcome.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T09:45:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


def test_a_title_cannot_switch_back_to_the_other_person_midway():
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][0]['label'] = '弟の話を遮らずに聞く自分'
    out = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert out.status is EngineStatus.QUESTION_PENDING and '弟' in out.clarification_request['prompt_private']


def test_after_a_third_change_the_writer_can_be_the_listener_again():
    wish = PAST + '最後は私が弟の話を聞きたい。'
    limits = ('弟に求められるまで助言をしない。', '弟の話を遮らない。')
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    assert '本人が話す側' not in prepared.messages()[0]['content']
    assert prepared.messages()[0]['content'].endswith(if_route._IF_LISTENING)
    data = options(prepared, (
        ('今聞けるか確かめる自分', '弟に今話せるかどうかを尋ねます。', ''),
        ('少し待つ自分', '弟の話が途切れたら静かに待ちます。', ''),
        ('次の機会を残す自分', '後でも話を聞くと弟に伝えます。', ''),
    ))
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert all(row['nodes'][1]['visible_label'].endswith('？') for row in stored['safe_projection']['scenarios'])
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


@pytest.mark.parametrize('peer', ['弟', '友人'])
def test_a_quoted_description_of_a_step_is_not_a_line_to_say_to_the_listener(peer):
    limits = tuple(text.replace('弟', peer) for text in LIMITS)
    prepared = if_route.prepare_if_model_request(scenario(WISH.replace('弟', peer), limits))
    steps = (
        ('都合を確かめる自分', f'{peer}に「落ち着いて話せる時間があるか、相手の都合を先に尋ねます」と伝えます。', '都合'),
        ('希望を伝える自分', f'{peer}に「自分の話を最後まで聞いてほしい」と伝えます。', '最後まで'),
        ('書き出す自分', f'{peer}に「気持ちを書き出して何から話すか考えます」と伝えます。紙に箇条書きにします。', '書き出し'),
    )
    data = options(prepared, steps)
    data['scenarios'][2]['nodes'][2]['text'] = f'{peer}が私の本音を読み取ってくれるかは分かりません。'
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw and '本音' not in stored['content_text']
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, (_, _, term) in zip(stored['safe_projection']['scenarios'], steps, strict=True):
        step = row['nodes'][1]['visible_label']
        assert term in step and peer in step and '「' not in step and step.endswith('？') and step in stored['content_text']
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(limits), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T09:50:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    data['scenarios'][2]['nodes'][1]['text'] += f'{peer}に助言を求めます。'
    assert if_route.admit_if_model_response(prepared, response(prepared, data)).status is EngineStatus.QUESTION_PENDING
