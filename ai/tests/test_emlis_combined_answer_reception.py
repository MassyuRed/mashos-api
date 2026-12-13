"""Question-only turns, including a model receipt saved after a failed final write."""
import json

import httpx
import pytest

import emlis_thread_store
from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS, SelfHostedNaturalReplySource
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_premium_received_answer_replay import MEMO, ANSWERS, RAW, EVENTS
from test_emlis_q2_application import answer, run


def _replay(owner_patch, raw, calls):
    def complete(request):
        calls.append(json.loads(json.loads(request.content)['messages'][-1]['content']))
        return httpx.Response(200, json={'model': QWEN_9B_NATURAL_ALIAS, 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}},
        ]})

    provider = SelfHostedNaturalReplySource(endpoint='https://model.invalid/v1/chat/completions',
        model=QWEN_9B_NATURAL_ALIAS, api_key='replay-only', transport=httpx.MockTransport(complete))
    owner = _active_application_owner(owner_patch, provider, 'paid', initial_follow=True)
    owner.kokoro_comparison_source = owner.watashi_map_source = None
    return owner


def test_plus_reason_and_both_original_fields_survive_final_write_retry(natural_questions, qdb, monkeypatch):
    memo = 'ずっと楽しみにしていた撮影会に誘われたのに、少し寂しかった。'
    action = '友達から「日曜、久しぶりにみんなで写真を撮りに行かない？」と連絡が来た。「行くよ」と返して、カレンダーに予定を入れた。'
    reason = 'いつも一緒に行っていた友人が、今度は来られないからです。'
    user, parent, _, _ = natural_questions(tier='plus', memo=memo)
    qdb.query("update public.emotions set memo_action=$2, category=array['趣味','人間関係'], "
              "emotions=array['悲しみ'], emotion_details=$3 where id=$1",
              [parent, action, json.dumps([dict(type='悲しみ', strength='weak')])])
    calls = []
    reply = '楽しみにしていた撮影会に誘われて、いつも一緒に行っていたご友人が今回は来られないことに、少し寂しさを感じたのですね。'
    owner = _replay(monkeypatch, reply, calls)
    opened = run(owner.start(user, parent))
    assert not calls and not opened['current_observation']
    question = opened['pending_question']['text']
    assert '少し寂しさ' in question

    async def fail_save(name, payload, **kwargs):
        if any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
            return httpx.Response(503, json={'code': '57P03'})
        return await qdb.rpc(name, payload, **kwargs)

    with monkeypatch.context() as failure:
        failure.setattr(emlis_thread_store, 'sb_post_rpc', fail_save)
        failed = run(answer(owner, user, opened, reason))
    assert failed['state'] == 'RESPONSE_FAILED' and failed['can_retry']
    restarted = _replay(monkeypatch, reply, calls)
    done = run(restarted.action(user, failed['thread_id'], action='retry_response',
        expected_revision=failed['revision'], idempotency_key='save-combined-answer',
        operation_id=failed['operation_id']))
    assert done['state'] == 'COMPLETED' and done == run(restarted.get(user, parent))
    assert done['answer_assessment'] == 'RESOLVED' and done['body_state'] == 'REFINED'
    assert [row['kind'] for row in done['timeline']] == ['QUESTION', 'ANSWER', 'OBSERVATION']
    assert done['current_observation']['text'] == reply
    body, = calls
    sent = json.dumps(body, ensure_ascii=False)
    assert all(text in sent for text in (memo, action, question, reason))


