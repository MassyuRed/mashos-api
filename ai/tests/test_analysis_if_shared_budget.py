"""A two-person total applies to the whole invitation, including any explicit correction."""
import pytest

from test_analysis_if_outing_budget import CHOICE, STEPS, WISH, invite
from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import if_route, EngineStatus, response, source, OWNER


@pytest.mark.parametrize('limit,total', [
    ('予算は二人で3,000円まで。', '3,000円'),
    ('交通費も含めて２人で三千円以内にしたい。', '3,000円'),
    ('予算は全部で4,000円まで。訂正、二人で3,000円まで。', '3,000円'),
    ('予算は全部で2,000円まで。訂正、予算は全部で3,000円まで。', '3,000円'),
])
def test_ask_only_when_the_current_total_is_exceeded(limit, total):
    prepared = if_route.prepare_if_model_request(scenario(WISH, (CHOICE, limit)))
    data = options(prepared, STEPS)
    step = data['scenarios'][0]['nodes'][1]
    step['text'] = '一人1,500円のチケットを二枚買います。'
    assert if_route.admit_if_model_response(prepared, response(prepared, data)).status is EngineStatus.GENERATED
    step['text'] = '一人1,600円のチケットを二枚買います。'
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert total in result.clarification_request['prompt_private']


@pytest.mark.parametrize('limit', [
    '予算は一人3,000円まで。', '前回、二人で3,000円まで。', '二人で3,000円くらい。',
])
def test_no_total_inferred_from_each_person_or_a_past_estimate(limit):
    prepared = if_route.prepare_if_model_request(scenario(WISH, (limit, CHOICE)))
    assert not prepared.messages()[0]['content'].endswith(if_route._IF_ASK_ALONG)
    data = options(prepared, STEPS)
    data['scenarios'][0]['nodes'][1]['text'] = '一人1,600円のチケットを二枚買います。'
    assert if_route.admit_if_model_response(prepared, response(prepared, data)).status is EngineStatus.GENERATED


def test_shared_costs_leave_the_decision_open_in_the_map_and_the_saved_direction():
    limit = '予算は全部で4,000円まで。訂正、交通費も含めて二人で3,000円まで。'
    prepared = if_route.prepare_if_model_request(scenario(WISH, (limit, CHOICE)))
    assert prepared.messages()[0]['content'].endswith(if_route._IF_ASK_ALONG)
    steps = (
        ('相談する自分', '週末の映画に行ける日程の候補を挙げ、弟の都合を聞きます。', '候補を用意'),
        ('先に調べる自分', '弟を週末の映画に誘う前に、二人分の費用を調べます。', '無理のない金額'),
        ('話す自分', '弟に、都合が合えば一緒に週末の映画に行きたいと伝えます。', '気持ちを伝える'),
    )
    data = options(prepared, steps)
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    store = result.artifact.to_storage()
    assert if_route.from_storage(store, authenticated_owner_scope=OWNER).to_storage() == store
    for row, (_, _, focus) in zip(store['safe_projection']['scenarios'], steps, strict=True):
        text = row['nodes'][1]['visible_label']
        assert all(w in text for w in (focus, '弟', '週末の映画', '交通費', '二人分', '3,000円'))
        assert '4,000円' not in text and text.count('？') == 1 and text.endswith('？')
        assert text in store['content_text'] and row['required_conditions'] == [limit, CHOICE]
        assert [e['visible_condition_labels'] for e in row['edges']] == [[limit, CHOICE], []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-21T02:15:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


def test_previous_display_of_an_older_recorded_answer_stays_readable():
    prepared = if_route.prepare_if_model_request(invite(True))
    assert not prepared.messages()[0]['content'].endswith(if_route._IF_ASK_ALONG)
    raw = response(prepared, options(prepared, STEPS))
    older = if_route.admit_if_model_response(prepared, raw).artifact.to_storage()
    assert if_route.from_storage(older, authenticated_owner_scope=OWNER).to_storage() == older
    assert all('2,500円' not in row['nodes'][1]['visible_label'] for row in older['safe_projection']['scenarios'])


@pytest.mark.parametrize('issue', [None, 'topic', 'participant', 'detail', 'action', 'sibling'])
def test_an_outing_as_the_only_step_requires_three_independently_identifiable_choices(issue):
    conditions = ('予算は全部で3,500円まで。訂正、二人で3,000円まで。', CHOICE)
    prepared = if_route.prepare_if_model_request(scenario(WISH, conditions))
    subject = '週末の映画に誘う'
    if issue == 'topic':
        subject = '日曜日の演奏会に誘う'
    if issue == 'participant':
        subject = '妹を週末の映画に誘う'
    steps = (
        ('先に費用を調べる自分', subject, '二人分のチケット代が予算内か'),
        ('一緒に行きたい気持ちを伝える自分', subject, '弟が一緒に行くかどうか'),
        ('日程の候補を出して相談する自分', subject, '弟がどの日程に都合がつくか'),
    )
    data = options(prepared, steps)
    for row, (_, _, point) in zip(data['scenarios'], steps, strict=True):
        row['nodes'][2]['text'] = point
        row['frictions'] = ['返事を待つ間の不安感']
        row['unmodelled_factors'] = ['弟が断り方を気にするかどうか']
    if issue == 'detail':
        data['scenarios'][2]['nodes'][2]['text'] = steps[1][2]
    if issue == 'sibling':
        data['scenarios'][1]['nodes'][2]['text'] = '妹が一緒に行くかどうか'
    if issue == 'action':
        data['scenarios'][0]['nodes'][1]['text'] = '弟の返事を待たずに、二人分のチケットを買います。'
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    if issue:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        return
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert stored['model_receipt']['raw'] == raw.raw
    assert all(term not in stored['content_text'] for term in ('不安感', '断り方'))
    for row in stored['safe_projection']['scenarios']:
        action = row['nodes'][1]['visible_label']
        assert '3,000円' in action and '3,500円' not in action and action.endswith('？')
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(conditions), []]
