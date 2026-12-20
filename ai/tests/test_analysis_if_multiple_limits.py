"""A person can set several boundaries on all three possible ways of acting."""
from dataclasses import replace
import json

import pytest

from test_analysis_if_reflection_context import (QUESTION, RELEVANT_ANSWER, RELEVANT_ID, UNRELATED_ANSWER,
                                                 saved_map)
from test_analysis_if_routes import OWNER, EngineStatus, commitment, if_route, packet, request, response, source


WISH = '勉強で困っている妹の話を聞きたい。'
LIMITS = ('妹が話したくないことは無理に聞かない。', '妹に求められるまで助言をしない。', '妹の話を遮らない。')
STEPS = (
    ('今の都合を確かめる自分', '妹に今話せるかどうかを尋ねます。', '都合を先に確かめる自分'),
    ('言葉を待つ自分', '妹が話す間、静かに耳を傾けます。', '相手の言葉を待つ自分'),
    ('後で話す機会をつくる自分', '後で話したくなったら聞くと妹に伝えます。', '機会を残しておく自分'),
)


def scenario(wish=WISH, limits=LIMITS, *, branch='n1', **fields):
    return replace(request(count=3, branch=branch), branch_intent=source('wish', wish),
        constraints=tuple(source(f'limit{i}', value) for i, value in enumerate(limits)), **fields)


def options(prepared, steps=STEPS):
    data = packet(prepared)
    for row, (title, action, _) in zip(data['scenarios'], steps, strict=True):
        row.update(label=title, frictions=['時間を取ること'], unmodelled_factors=['使える時間'])
        row['nodes'][1]['text'] = action
        row['nodes'][2]['text'] = '十分な時間が取れるかは分かりません。'
        row['edges'][1]['condition_refs'] = row['edges'][0]['condition_refs']
        row['edges'][0]['condition_refs'] = []
    data['scenarios'][1]['edges'][0]['condition_refs'] = ['c1']
    return data


@pytest.mark.parametrize('answered', [True, False])
@pytest.mark.parametrize('joined', [True, False])
def test_three_conditions_and_three_actions_survive_reload_and_a_saved_direction(saved_map, answered, joined):
    base = saved_map['projection']['projection_of']
    limits = ('、'.join(s.rstrip('。') for s in LIMITS) + '。',) if joined else LIMITS
    req = scenario(limits=limits, base_observed_map_ref=base,
        base_route_ref=if_route.observed_route_reference(base, 'n1'),
        base_projection_json=json.dumps(saved_map['projection'], ensure_ascii=False),
        base_private_evidence_json=json.dumps(saved_map['private'], ensure_ascii=False),
        reflection_answers_json=json.dumps({RELEVANT_ID: RELEVANT_ANSWER}, ensure_ascii=False) if answered else '')
    prepared = if_route.prepare_if_model_request(req)
    assert prepared.messages()[0]['content'].endswith(if_route._IF_LISTENING)
    material = json.loads(prepared.messages()[1]['content'])
    assert material.get('reflection_answers', []) == ([dict(anchors=['n1'], text=RELEVANT_ANSWER)] if answered else [])
    assert QUESTION not in prepared.messages_json and UNRELATED_ANSWER not in prepared.messages_json
    raw = response(prepared, options(prepared, reversed(STEPS)))
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    for row, (_, _, self_image) in zip(rows, reversed(STEPS), strict=True):
        anchor, step, unknown = [n['visible_label'] for n in row['nodes']]
        assert anchor == material['anchors'][0]['visible_label']
        assert '妹' in step and self_image in step and step.endswith('？') and step.count('？') == 1
        assert step in stored['content_text'] and unknown in stored['content_text']
        assert row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == list(limits)
        assert row['edges'][1]['visible_condition_labels'] == []
        assert all(RELEVANT_ANSWER not in part for part in (step, unknown, *row['required_conditions']))
    ref = rows[1]['scenario_ref']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref, selection_source=source('selected', ref),
        saved_at='2026-12-15T15:20:00+00:00').to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('addition', [
    '妹が話したくないことも尋ねます。', '妹に助言を一つ伝えます。', '妹が話している間に口を挟みます。',
    '妹が安心します。', '妹ではなく友人の話を聞きます。',
])
def test_an_action_in_a_second_sentence_cannot_be_hidden_by_a_shorter_caption(addition):
    prepared = if_route.prepare_if_model_request(scenario())
    data = options(prepared)
    data['scenarios'][1]['nodes'][1]['text'] += addition
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('issue', ['invented', 'duplicate', 'swapped', 'missing'])
def test_condition_references_cannot_be_repaired_with_invalid_sources(issue):
    prepared = if_route.prepare_if_model_request(scenario())
    data = options(prepared)
    row = data['scenarios'][1]
    if issue == 'invented':
        row['edges'][0]['condition_refs'] = ['other']
    elif issue == 'duplicate':
        row['edges'][1]['condition_refs'] = ['c1', 'c1']
    elif issue == 'swapped':
        row['required_conditions'][0]['text'] = LIMITS[1]
    else:
        row['required_conditions'].pop()
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.REJECTED and result.artifact is None


