"""Making an invitation leaves both the answer and the cost open."""
import json

import pytest

from test_analysis_if_explicit_limits import EngineStatus, evaluate
from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_reflection_context import RELEVANT_ID, semantic, sample, candidate, map_response
from test_analysis_if_routes import if_route, OWNER, response, source


WISH = '弟を週末の映画に誘いたい。'
CHOICE = '一緒に行くかどうかは弟に任せたい。'
LIMIT = '予算は全部で2,500円までにしたい。'
ANCHOR = '一緒に映画を観たい気持ちは伝えたい'
ANSWER = '前は弟に返事を急がせたくなくて、自分の希望も言えなかった。' + ANCHOR + '。'
QUESTION = '今度は何を伝えたいですか？'
STEPS = (
    ('機会を待つ自分', '週末の映画に弟を誘い、返事を待ちます。', '考える時間'),
    ('自由を残す自分', 'いくつか上映時間の候補を挙げ、弟の都合を聞きます。', '上映時間'),
    ('願いを伝える自分', '都合が合えば一緒に映画を観たいと弟に伝えます。', '気持ちを伝える'),
)


def invite(answered):
    snapshot = sample()
    snapshot['tier'] = 'premium'
    snapshot['members'].append(dict(original=dict(id=RELEVANT_ID, created_at='2026-10-10T15:00:00+00:00',
        memo=ANSWER, memo_action='', category=[], emotions=[], emotion_details=[]), thread=None, events=[],
        deep_insight=dict(user_id=OWNER, lane='records', theme=None,
                          question_text=QUESTION, issued_on='2026-10-11')))
    prepared = semantic.prepare_semantic_map(OWNER, snapshot)
    proposal = candidate()
    proposal['nodes'][0].update(title=ANCHOR, summary=ANCHOR + '。', explanation=ANSWER,
                                evidence=[dict(field=4, quote=ANSWER)])
    base, _ = semantic.build_semantic_map(prepared, map_response(prepared, proposal))
    return scenario(WISH, (CHOICE, LIMIT), base_observed_map_ref=base.reference,
        base_route_ref=if_route.observed_route_reference(base.reference, 'n1'),
        base_projection_json=json.dumps(base.safe_projection(authenticated_owner_scope=OWNER), ensure_ascii=False),
        base_private_evidence_json=json.dumps(base.private_evidence(), ensure_ascii=False),
        reflection_answers_json=json.dumps({RELEVANT_ID: ANSWER}, ensure_ascii=False) if answered else '')


