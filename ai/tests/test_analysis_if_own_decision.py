"""A request for someone's opinion is not a transfer of the decision."""
from dataclasses import replace

import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, packet, response, source


WISH = '写真部で部長を引き受けるか先輩に相談した。先輩は私に引き受けてほしいと言った。私は引き受けるかどうかを自分で決めたい。'
LIMITS = ('先輩に判断を任せない。', 'その場で返事をしない。')
STEPS = (
    ('希望を書き出す自分', '自分の希望を書き出します。', '希望'),
    ('予定を確かめる自分', '普段の予定を確かめます。', '予定'),
    ('理由を尋ねる自分', '先輩に勧めてくれた理由を尋ねます。', '理由'),
)


def propose(step, *, limits=LIMITS, heading=None):
    prepared = if_route.prepare_if_model_request(scenario(WISH, limits))
    data = options(prepared, STEPS)
    choice = data['scenarios'][0]
    choice['nodes'][1]['text'] = step
    if heading:
        choice['label'] = heading
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('step', [
    '判断は先輩に任せます。', '私の予定を確認します。先輩に最終判断を任せます。',
    '先輩に決めてもらいます。', '最後は先輩に決めてもらいます。',
    '先輩に部長を引き受けるかどうかを決めてもらう。', '部長を引き受けるかは先輩に決めてもらいます。',
    '先輩の希望どおり、今すぐ部長を引き受けます。', 'その場で部長を引き受けると答えます。',
])
def test_neither_hand_off_nor_immediate_answer(step):
    out = propose(step)
    assert out.status is EngineStatus.QUESTION_PENDING and not out.artifact
    assert out.clarification_request['prompt_private'].endswith('？')


@pytest.mark.parametrize('limit,heading', [
    ('先輩に判断を任せない、その場で返事をしない。', '先輩に判断を委ねる自分'),
    ('その場で返事をしない、先輩に最終判断を任せない。', 'その場で部長を引き受ける自分'),
    ('最後の判断は友達に任せたくありません。', '友人に結論を決めてもらう自分'),
    ('参加するかどうかは姉に決めてもらわない。', '姉に判断を任せる自分'),
])
def test_headings_are_bound_to_the_actual_decision(limit, heading):
    assert propose(STEPS[0][1], limits=(limit,), heading=heading).status is EngineStatus.QUESTION_PENDING


@pytest.mark.parametrize('step', [
    '先輩にどう思うかを聞きます。判断は私がします。', '先輩に判断を任せません。',
    '先輩に判断を任せることはしません。', '判断は先輩に任せず、返事の期限を確かめます。',
    '自分で決めてから、先輩に返事をします。', '会議の日程は先輩に決めてもらいます。',
    '先輩に話し合う場所を決めてもらいます。', 'その場で部長を引き受けるのは避けます。',
    'その場で部長を引き受けるかどうかを決めず、週末に考えます。',
])
def test_keep_advice_scheduling_and_negated_actions(step):
    assert propose(step).status is EngineStatus.GENERATED


@pytest.mark.parametrize('count', [1, 2, 3])
def test_the_limit_applies_to_the_proposal_even_when_fewer_options_are_requested(count):
    prepared = if_route.prepare_if_model_request(replace(scenario(WISH, LIMITS), requested_candidate_count=count))
    data = packet(prepared)
    data['scenarios'][0]['nodes'][1]['text'] = '先輩に判断を任せます。'
    outcome = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert outcome.status is EngineStatus.QUESTION_PENDING and 'ご自身で判断する前に' in outcome.clarification_request['prompt_private']


def test_current_guidance_keeps_the_old_request_replayable_and_the_users_decision_open(monkeypatch):
    wish = WISH.replace('写真部で部長', '職場で幹事').replace('先輩', '同僚')
    limits = (LIMITS[0].replace('先輩', '同僚'), LIMITS[1])
    request = scenario(wish, limits)
    prepared = if_route.prepare_if_model_request(request)
    assert '相談相手と本人の希望' in prepared.messages()[0]['content']
    for other in ('妹が' + wish, wish.replace('私は', '友人は'), wish.replace('私に', '後輩に'),
                  wish.replace('相談した。', '相談しなかった。'),
                  wish.replace('同僚は私に', '部長は私に')):
        generic = if_route.prepare_if_model_request(scenario(other, limits))
        assert '相談相手と本人の希望' not in generic.messages()[0]['content']
    restricted = if_route.prepare_if_model_request(scenario(wish, (*limits, '同僚にはもう連絡しない。')))
    assert '相談相手と本人の希望' not in restricted.messages()[0]['content']
    steps = [tuple(item.replace('先輩', '同僚') for item in row) for row in STEPS]
    with monkeypatch.context() as old:
        old.setattr(if_route, 'kept_decisions', lambda limits: ())
        previous = if_route.prepare_if_model_request(request)
        previous_raw = response(previous, options(previous, steps))
    assert previous.messages() != prepared.messages()
    assert if_route.prepare_if_model_request(request, response=previous_raw) == previous
    previous_set = if_route.admit_if_model_response(previous, previous_raw).artifact.to_storage()
    assert if_route.from_storage(previous_set, authenticated_owner_scope=OWNER).to_storage() == previous_set
    raw = response(prepared, options(prepared, reversed(steps)))
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, (_, _, term) in zip(stored['safe_projection']['scenarios'], reversed(steps), strict=True):
        step = row['nodes'][1]['visible_label']
        assert term in step and step.endswith('？') and step in stored['content_text']
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(limits), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T08:45:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('limits', [LIMITS, ('先輩に判断を任せない、その場で返事をしない。',)])
def test_a_possible_question_is_not_a_quoted_reply_or_a_presumed_feeling(limits):
    prepared = if_route.prepare_if_model_request(scenario(WISH, limits))
    data = options(prepared, (
        ('やりたいことを書き出す自分', 'やりたいことをリストに書き出します。その中で「部長」という役割にワクワクする要素を選びます。', ''),
        STEPS[1],
        ('相手の理由を尋ねる自分', '聞きたいことを整理して、先輩に「なぜ引き受けてほしいのか」を尋ねます。その理由を自分の考えと比べます。', ''),
    ))
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw and 'ワクワク' not in stored['content_text']
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, term in zip(stored['safe_projection']['scenarios'], ('自分の希望', '予定', '相手が勧める理由'), strict=True):
        step = row['nodes'][1]['visible_label']
        assert term in step and step.endswith('？') and step in stored['content_text']
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(limits), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T08:50:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