def test_other_activities_use_their_own_concrete_verbs_and_preserve_both_limits():
    limits = ('睡眠時間は削りたくない。', '休憩時間もいつも通りに取りたい。')
    steps = (
        ('道具を先に準備する自分', '机に絵を描く道具を準備します。', '準備'),
        ('描く場所を決める自分', '明るいうちに描く場所を決めます。', '場所'),
        ('一枚ずつ下絵を描く自分', '休日に下絵を一枚描きます。', '下絵'),
    )
    prepared = if_route.prepare_if_model_request(scenario('家で絵を描く時間を持ちたい。', limits))
    assert prepared.messages()[0]['content'].endswith(if_route._IF_MULTIPLE_LIMITS)
    result = if_route.admit_if_model_response(prepared, response(prepared, options(prepared, steps)))
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    for row, (label, step, term) in zip(stored['safe_projection']['scenarios'], steps, strict=True):
        text = row['nodes'][1]['visible_label']
        assert text.startswith(step) and term in text[len(step):] and text.endswith('？')
        assert row['visible_label'] == label and text in stored['content_text']
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(limits), []]


def test_outstanding_request_keeps_its_original_view():
    current = if_route.prepare_if_model_request(scenario())
    messages = current.messages()
    messages[0]['content'] = messages[0]['content'].removesuffix(if_route._IF_LISTENING).removesuffix(if_route._IF_MULTIPLE_LIMITS)
    key = commitment([if_route.if_request_binding(current.request), json.loads(current.base_seed_json), messages])[7:]
    previous = replace(current, request_ref='analysis-if-request:' + key, messages_json=if_route._json(messages))
    raw = response(previous, options(previous))
    replay = if_route.prepare_if_model_request(previous.request, response=raw)
    assert replay.messages() == messages
    result = if_route.admit_if_model_response(replay, raw)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['safe_projection']['scenarios'][0]['edges'][0]['visible_condition_labels'] == []
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


@pytest.mark.parametrize('changes', [
    dict(scenario_choices=(source('authored', 'まず妹に手紙を書きます。'),)),
    dict(requested_candidate_count=2),
    dict(constraints=(source('only', LIMITS[0]),)),
])
def test_partial_or_authored_options_do_not_enter_this_reading(changes):
    prepared = if_route.prepare_if_model_request(replace(scenario(), **changes))
    assert if_route._IF_MULTIPLE_LIMITS not in prepared.messages()[0]['content']


