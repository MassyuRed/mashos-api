"""Question-first observations on a disposable store, with a synthetic writer."""

from asyncio import run
from copy import deepcopy
import json
from uuid import uuid4

import httpx
import pytest

import emlis_thread_store
from cocolon_meaning_experience_engine.natural_reply import NaturalReply
from emlis_thread_service import EmlisThreadService, Q3_PROFILE
from piece_v2_contract import PieceContractError
from piece_v2_source_adapter import PieceSavedSourceAdapter
from test_b05_natural_refined_saved_pipeline import _bind, ONE, THREE
from test_emlis_natural_question_application import natural_questions as natural_questions
from test_emlis_natural_reply_application import _active_application_owner
from test_emlis_q3_application import qdb as qdb


def prepare_question_first(db, monkeypatch, tier, rounds, *, ending=None, failed_saves=0,
                           action_text='', answer_texts=None):
    owner, parent = str(uuid4()), str(uuid4())
    token = 'synthetic-question-first-piece-owner'
    memo = THREE if ending == 'stop' or rounds == 3 else ONE + '誘われたのに、悲しかった。' if rounds == 2 else ONE
    assert 'code' not in db.query('INSERT INTO auth.users VALUES ($1)', [owner])
    assert 'code' not in db.query('INSERT INTO public.profiles VALUES ($1,$2)', [owner, tier])
    result = db.query(
        "INSERT INTO public.emotions VALUES ($1,$2,(now()-interval '5 seconds') at time zone 'UTC',$3,$5,"
        "array['仕事'],array['不安'],$4::jsonb)",
        [parent, owner, memo, json.dumps([dict(type='不安', strength='medium')]), action_text])
    assert 'code' not in result
    _bind(db, monkeypatch, owner, token)
    calls = []

    async def provider(material):
        calls.append(json.loads(material.material_json))
        return NaturalReply('記録を受け取る合成の返事です。', 'synthetic-natural-provider', material.source_prefix_ref)

    service = EmlisThreadService(runtime_profile=Q3_PROFILE, natural_reply_source=provider, paid_question_policy=True)
    adapter = PieceSavedSourceAdapter()
    args = ('Bearer ' + token, parent)
    initial = current = run(service.start(owner, parent))
    assert current['state'] == 'AWAITING_ANSWER' and not current['current_observation'] and not calls
    with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
        run(adapter.resolve_original_source_ref(*args))
    remaining = failed_saves

    async def fail_save(name, payload, **kwargs):
        nonlocal remaining
        if remaining and any(e['kind'] == 'OBSERVATION' for e in payload.get('p_events', ())):
            remaining -= 1
            return httpx.Response(503, json={'code': '57P03'})
        return await db.rpc(name, payload, **kwargs)

    if failed_saves:
        monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', fail_save)
    answers = answer_texts or ('今は、私は嬉しい。', '今は、私は怖い。', '今は、私は寂しい。')
    for index in range(rounds):
        if index:
            assert current['state'] == 'AWAITING_CONTINUE' and not current['current_observation'] and not calls
            current = run(service.action(owner, current['thread_id'], action='continue',
                expected_revision=current['revision'], idempotency_key='continue-'+str(index)))
        assert current['state'] == 'AWAITING_ANSWER' and not current['current_observation'] and not calls
        current = run(service.answer(owner, current['thread_id'], question_id=current['pending_question']['question_id'],
            expected_revision=current['revision'], idempotency_key='answer-'+str(index),
            answer_text=answers[index], authored_at=db.query('SELECT clock_timestamp() AS t')['rows'][0]['t']))
    if ending:
        assert not calls and not current['current_observation']
        current = run(service.action(owner, current['thread_id'], action=ending,
            expected_revision=current['revision'], idempotency_key=ending,
            question_id=(current['pending_question'] or {}).get('question_id')))
    for index in range(failed_saves):
        assert current['can_retry']
        current = run(service.action(owner, current['thread_id'], action='retry_response',
            operation_id=current['operation_id'], expected_revision=current['revision'],
            idempotency_key='retry-'+str(index)))
    assert current['state'] == 'COMPLETED' and current['current_observation']
    assert len(calls) == 1 and calls[0].get('response_purpose', {}).get('stage', 'FINAL') == ('REFINED' if rounds else 'FINAL')
    assert run(service.get(owner, parent))['current_observation'] == current['current_observation']
    snapshot = run(service.store.read(owner, input_id=parent))
    assert snapshot['thread']['data']['question_first'] is True
    assert sum(e['kind'] == 'OBSERVATION' for e in snapshot['events']) == 1
    if rounds:
        selected = dict(supplemental_answer_identity=snapshot['thread']['latest_answer_event_id'], opted_in=True)
        handoff = run(adapter.resolve_refined_handoff(*args, **selected))
        reference = run(adapter.resolve_refined_source_ref(*args, **selected))
        assert handoff.supplemental.answer_text_private == answers[rounds-1]
        assert run(adapter.revalidate_refined_handoff(args[0], handoff, opted_in=True)) == handoff
    else:
        handoff = run(adapter.resolve_original_handoff(*args))
        reference = run(adapter.resolve_original_source_ref(*args))
        assert reference['supplemental_answer_identity'] is None
        assert run(adapter.revalidate_original_handoff(args[0], handoff)) == handoff
    assert reference['emlis_observation_result_identity'] == current['current_observation']['event_id']
    state = dict(case_id='question-first', tier=tier, owner=owner, source_id=parent, token=token,
        frame_target_origin=None, answer_text=answers[rounds-1] if rounds else None,
        original=snapshot['original'], source_ref=reference,
        request=dict(source_ref=reference, requested_format=None,
            visual_selection=dict(theme_id=None, aspect_ratio=None, branding_mode=None)),
        initial_dto=initial, completed_dto=current, snapshot_before=snapshot,
        counts=dict(q2_start=1, q2_answer=rounds, piece_generation_entry=0, piece_review=0,
            preview_rpc=0, visual_rpc=0, save_rpc=0, external_model_provider=0))
    return state, handoff, calls