@pytest.mark.parametrize('count,end', [(1, 'stop'), (1, 'skip'), (2, 'stop'), (2, 'skip'), (3, None)])
def test_premium_final_writer_receives_only_answered_pairs(natural_questions, qdb, monkeypatch, count, end):
    user, parent, _, _ = natural_questions(tier='premium', memo=MEMO)
    qdb.query("update public.emotions set category=array['生活'], emotions=array['悲しみ'], emotion_details=$2 where id=$1",
              [parent, json.dumps([dict(type='悲しみ', strength='medium')])])
    calls, prompts = [], []
    owner = _replay(monkeypatch, RAW[count], calls)
    dto = run(owner.start(user, parent))

    def act(name):
        return run(owner.action(user, dto['thread_id'], action=name,
            question_id=(dto.get('pending_question') or {}).get('question_id'),
            expected_revision=dto['revision'], idempotency_key=f'combined-{name}-{dto["revision"]}'))

    for i in range(count):
        assert not calls and not dto['current_observation']
        prompts.append(dto['pending_question']['text'])
        dto = run(answer(owner, user, dto, ANSWERS[i], f'combined-answer-{i}'))
        if i < 2:
            assert not calls and not dto['current_observation'] and dto['can_continue']
            if i + 1 < count or end == 'skip':
                dto = act('continue')
    if end:
        assert not calls
        dto = act(end)
    assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, parent))
    assert sum(row['kind'] == 'OBSERVATION' for row in dto['timeline']) == 1
    text = dto['current_observation']['text']
    assert '特別な証' not in text and all(event in text for event in EVENTS[:count])
    body, = calls
    received = body['records'][0]['unresolved_sources']
    assert received[0]['fields']['memo'] == MEMO
    assert [row['fields']['memo'] for row in received[1:]] == list(ANSWERS[:count])
    assert [row['ai_question_context'] for row in received[1:]] == prompts


@pytest.mark.parametrize('text,historical,resolved', [
    ('初めて一人で任されたからです。', False, True),
    ('友人が今度は来られないからです。', False, True),
    ('妹が怖かったからです。', False, False),
    ('別の日は一人だったからです。', False, False),
    ('初めて一人で任されたからです。', True, False),
])
def test_explicit_reason_belongs_to_the_asked_reaction_only(text, historical, resolved):
    from dataclasses import replace
    from cocolon_meaning_experience_engine.emlis_answer_update import prepare_emlis_meaning, build_updated_grounded_plan
    from cocolon_meaning_experience_engine.emlis_question import question_candidate
    from cocolon_meaning_experience_engine.emlis_question_wording import legacy_question_prompt
    from cocolon_meaning_experience_engine.emlis_thread_contracts import SupplementalAnswerSource
    from test_cmee_emlis_q3_thread import begin

    request = begin('温室の水やりを頼まれたのに、少し怖かった。')
    initial = prepare_emlis_meaning(request)
    _, question = question_candidate(initial.thread, initial.original_plan, parent_request_id=request.request_id,
                                     allow_affect_question=True)
    if historical:
        question = replace(question, prompt_private=legacy_question_prompt(question.prompt_private))
    control = request.emlis_thread
    reply = SupplementalAnswerSource('first-answer', control.thread_id, question.question_id,
        1, control.original_source_ref, text, '2026-09-11T01:00:00Z')
    context = replace(control.question_control_context, pending_question=question, issued_count=1,
        asked_target_refs=(question.decision.target_ref,), issued_questions=(question,))
    updated = replace(control, answers=(reply,), current_round=1, question_control_context=context)
    prepared = prepare_emlis_meaning(replace(request, emlis_thread=updated))
    plan = build_updated_grounded_plan(prepared)
    causes = [r for r in plan.relations if r.type == 'user_stated_cause']
    if resolved:
        assert prepared.checkpoint.assessment_status == 'RESOLVED'
        relation, = causes
        assert relation.from_nucleus_id == prepared.accepted_nuclei[0].nucleus_id
        assert relation.to_nucleus_id in question.decision.affected_meaning_refs
        assert next(n.kind for n in plan.nuclei if n.nucleus_id == relation.to_nucleus_id) == 'reaction'
    else:
        assert prepared.checkpoint.assessment_status == 'UNRESOLVED' and not causes
