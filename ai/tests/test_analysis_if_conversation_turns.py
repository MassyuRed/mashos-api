"""A record-based answer does not remove the self-question from three IF choices."""
import json

import pytest

from test_analysis_if_explicit_limits import evaluate, EngineStatus
from test_analysis_if_reflection_context import (
    saved_map, RELEVANT_ANSWER, RELEVANT_ID, UNRELATED_ANSWER, QUESTION,
)
from test_analysis_if_routes import packet, response, if_route, _everyday_options, source
from test_analysis_if_service import MemoryRpc, request_body, service, store, OWNER


INTENT = '打ち合わせで自分の意見を伝えたい。'
LIMIT = '相手が話している間は、話を遮りたくない。'
CONDITION = 'お互いに最後まで話を聞く時間を取れること。'


@pytest.mark.parametrize('limit, action, allowed', [
    (LIMIT, '相手の話を途中で遮ります。', False),
    (LIMIT, '相手の話をさえぎって意見を伝えます。', False),
    (LIMIT, '相手が話し終わる前に口を挟みます。', False),
    (LIMIT, '相手の話に割り込んで、私の考えを伝えます。', False),
    (LIMIT, '相手が話している途中で発言します。', False),
    ('後輩の話をさえぎらない。', '後輩の話を遮って質問します。', False),
    ('先生の話を遮りません。', '先生の話に割り込みます。', False),
    ('友だちの話を遮りたくない。', '友人が話し終える前に意見を伝えます。', False),
    ('妹の説明を途中で遮らない。', '姉の話に割り込んで質問します。', True),
    ('以前は妹の話を遮りたくなかった。', '妹の話を途中で遮ります。', True),
    (LIMIT, '相手が話している間にメモを取り、後で発言します。', True),
    (LIMIT, '話し終わるまで口を挟まずに待ちます。', True),
    (LIMIT, '相手の話に割り込むのはやめます。', True),
    (LIMIT, '相手の話を遮ってはいけないと考えます。', True),
    ('相手の話を遮りたくない。', '相手の話を遮ってはいけないと考えます。', True),
    ('相手の話を遮りたくない。', '相手の話を遮っていません。', True),
    (LIMIT, '自分の話を途中で切り上げて、相手に質問します。', True),
])
def test_interruptions_are_distinct_from_what_happens_afterwards(limit, action, allowed):
    result = evaluate(INTENT, limit, action)
    if allowed:
        assert result.status is EngineStatus.GENERATED, result.reason_codes
    else:
        assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact
        assert '話し終わる' in result.clarification_request['prompt_private']


STEPS = (
    ('発言する前に許可を求める自分', '相手が話し終わったら、自分の意見を話してもいいか尋ねます。',
     '発言の時間が残っている', 'ひと声かける'),
    ('一度メモを取る自分', '言いたいことをメモに残し、相手が話し終わってから自分の意見を伝えます。',
     '手元に紙がある', '書き留めて'),
    ('後で文章で伝える自分', '打ち合わせの後で、自分の考えを文章にして送ります。',
     '連絡先が分かる', '後から書いて'),
)

RECURRING_CHOICES = (
    ('順番を相談する自分', '打ち合わせの始めに、発言の順番を相談します。話し合って全員が話せる時間を決めます。',
     '打ち合わせの最初に時間を取れる', '人と関わる自分'),
    ('話し終えるのを待つ自分', '相手の話が終わってから自分の意見を述べます。意見が違うときも相手の言葉を待ちます。',
     '会議中に発言の時間が残っている', '自分を思い浮かべる'),
    ('考えをまとめる自分', '先に考えを紙にまとめてから意見を伝えます。自分が何を大切にしたいかを整理します。',
     '手元に紙がある', '選び方を続ける自分'),
)


