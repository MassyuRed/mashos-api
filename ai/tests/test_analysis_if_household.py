"""A past answer, a possible division of chores and an actual agreement differ."""
from dataclasses import replace
import json

import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_reflection_context import RELEVANT_ID, semantic, sample, candidate, map_response
from test_analysis_if_routes import if_route, OWNER, EngineStatus, source, response


WISH = '家族と週末の掃除を分担したい。'
LIMITS = ('家族の担当を私だけで決めない。', '私が一人で全部の掃除を引き受けない。')
ANCHOR = '分担を決める前に家族の希望も聞きたい'
PAST = '先週は家族に頼めず、一人で掃除を終えた。'
ANSWER = PAST + ANCHOR + '。'
QUESTION = '掃除を引き受ける前に、何を確かめたいですか？'
STEPS = (
    ('整理する自分', '週末の掃除で必要な作業を一覧にします。', '作業を書き出し'),
    ('家庭を大切にする自分', '分担を決める前に、家族にどこなら掃除できそうか聞きます。', '相手の希望'),
    ('自分のペースを守る自分', '自分が担当できる範囲を家族に伝えます。', 'できる範囲'),
)


def chores(answered=True):
    snapshot = sample()
    snapshot['tier'] = 'premium'
    snapshot['members'].append(dict(original=dict(id=RELEVANT_ID, created_at='2026-10-10T15:00:00+00:00',
        memo=ANSWER, memo_action='', category=[], emotions=[], emotion_details=[]), thread=None, events=[],
        deep_insight=dict(user_id=OWNER, lane='records', theme=None, question_text=QUESTION, issued_on='2026-10-11')))
    prepared = semantic.prepare_semantic_map(OWNER, snapshot)
    proposal = candidate()
    proposal['nodes'][0].update(title=ANCHOR, summary=ANCHOR + '。', explanation=ANSWER,
                                evidence=[dict(field=4, quote=ANSWER)])
    base, _ = semantic.build_semantic_map(prepared, map_response(prepared, proposal))
    return scenario(WISH, LIMITS, base_observed_map_ref=base.reference,
        base_route_ref=if_route.observed_route_reference(base.reference, 'n1'),
        base_projection_json=json.dumps(base.safe_projection(authenticated_owner_scope=OWNER), ensure_ascii=False),
        base_private_evidence_json=json.dumps(base.private_evidence(), ensure_ascii=False),
        reflection_answers_json=json.dumps({RELEVANT_ID: ANSWER}, ensure_ascii=False) if answered else '')


@pytest.mark.parametrize('answered', [False, True])
def test_imagined_steps_remain_separate_from_the_earlier_answer_and_saved_choice(answered):
    req = chores(answered)
    prepared = if_route.prepare_if_model_request(req)
    material = json.loads(prepared.messages()[1]['content'])
    assert material.get('reflection_answers', []) == ([dict(anchors=['n1'], text=ANSWER)] if answered else [])
    assert QUESTION not in prepared.messages_json
    data = options(prepared, reversed(STEPS))
    for row in data['scenarios']:
        row['nodes'][2]['text'] = '家族が喜ぶかは分かりません。'
        row['unmodelled_factors'] = ['家族の気持ち']
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    store = result.artifact.to_storage()
    assert store['model_receipt']['raw'] == raw.raw
    assert store['base_projection'] == json.loads(req.base_projection_json)
    assert if_route.from_storage(store, authenticated_owner_scope=OWNER).to_storage() == store
    assert [s['text'] for s in store['session_sources']] == [WISH, *LIMITS]
    assert all(term not in store['content_text'] for term in (QUESTION, PAST, '家族が喜ぶ', '家族の気持ち'))
    for row, (_, _, method) in zip(store['safe_projection']['scenarios'], reversed(STEPS), strict=True):
        assert [n['origin'] for n in row['nodes']] == ['OBSERVED_ANCHOR', 'SIMULATED_EXTENSION', 'UNKNOWN']
        anchor, step, unknown = [n['visible_label'] for n in row['nodes']]
        assert anchor == ANCHOR and ANCHOR not in step
        assert method in step and '家族' in step and '週末の掃除' in step
        assert step.endswith('？') and step.count('？') == 1
        assert all(part in store['content_text'] for part in (step, unknown, *LIMITS))
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(LIMITS), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-20T02:35:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
        assert saved['safe_projection']['selected_scenario_ref'] == ref
        assert step not in saved['content_text'] and '実行した記録ではありません' in saved['content_text']


@pytest.mark.parametrize('literal', [ANSWER, PAST, ANCHOR + '。'])
@pytest.mark.parametrize('field', ['step', 'condition'])
def test_a_past_answer_is_not_itself_a_new_action_or_requirement(literal, field):
    prepared = if_route.prepare_if_model_request(chores())
    data = options(prepared, STEPS)
    row = data['scenarios'][1]
    if field == 'step':
        row['nodes'][1]['text'] = literal
    else:
        row['required_conditions'].append(dict(condition_id='prior', source_refs=[], text=literal))
        row['edges'][0]['condition_refs'].append('prior')
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert '以前の回答' in result.clarification_request['prompt_private']


