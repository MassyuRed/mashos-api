"""An omitted shared verb must not erase the first person's contact limit."""
import pytest

from test_analysis_if_contact_methods import EngineStatus, propose


@pytest.mark.parametrize('step', [
    '父には電話で、兄には手紙で知らせます。', '父には電話、兄には手紙で伝えます。',
    '父と兄の二人に電話をかけます。', '兄と父の２人に電話をかけます。',
    '父に直接電話をかけます。', '父に、まず電話をかけます。', '父に電話で連絡を取ります。',
    '父には、電話で直接伝えます。', '兄にはメールで、父には口頭で日程を伝えます。',
])
def test_do_not_lose_the_first_recipient_or_group(step):
    got = propose(step)
    assert got.status is EngineStatus.QUESTION_PENDING and got.artifact is None
    assert got.clarification_request['prompt_private'].startswith('兄には、メール' if step.startswith('兄には') else '父には、電話')


@pytest.mark.parametrize('step', [
    '父にはメールで、兄には電話で伝えます。', '父には電話で、兄には手紙で知らせるのはやめます。',
    '父には電話で、兄には手紙で伝えません。', '「父に直接電話します」と書いた箇所を消します。',
    '姉が父に直接電話をかけます。', '祖父と兄の二人に電話をかけます。', '父に電話番号を知らせます。',
    '父には電話で、兄には手紙で伝えるかどうかは決めません。',
])
def test_preserve_the_speaker_negation_and_the_other_recipient(step):
    assert propose(step).status is EngineStatus.GENERATED


def test_guidance_for_two_explicit_limitations_keeps_existing_request_verifiable():
    import json
    from test_analysis_if_multiple_limits import scenario
    from test_analysis_if_routes import commitment, if_route, packet, response

    goal = '親睦会の日程を父と妹に伝えたい。'
    limits = ('父にはメールを送らない。', '妹には電話をかけません。')
    entry = scenario(goal, limits)
    fresh = if_route.prepare_if_model_request(entry)
    messages = fresh.messages()
    assert if_route._IF_TWO_ADDRESSEES in messages[0]['content']
    messages[0]['content'] = messages[0]['content'].replace(if_route._IF_TWO_ADDRESSEES, '')
    ref = 'analysis-if-request:' + commitment([
        if_route.if_request_binding(entry), json.loads(fresh.base_seed_json), messages])[7:]
    previous = response(fresh, packet(fresh))
    from dataclasses import replace
    assert if_route.prepare_if_model_request(
        entry, response=replace(previous, request_ref=ref, messages_sha256=commitment(messages)[7:])
    ).messages() == messages
    for other in ('父には電話をかけません。', '兄には電話をかけません。', '妹には電話をかけます。',
                  '妹には電話をかけません。訂正、妹には電話をかけてもいい。', '妹には手紙を送りません。'):
        first = if_route.prepare_if_model_request(scenario(goal, (limits[0], other))).messages()[0]
        assert if_route._IF_TWO_ADDRESSEES not in first['content']


_WISH = '発表会の集合場所を母と弟に伝えたい。'
_LIMITS = ('母にはLINEを使いません。', '弟には電話をかけません。')
_TERMS = '母には LINE を使わないことを守り、弟には電話をかけないことを守ります。'
_TOPIC = '用件は発表会の集合場所を伝えることです。'
_METHODS = (
    ('手紙で丁寧に伝える自分', '母と弟にそれぞれ手紙を郵送します。', '手紙がいつ届くかは分かりません。'),
    ('直接会って話す自分', '母と弟に直接会い、集合場所を口頭で伝えます。', '母と弟がいつ空くか分かりません。'),
    ('メモを渡す自分', '母と弟にそれぞれメモを手渡します。', 'メモを受け取ってくれるかは分かりません。'),
)


def _three_methods(repeated):
    from test_analysis_if_multiple_limits import options, scenario
    from test_analysis_if_routes import if_route

    prepared = if_route.prepare_if_model_request(scenario(_WISH, _LIMITS))
    data = options(prepared, _METHODS)
    for row, (_, action, unknown) in zip(data['scenarios'], _METHODS, strict=True):
        row['nodes'][1]['text'] = action + repeated
        row['nodes'][2]['text'] = unknown
    return prepared, data


@pytest.mark.parametrize('repeated', [_TERMS, _TOPIC], ids=['limits', 'subject'])
def test_three_distinct_ways_to_notify_both_people_survive_each_selection(repeated):
    from test_analysis_if_routes import OWNER, if_route, response, source

    prepared, data = _three_methods(repeated)
    subject = '発表会の集合場所' if repeated == _TOPIC else '用件'
    spoken = '発表会の集合場所' if repeated == _TOPIC else '集合場所'
    expected = [f'{subject}を手紙に書き、母と弟にそれぞれ郵送します。',
                f'母と弟に直接会い、{spoken}を口頭で伝えます。',
                f'{subject}をメモに書き、母と弟にそれぞれ手渡します。']
    if repeated == _TOPIC:
        data['scenarios'].reverse()
        expected.reverse()
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    assert len({row['scenario_ref'] for row in rows}) == 3
    for row, method in zip(rows, expected, strict=True):
        _, step, unknown = [node['visible_label'] for node in row['nodes']]
        assert step.startswith(method) and step.endswith('？') and step.count('？') == 1
        assert repeated not in step and step in stored['content_text'] and unknown in stored['content_text']
        assert row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == list(_LIMITS)
        assert row['edges'][1]['visible_condition_labels'] == []
        if '口頭で' in step:
            assert unknown == '母と弟の都合がいつ合うかは分かりません。'
        ref = row['scenario_ref']
        chosen = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-26T09:22:00+00:00').to_storage()
        assert if_route.from_storage(chosen, authenticated_owner_scope=OWNER).to_storage() == chosen


@pytest.mark.parametrize('repeated,index,old,new', [
    (_TERMS, 1, '母と弟', '母と兄'),
    (_TOPIC, 2, '母と弟', '母と母'),
    (_TERMS, 0, _METHODS[0][1], _METHODS[2][1]),
    (_TOPIC, 1, '集合場所を口頭', '開催日を口頭'),
    (_TOPIC, 2, '発表会', '演奏会'),
    (_TOPIC, None, '発表会', '読書会'),
    (_TERMS, 1, '弟には電話', '弟にはメール'),
    (_TERMS, 2, '弟には電話', '母には電話'),
    (_TERMS, 1, '電話をかけない', '電話を送らない'),
    (_TERMS, None, 'LINE を使わない', 'LINE をかけない'),
    (_TERMS, None, _TERMS, '弟にはLINEを使わないことを守り、母には電話をかけないことを守ります。'),
], ids=['other-person', 'one-person', 'same-method', 'other-detail', 'other-event',
        'repeated-other-event', 'other-channel', 'other-owner', 'send-phone', 'call-line',
        'repeated-swapped-limits'])
def test_repetition_cannot_hide_a_changed_action_person_or_term(repeated, index, old, new):
    from test_analysis_if_routes import if_route, response

    prepared, data = _three_methods(repeated)
    rows = data['scenarios']
    for row in rows if index is None else [rows[index]]:
        step = row['nodes'][1]
        assert old in step['text']
        step['text'] = step['text'].replace(old, new)
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