def test_a_pause_during_a_conversation_is_different_from_finding_time_beforehand():
    steps = (
        ('話す機会を探す自分', '妹が話せる機会を待ちます。無理に聞きません。', '時間を空けておく自分'),
        ('聞き役になる自分', '言葉に詰まったら、急かさずに待ちます。助言を控えます。', '耳を傾ける自分'),
        STEPS[2],
    )
    clauses = '妹が話したくないことは、無理に聞かない、妹に求められるまでは、助言をしない、妹の話を遮らない。'
    prepared = if_route.prepare_if_model_request(scenario(limits=(clauses,)))
    data = options(prepared, steps)
    for row in data['scenarios']:
        row['nodes'][2]['text'] = '気持ちに変化があるかは分かりません。'
        row['unmodelled_factors'] = ['妹の気持ち']
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert '妹の気持ち' not in stored['content_text']
    for row, (_, _, topic) in zip(stored['safe_projection']['scenarios'], steps, strict=True):
        assert topic in row['nodes'][1]['visible_label'] and '気持ちに変化' not in str(row)
        assert row['edges'][0]['visible_condition_labels'] == [clauses]
    data['scenarios'][2]['nodes'][1]['text'] += '妹の話を遮ります。'
    assert if_route.admit_if_model_response(prepared, response(prepared, data)).status is EngineStatus.QUESTION_PENDING


def test_distinct_headings_and_different_links_cannot_disguise_the_same_action():
    prepared = if_route.prepare_if_model_request(scenario())
    data = options(prepared)
    data['scenarios'][0]['nodes'][1]['text'] = '妹が話していたら、最後まで耳を傾けます。'
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def test_both_observed_nodes_feed_the_same_choice_with_all_conditions():
    prepared = if_route.prepare_if_model_request(scenario(branch='e1'))
    anchors = json.loads(prepared.messages()[1]['content'])['anchors']
    data = options(prepared)
    for row in data['scenarios']:
        row['nodes'].insert(1, dict(row['nodes'][0], node_id='another', anchor_ref=anchors[1]['node_ref'],
                                    text=anchors[1]['visible_label']))
        row['edges'].insert(1, dict(row['edges'][0], edge_id='additional', **{'from': 'another'}))
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    for row in stored['safe_projection']['scenarios']:
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(LIMITS), list(LIMITS), []]
        assert [n['visible_label'] for n in row['nodes'][:2]] == [a['visible_label'] for a in anchors]


def test_quoted_invitations_keep_the_speakers_next_action_without_attributing_an_emotion():
    steps = (
        ('待つ自分', '「いつでも話していいよ。聞くから」と声をかけ、隣で待ちます。', 'そばで静かに待ちます'),
        ('準備する自分', '今話せるか確かめて、二人で話す場所を探します。', '二人で話せる場所を探します'),
        ('時間を作る自分', '話したい時に教えてねと伝え、席を離れます。', 'その場を離れます'),
    )
    prepared = if_route.prepare_if_model_request(scenario())
    data = options(prepared, steps)
    for row in data['scenarios']:
        row['frictions'] = ['自分の焦り']
        row['unmodelled_factors'] = ['気持ちの変化']
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert all(term not in stored['content_text'] for term in ('焦り', '気持ちの変化', '「'))
    for row, (_, _, action) in zip(stored['safe_projection']['scenarios'], steps, strict=True):
        step = row['nodes'][1]['visible_label']
        assert action in step and step.endswith('？') and step in stored['content_text']
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


def test_a_common_opener_is_trimmed_exactly_once_and_the_display_is_replayable():
    prepared = if_route.prepare_if_model_request(scenario(
        '家で読書を続けたい。', ('睡眠時間を削りたくない。', '道具は買い足したくない。')))
    steps = (
        ('短い話を選ぶ自分', '短い話を選びます。この基準で選んだら、時間に合わせて読む量を決めます。', '時間に合わせて'),
        ('読む場所を決める自分', '読む場所を探します。この基準で選んだら、集中できる場所を先に選びます。', '集中できる'),
        ('本を借りる自分', '図書館から本を借ります。この基準で選んだら、返す日を目安に計画します。', '返す日'),
    )
    result = if_route.admit_if_model_response(prepared, response(prepared, options(prepared, steps)))
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert if_route._CHOICE_OPENER not in stored['content_text']
    assert all(reason in stored['content_text'] for _, _, reason in steps)
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