@pytest.mark.parametrize('tier,rounds,ending,failed_saves', [
    ('plus', 0, 'skip', 0), ('plus', 0, 'skip', 1), ('plus', 1, None, 0), ('plus', 1, None, 2),
    ('premium', 1, 'stop', 0), ('premium', 2, 'stop', 0),
    ('premium', 2, None, 0), ('premium', 3, None, 0),
])
def test_current_source_uses_only_the_final_receipt(qdb, monkeypatch, tier, rounds, ending, failed_saves):
    prepare_question_first(qdb, monkeypatch, tier, rounds, ending=ending, failed_saves=failed_saves)


@pytest.mark.parametrize('answer', [
    '前はいつも一緒に写真を撮っていた友達が、今回は来られないからです。',
    'みんなで撮りに行くのは久しぶりで、前と同じように話せるか心配だったからです。',
])
def test_selected_answer_keeps_the_invitation_in_the_thought_and_excludes_action_dialogue(
        natural_questions, qdb, monkeypatch, answer):
    from dataclasses import replace
    from cocolon_meaning_experience_engine.natural_reply import QWEN_9B_NATURAL_ALIAS
    from cocolon_meaning_experience_engine.piece_semantic_admission import (
        piece_model_source_plan, prepare_piece_model_request,
    )
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE, realize_piece_model_artifact
    from piece_v2_preview_service import _model_source_request

    memo = 'ずっと楽しみにしていた撮影会に誘われたのに、少し寂しかった。'
    action = '友達から「日曜、久しぶりにみんなで写真を撮りに行かない？」と連絡が来た。「行くよ」と返して、カレンダーに予定を入れた。'
    user, parent, _, calls = natural_questions(tier='plus', memo=memo)
    assert 'code' not in qdb.query(
        "UPDATE public.emotions SET memo_action=$2, category=array['趣味','人間関係'], "
        "emotion_details=$3, emotions=array['悲しみ'] WHERE id=$1",
        [parent, action, json.dumps([dict(type='悲しみ', strength='weak')])])

    async def provider(material):
        calls.append(material)
        return NaturalReply('撮影会に誘われたとき、少し寂しかったのですね。',
                            QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)

    provider.model = QWEN_9B_NATURAL_ALIAS
    service = _active_application_owner(monkeypatch, provider, 'paid', display_name='テスト')
    service.kokoro_comparison_source = service.watashi_map_source = None
    first = run(service.start(user, parent))
    assert first['state'] == 'AWAITING_ANSWER' and not first['current_observation'] and not calls
    _bind(qdb, monkeypatch, user, 'synthetic')
    question_id = first['pending_question']['question_id']
    final = run(service.answer(user, first['thread_id'], question_id=question_id,
        expected_revision=first['revision'], idempotency_key='answer', answer_text=answer,
        authored_at=qdb.query('SELECT clock_timestamp() AS t')['rows'][0]['t']))
    assert final['body_state'] == 'REFINED' and len(calls) == 1
    snapshot = run(service.store.read(user, input_id=parent))
    handoff = run(PieceSavedSourceAdapter().resolve_refined_handoff('Bearer synthetic', parent,
        supplemental_answer_identity=snapshot['thread']['latest_answer_event_id'], opted_in=True))
    assert handoff.received_reason_question_id == question_id
    profile = MODEL_MEMO_SELECTION_PROFILE

    def plan_for(saved):
        request = _model_source_request(saved, {'requested_format': None})
        return piece_model_source_plan(request, realization_profile=profile)

    # The saved dialogue is needed for freshness, not as an extra Piece
    # paragraph. Only the actual question licenses this dependent answer.
    assert handoff.original.original_payload()['memo_action'] == action
    bound = _model_source_request(handoff, {'requested_format': None})
    prepared = prepare_piece_model_request(bound, realization_profile=profile)
    assert 'カレンダー' not in prepared.private_json and '行くよ' not in prepared.private_json
    assert bound.source.original.original_text == memo
    assert json.loads(bound.source.original.saved_original_json)['memo_action'] is None
    with pytest.raises(PieceContractError, match='piece_refined_answer_not_self_contained'):
        plan_for(replace(handoff, received_reason_question_id=None))
    with pytest.raises(PieceContractError, match='piece_refined_question_binding'):
        plan_for(replace(handoff, received_reason_question_id='another-question'))
    meaning, plan = plan_for(handoff)

    def realize(*blocks):
        return realize_piece_model_artifact(meaning, plan, body_blocks=blocks,
            tier='plus', requested_format=None, realization_profile=profile)

    assert realize(memo, answer).body_blocks == (memo, answer)
    for turns in (action, action.replace('友達から', '私から'),
                  action.replace('行くよ', '行かないよ'), action.replace('と返して', 'と言われて'),
                  action.split('。')[0] + '。'):
        with pytest.raises(PieceContractError):
            realize(memo, turns, answer)
        with pytest.raises(PieceContractError):
            realize(memo + turns, answer)
    for blocks in ((memo.replace('誘われた', '誘った'), answer),
                   (memo, '忙しかったからです。'), (memo,), (answer, memo)):
        with pytest.raises(PieceContractError):
            realize(*blocks)