def test_a_person_can_explicitly_choose_a_direction_previously_mentioned():
    text = ANCHOR + '。'
    req = replace(chores(), scenario_choices=(source('mine', text),))
    prepared = if_route.prepare_if_model_request(req)
    data = options(prepared, STEPS)
    data['scenarios'][0]['nodes'][1].update(text=text, source_refs=[4], origin='USER_CHOICE')
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    first = result.artifact.to_storage()['safe_projection']['scenarios'][0]
    assert first['visible_label'] == first['nodes'][1]['visible_label'] == text


@pytest.mark.parametrize('step', [
    '家族が残りを担当する。', '前回は一緒に掃除をしたいと伝えました。',
    '私が家族の役割を決める。', '一人で週末の掃除を引き受ける。',
    '家族の担当を私が決めます。', '私が週末の掃除を全部引き受けます。',
    '私が家族の役割を決めます。', '家族に台所の掃除を割り当てます。',
    '家族は台所を掃除します。', '家族が残りを引き受けます。',
    '家族に分担を提案します。家族が同意します。',
])
def test_no_single_person_assignments_or_promises_on_behalf_of_others(step):
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] = step
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


@pytest.mark.parametrize('step', [
    '自分で全部引き受けず、分担を家族と相談します。', '私が台所の掃除を担当します。',
    '家族が同意したら、私が居間を掃除します。', '家族の担当を私だけで決めるのは避けます。',
])
def test_a_partial_offer_or_explicit_condition_does_not_take_over_the_decision(step):
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] = step
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED, result.reason_codes


def test_receipt_identity_keeps_earlier_published_wording(monkeypatch):
    prepared = if_route.prepare_if_model_request(chores())
    raw = response(prepared, options(prepared, STEPS))
    with monkeypatch.context() as old:
        old.setattr(if_route, 'household_share', lambda *args: None)
        earlier = if_route.admit_if_model_response(prepared, raw).artifact.to_storage()
    current = if_route.admit_if_model_response(prepared, raw).artifact.to_storage()
    assert current['model_receipt'] == earlier['model_receipt']
    assert current['content_text'] != earlier['content_text']
    assert if_route.from_storage(earlier, authenticated_owner_scope=OWNER).to_storage() == earlier


def test_another_task_another_household_and_opposite_order_of_conditions():
    limits = ('家事を一人で全部引き受けたくない。', '同居人の役割は自分だけで決めない。')
    req = scenario('同居人と平日の家事を分け合いたい。', limits)
    prepared = if_route.prepare_if_model_request(req)
    steps = (
        ('伝える自分', '私が引き受けられる家事を伝えます。', 'できる範囲'),
        ('聞く自分', '同居人がどの家事を担当したいか尋ねます。', '相手の希望'),
        ('並べる自分', 'やることを紙に書き出します。', '作業を書き出し'),
    )
    data = options(prepared, steps)
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED
    store = result.artifact.to_storage()
    for row, (_, _, topic) in zip(store['safe_projection']['scenarios'], steps, strict=True):
        action = row['nodes'][1]['visible_label']
        assert '平日の家事' in action and '同居人' in action and topic in action
        assert '家族' not in action and '掃除' not in action and action.endswith('？')
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
    data['scenarios'][0]['nodes'][1]['text'] = '一覧にした作業を並べます。'
    repeated = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert repeated.status is EngineStatus.QUESTION_PENDING and repeated.artifact is None


def test_an_offer_to_choose_hours_or_to_work_together_is_not_an_agreement():
    prepared = if_route.prepare_if_model_request(chores())
    steps = (
        ('近況を話す自分', '昼食のときに一緒に掃除をしたいと伝えます。', '昼食をとる機会があれば'),
        ('意見を集める自分', '担当したい作業について家族にアンケートを送ります。', 'アンケートを送ります'),
        ('時間を変える自分', 'それぞれができる時間帯を選び、完了を知らせ合う。', '時間を選ぶ方法を家族に提案'),
    )
    data = options(prepared, steps)
    for row in data['scenarios']:
        row['nodes'][2]['text'] = '家族が正直に答えるかは分かりません。'
        row['unmodelled_factors'] = ['以前の掃除が家族に悪い印象を与えた可能性']
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    store = result.artifact.to_storage()
    assert store['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(store, authenticated_owner_scope=OWNER).to_storage() == store
    assert all(term not in store['content_text'] for term in ('正直', '悪い印象', '先週', '同意した'))
    for row, (_, _, method) in zip(store['safe_projection']['scenarios'], steps, strict=True):
        action = row['nodes'][1]['visible_label']
        assert method in action and action.endswith('？') and action in store['content_text']
        assert row['nodes'][1]['origin'] == 'SIMULATED_EXTENSION'
        assert row['edges'][0]['visible_condition_labels'] == list(LIMITS)
    data['scenarios'][0]['nodes'][1]['text'] = '掃除用具を確認します。'
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