@pytest.mark.parametrize('answered', [False, True])
def test_a_shared_budget_and_an_open_invitation_retain_the_choice_and_the_observation(answered):
    prepared = if_route.prepare_if_model_request(invite(answered))
    material = json.loads(prepared.messages()[1]['content'])
    assert material.get('reflection_answers', []) == ([dict(anchors=['n1'], text=ANSWER)] if answered else [])
    assert QUESTION not in prepared.messages_json
    data = options(prepared, reversed(STEPS))
    for row in data['scenarios']:
        row['nodes'][2]['text'] = '弟がどう感じるかは分かりません。'
        row['unmodelled_factors'] = ['相手の反応']
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert stored['model_receipt']['raw'] == raw.raw
    assert all(term not in stored['content_text'] for term in (QUESTION, ANSWER, 'どう感じるか', '相手の反応'))
    rows = stored['safe_projection']['scenarios']
    for row, (_, _, topic) in zip(rows, reversed(STEPS), strict=True):
        anchor, step, unknown = [node['visible_label'] for node in row['nodes']]
        assert anchor == ANCHOR
        assert step.endswith('？') and step.count('？') == 1 and topic in step and '弟' in step
        assert all(part in stored['content_text'] for part in (step, unknown, CHOICE, LIMIT))
        assert row['required_conditions'] == [CHOICE, LIMIT]
        assert [e['visible_condition_labels'] for e in row['edges']] == [[CHOICE, LIMIT], []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-15T15:20:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('action', [
    '弟の返事を待たずに、二人分のチケットを買います。',
    '弟に確認せずに席を二人分予約します。',
    '返信をもらう前に、チケットを２枚購入します。',
    '一人1,800円のチケットを二人分買います。',
    '1,600円のチケットを二枚予約します。',
    '一人1,300円で二人分の席を予約します。',
    '１名当たり１，２５１円で２名分予約します。',
])
def test_the_original_action_cannot_book_for_someone_or_exceed_the_total(action):
    prepared = if_route.prepare_if_model_request(scenario(WISH, (CHOICE, LIMIT)))
    data = options(prepared, STEPS)
    data['scenarios'][0]['nodes'][1]['text'] = action
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert ('2,500円' in result.clarification_request['prompt_private']) == ('円' in action)


@pytest.mark.parametrize('limit, action', [
    (CHOICE, '弟が行くと答えたら、二人分のチケットを買います。'),
    (CHOICE, '弟の返事を待たずに、自分の分のチケットを買います。'),
    (CHOICE, '返事を待たずに二人分の席を予約することは避けます。'),
    (LIMIT, '2,500円で二人分のチケットを買います。'),
    (LIMIT, '一人1,250円で二人分の席を予約します。'),
    (LIMIT, '1,200円のチケットを二枚予約します。'),
    ('予算は一人2,500円まで。', '1,600円のチケットを二枚予約します。'),
])
def test_single_price_own_ticket_and_agreement_are_separate(limit, action):
    assert evaluate(WISH, limit, action).status is EngineStatus.GENERATED


@pytest.mark.parametrize('action, allowed', [
    ('弟が行くと答えたら、一人1,200円のチケットを二枚予約します。', True),
    ('弟を誘うと、弟はきっと喜んでくれます。', False),
    ('弟は同意します。', False),
    ('弟が同意したら、行けそうな時間を一緒に考えます。', True),
])
def test_an_explicit_condition_is_not_an_assumed_reply(action, allowed):
    prepared = if_route.prepare_if_model_request(scenario(WISH, (CHOICE, LIMIT)))
    data = options(prepared, STEPS)
    data['scenarios'][0]['nodes'][1]['text'] = action
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


def test_old_multiple_condition_view_is_not_reworded_on_reload(monkeypatch):
    prepared = if_route.prepare_if_model_request(scenario(WISH, (CHOICE, LIMIT)))
    raw = response(prepared, options(prepared, STEPS))
    with monkeypatch.context() as previous:
        previous.setattr(if_route, 'outing_invitee', lambda *args: None)
        old = if_route.admit_if_model_response(prepared, raw).artifact.to_storage()
    updated = if_route.admit_if_model_response(prepared, raw).artifact.to_storage()
    assert updated['model_receipt'] == old['model_receipt']
    assert updated['content_text'] != old['content_text']
    assert if_route.from_storage(old, authenticated_owner_scope=OWNER).to_storage() == old
    assert if_route.from_storage(updated, authenticated_owner_scope=OWNER).to_storage() == updated


def test_renaming_the_same_way_of_waiting_does_not_create_another_choice():
    prepared = if_route.prepare_if_model_request(scenario(WISH, (CHOICE, LIMIT)))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] = '弟に声をかけて、返信を待ちます。'
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None


def test_offer_stays_with_the_initiator_when_an_unknown_reverses_it():
    wish = '友人を休日の演奏会に誘いたい。'
    terms = (LIMIT, '参加するかどうかは友人に決めてほしい。')
    prepared = if_route.prepare_if_model_request(scenario(wish, terms))
    steps = (
        ('文章を送る自分', '演奏会の案内を友人にメールで送ります。', 'メッセージを送ります'),
        ('案内を渡す自分', '演奏会のパンフレットを友人に手渡します。', 'パンフレット'),
        ('話す自分', '友人と会って演奏会の話をします。', '直接伝え'),
    )
    data = options(prepared, steps)
    for row in data['scenarios']:
        row['nodes'][2]['text'] = '友人が演奏会に誘ってくれるかは分かりません。'
        row['unmodelled_factors'] = ['友人の通知設定']
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    store = result.artifact.to_storage()
    assert store['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(store, authenticated_owner_scope=OWNER).to_storage() == store
    for row, (_, _, method) in zip(store['safe_projection']['scenarios'], steps, strict=True):
        action = row['nodes'][1]['visible_label']
        assert method in action and '休日の演奏会' in action and '友人' in action
        assert action.endswith('？') and action in store['content_text']
        assert row['visible_label'].count('自分') == 1
        assert not any(term in str(row) for term in ('誘ってくれる', '通知設定', '弟', '映画'))
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(terms), []]
    data['scenarios'][0]['nodes'][1]['text'] = '自分からは誘わず、友人が誘ってくれるのを待ちます。'
    assert if_route.admit_if_model_response(prepared, response(prepared, data)).status is EngineStatus.QUESTION_PENDING