@pytest.mark.parametrize('tier,rounds,ending', [
    ('plus', 0, 'skip'), ('plus', 1, None), ('premium', 1, 'stop'), ('premium', 3, None),
])
def test_question_and_receipt_cannot_be_substituted(qdb, monkeypatch, tier, rounds, ending):
    state, handoff, _ = prepare_question_first(qdb, monkeypatch, tier, rounds, ending=ending)
    adapter = PieceSavedSourceAdapter()
    token = 'Bearer '+state['token']
    if rounds:
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            run(adapter.resolve_refined_handoff(token, state['source_id'],
                supplemental_answer_identity=handoff.supplemental.answer_id, opted_in=False))
    else:
        candidate = run(adapter.generate_original_candidate_from_saved_state(token, state['source_id']))
        assert candidate['source_lineage']['semantic_source_roles'] == ['original_input']
        assert candidate['candidate']['piece_text'] == state['original']['memo']

    real_read = adapter._store.read_piece_source
    for change in ('format', 'question_attempt', 'first_finish', 'receipt', 'body', 'source', 'extra_call',
                   *(['final_request'] if ending else []), *(['checkpoint'] if rounds else [])):
        async def changed(*args, **kwargs):
            current = deepcopy(await real_read(*args, **kwargs))
            events = current['events']
            by_kind = lambda k: next(e for e in events if e['kind'] == k)
            operation = lambda stage: next(e for e in events if e['kind'] == 'OPERATION'
                                             and e['payload'].get('stage') == stage)
            if change == 'format':
                current['thread']['data'].pop('question_first')
            elif change == 'question_attempt':
                by_kind('QUESTION')['attempt_id'] = by_kind('OBSERVATION')['attempt_id']
            elif change == 'first_finish':
                events.remove(next(e for e in events if e['payload'].get('status') == 'AWAITING_ANSWER'))
            elif change == 'receipt':
                operation('NATURAL_REPLY_RECEIVED')['payload']['reply']['text'] = '別の応答です。'
            elif change == 'body':
                by_kind('OBSERVATION')['round_index'] = 0
            elif change == 'source':
                operation('NATURAL_REPLY_CALL_STARTED')['payload']['source_prefix_ref'] = 'other'
            elif change == 'extra_call':
                extra = deepcopy(operation('NATURAL_REPLY_CALL_STARTED'))
                extra.update(id=str(uuid4()), seq=events[-1]['seq']+1)
                events.append(extra)
            elif change == 'final_request':
                events.remove(operation('NATURAL_FINAL_REQUESTED'))
            elif change == 'checkpoint':
                by_kind('MEANING_UPDATE')['payload']['answer_update']['question_ref'] = 'other'
            return current

        monkeypatch.setattr(adapter._store, 'read_piece_source', changed)
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            if rounds:
                run(adapter.revalidate_refined_handoff(token, handoff, opted_in=True))
            else:
                run(adapter.revalidate_original_handoff(token, handoff))