@pytest.mark.asyncio
@pytest.mark.parametrize('steps', [STEPS, RECURRING_CHOICES])
@pytest.mark.parametrize('answered', [True, False])
async def test_three_ways_to_take_a_turn_keep_their_own_graph_and_saved_direction(
        saved_map, monkeypatch, answered, steps):
    rpc = MemoryRpc(saved_map)

    async def dispatch(name, params):
        if name == 'deep_insight_question_by_id':
            assert params == dict(p_user_id=OWNER, p_question_id=RELEVANT_ID)
            return dict(id=RELEVANT_ID, lane='records' if answered else 'theme',
                        answer_text=RELEVANT_ANSWER, answered_at='2026-10-10T15:00:00+00:00',
                        question_text=QUESTION)
        return await rpc(name, params)

    monkeypatch.setattr(store, '_rpc', dispatch)
    monkeypatch.setattr(service, 'observed_mode', lambda: 'development')

    async def propose(prepared):
        material = json.loads(prepared.messages()[1]['content'])
        assert material.get('reflection_answers', []) == (
            [dict(anchors=['n1'], text=RELEVANT_ANSWER)] if answered else [])
        assert UNRELATED_ANSWER not in prepared.messages_json
        data = packet(prepared)
        for row, (title, action, unknown, _) in zip(data['scenarios'], steps, strict=True):
            row['label'] = title
            row['nodes'][1]['text'] = action
            row['nodes'][2]['text'] = unknown + 'かは分かりません。'
            row['frictions'] = ['伝えたいことをまとめること']
            row['unmodelled_factors'] = [unknown + 'かどうか']
        if answered:
            first = data['scenarios'][0]
            first['required_conditions'].append(dict(condition_id='turn', text=CONDITION, source_refs=[]))
            first['edges'][0]['condition_refs'].append('turn')
        data['scenarios'].reverse()
        return response(prepared, data)

    body = request_body(saved_map, count=3)
    body.update(branch_intent_text=INTENT, constraint_texts=[LIMIT])
    created = await service.create_scenario_set(OWNER, body, model_source=propose)
    read = await service.get_artifact(OWNER, 'scenario_set', created['id'])
    assert read['projection'] == created['projection']
    assert RELEVANT_ANSWER not in json.dumps(read['projection'], ensure_ascii=False)
    rows = read['projection']['scenarios']
    for row, (title, step, unknown, word) in zip(rows, reversed(steps), strict=True):
        assert row['visible_label'] == title
        action = row['nodes'][1]['visible_label']
        assert action.startswith(step) and word in action
        assert action.endswith('？') and action.count('？') == 1
        assert row['nodes'][2]['visible_label'] == unknown + 'かは分かりません。'
        expected = [LIMIT, CONDITION] if answered and row is rows[-1] else [LIMIT]
        assert row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == expected
        assert row['frictions'] == ['伝えたいことをまとめること']
    selected = rows[1]['scenario_ref']
    saved = await service.save_intent(OWNER, dict(source_scenario_set_ref=created['scenario_set_ref'],
        selected_scenario_ref=selected, user_note='次の機会に考えます。', idempotency_key='turn-choice'))
    reread = await service.get_artifact(OWNER, 'saved_intent', saved['id'])
    assert reread['projection'] == saved['projection']
    assert reread['projection']['selected_scenario_ref'] == selected


@pytest.mark.parametrize('step', [
    '相手が話し終わったら、意見を話してもいいか尋ねるのはやめます。',
    '「今は話してもいいか尋ねます」と紙に書き留めます。',
    '話し終わってから意見を伝えて、メモを取ります。',
    '後でメールを送ります。',
])
def test_ambiguous_or_reversed_sequence_does_not_create_a_new_way_of_choosing(step):
    assert if_route._conversation_turn(step) is None


@pytest.mark.parametrize('interrupt', [False, True])
def test_pauses_are_not_an_invitation_to_interrupt_or_guess_the_listeners_feelings(interrupt):
    prepared, draft = _everyday_options('会議で私の考えを述べたい。', '同僚の話をさえぎらない。', (
        ('話を待つ自分', '同僚の話の合間を見て、私の考えを最後にまとめて話す。', '意見が通る'),
        ('記録する自分', '同僚の発言をメモし、自分の視点を補足する。', '補足が役に立つ'),
        ('質問で導く自分', '同僚の話の要点を質問で確かめ、自分の考えを伝える。', '相手の防御心を起こす'),
    ))
    if interrupt:
        draft['scenarios'][0]['nodes'][1]['text'] = '同僚の話をさえぎって、私の考えを最後にまとめて話す。'
    for row in draft['scenarios']:
        row['edges'][0]['condition_refs'] = []
    draft['scenarios'].reverse()
    raw = response(prepared, draft)
    result = if_route.admit_if_model_response(prepared, raw)
    if interrupt:
        assert result.status is EngineStatus.QUESTION_PENDING and not result.artifact
        return
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    assert '防御心' not in str(rows) and '合間' not in str(rows)
    for row, choice in zip(rows, ('受け取り方', 'メモ', '一つに絞って'), strict=True):
        idea = row['nodes'][1]['visible_label']
        assert '同僚' in idea and choice in idea and idea.count('？') == 1 and idea.endswith('？')
        assert row['edges'][0]['visible_condition_labels'] == ['同僚の話をさえぎらない。']
        assert row['edges'][1]['visible_condition_labels'] == []
        assert row['frictions'] and row['unmodelled_factors']
    ref = rows[1]['scenario_ref']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref, selection_source=source('selected', ref),
        saved_at='2026-12-15T15:20:00+00:00').to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
