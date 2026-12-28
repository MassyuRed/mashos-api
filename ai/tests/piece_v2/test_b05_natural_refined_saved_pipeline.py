"""Current natural Q3 answer -> existing refined Piece, over isolated SQL.

The Emlis provider and Piece HTTP response are synthetic; this verifies actual
source/receipt/checkpoint/SQL lifecycle, not GPU prose or native bitmap quality.
"""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
import api_account_visibility
import emlis_thread_store
from cocolon_meaning_experience_engine.natural_reply import NaturalReply, QWEN_9B_NATURAL_ALIAS
from emlis_thread_service import EmlisThreadService, Q3_PROFILE
from piece_v2_contract import PieceContractError
from piece_v2_source_adapter import PieceSavedSourceAdapter
from test_emlis_two_preparations import consent as consent
from test_emlis_q2_application import answer as answer_question
from test_emlis_natural_reply_application import (
    _archived_text, _pre_rollout_application_owner, _natural_failure_diagnostics, _observe_initial_natural_failures,
)
from test_cmee_piece_request_saved_pipeline import saved_piece_db
from test_b05_piece_model_saved_pipeline import _provider
from test_b05_refined_preview_saved_pipeline import (
    refined_pipeline_db, _finish_refined_pipeline, _prepare_refined_pipeline,
)
from test_b05_refined_source_fence_sql import (
    _catalog, _canonical_lineage, _RECORD, _issue_args, _saved_args,
    _mutation_args, _piece_state, rpc, _update,
)

ROOT = Path(__file__).parents[3]
MIGRATION = ROOT/'supabase/migrations/20261113085044_piece_natural_refined_source_fence.sql'
ONE = '褒められたのに、嬉しくなかった。'
THREE = ONE+'誘われたのに、悲しかった。頼まれたのに、寂しかった。'
ANSWER = '今は、私は嬉しい。'
run = asyncio.run


@pytest.fixture(scope='module')
def natural_refined_db(refined_pipeline_db):
    db = refined_pipeline_db
    before = _catalog(db)
    sql = MIGRATION.read_text()
    if sql.strip():
        db.proc.stdin.write(json.dumps(dict(sql=sql,script=True))+'\n');db.proc.stdin.flush()
        applied = json.loads(db.proc.stdout.readline())
        assert 'code' not in applied, applied
    target_fence = ROOT/'supabase/migrations/20261113120502_piece_frame_target_dependency_fence.sql'
    db.proc.stdin.write(json.dumps(dict(sql=target_fence.read_text(),script=True))+'\n');db.proc.stdin.flush()
    assert 'code' not in json.loads(db.proc.stdout.readline())
    later_fence = ROOT/'supabase/migrations/20261113131810_piece_natural_later_add_answer.sql'
    db.proc.stdin.write(json.dumps(dict(sql=later_fence.read_text(),script=True))+'\n');db.proc.stdin.flush()
    assert 'code' not in json.loads(db.proc.stdout.readline())
    db.natural_refined_catalog = (before, _catalog(db))
    shared_material_fence = ROOT/'supabase/migrations/20261114124000_piece_shared_analysis_material_fence.sql'
    db.proc.stdin.write(json.dumps(dict(sql=shared_material_fence.read_text(),script=True))+'\n');db.proc.stdin.flush()
    assert 'code' not in json.loads(db.proc.stdout.readline())
    db.proc.stdin.write(json.dumps(dict(script=True,sql="""
        CREATE FUNCTION pg_temp.refined_try_rpc(statement text) RETURNS jsonb
        LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
        DECLARE result jsonb;
        BEGIN EXECUTE statement INTO result; RETURN result;
        EXCEPTION WHEN OTHERS THEN RETURN jsonb_build_object('code',SQLSTATE,'message',SQLERRM);
        END; $$;
    """))+'\n');db.proc.stdin.flush()
    assert 'code' not in json.loads(db.proc.stdout.readline())
    return db


def _bind(db, monkeypatch, owner, token):
    async def verify(value):
        assert value == token
        return owner
    monkeypatch.setattr(api_account_visibility, '_resolve_user_id_from_token', verify)
    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', db.rpc)




def _prepare_natural(db, monkeypatch, *, tier='premium', stopped=False, case_id='natural', with_history=False,
                     with_frame_target=False, rounds=1, action_text='', first_answer=ANSWER, memo_text=None,
                     failed_refined_saves=0, prior_frame_feedback=None, paid_reply_bodies=None, selection='不安',
                     following_answers=('今は、私は怖い。', '今は、私は寂しい。'), category='仕事', strength='medium'):
    owner, parent = str(uuid4()), str(uuid4())
    token = 'synthetic-natural-refined-owner'
    _update(db, 'insert into auth.users values ($1)', [owner])
    _update(db, 'insert into public.profiles values ($1,$2)', [owner,tier])
    memo = THREE if stopped or rounds == 3 else ONE+'誘われたのに、悲しかった。' if rounds == 2 else ONE
    if memo_text is not None:
        memo = memo_text
    _update(db, "insert into public.emotions values ($1,$2,(now()-interval '5 seconds') at time zone 'UTC',$3,$5,array[$7::text],array[$6::text],$4::jsonb)",
        [parent,owner,memo,json.dumps([dict(type=selection,strength=strength)],ensure_ascii=False),action_text,selection,category])
    past = str(uuid4()) if with_history else None
    if past:
        _update(db, "insert into public.emotions values ($1,$2,(now()-interval '1 day') at time zone 'UTC',$3,'',array['仕事'],array['不安'],$4::jsonb)",
            [past,owner,ONE,json.dumps([dict(type='不安',strength='medium')],ensure_ascii=False)])
    _bind(db,monkeypatch,owner,token)
    if prior_frame_feedback is not None:
        from test_emlis_natural_frames_application import _past
        _past(db, user=owner, memo=memo)
    calls = []
    async def provider(material):
        data = json.loads(material.material_json)
        calls.append(data)
        if paid_reply_bodies is not None:
            text = paid_reply_bodies[bool(data['current_answers'])]
            if callable(text):
                text = text(json.loads(material.writer_material_json))
            return NaturalReply(text, QWEN_9B_NATURAL_ALIAS, material.source_prefix_ref)
        return NaturalReply('記録を受け取る合成の返事です。', 'synthetic-natural-provider', material.source_prefix_ref)
    if paid_reply_bodies is not None:
        provider.model = QWEN_9B_NATURAL_ALIAS
        service = _pre_rollout_application_owner(monkeypatch, provider, 'paid')
    else:
        service = EmlisThreadService(runtime_profile=Q3_PROFILE,natural_reply_source=provider)
    phases = _observe_initial_natural_failures(service, monkeypatch, calls)
    frame_origin = None
    if with_frame_target:
        from test_emlis_frame_feedback_context import _cross_frame
        _, frame_origin, parent, _, service, calls, _ = _cross_frame((owner,parent,service,calls), db)
        calls.clear()
        service.natural_reply_source = provider
    initial = run(service.start(owner,parent))
    assert initial['state']=='AWAITING_ANSWER' and initial['issued_count']==1, _natural_failure_diagnostics(
        service, owner, parent, initial, calls, phases, phase='initial_start', case_id=case_id,
        tier=tier, rounds=rounds, stopped=stopped)
    if prior_frame_feedback is not None:
        frame, = initial['interpretive_frames']
        assert frame['input_id'] != parent
        status, correction_text = prior_frame_feedback
        initial = run(service.frame_feedback(owner, initial['thread_id'], frame_ref=frame['frame_ref'],
            status=status, correction_text=correction_text, expected_revision=initial['revision'],
            idempotency_key='first-past-frame-feedback'))

    remaining_failed_saves = failed_refined_saves

    async def fail_refined_save(name, payload, **kwargs):
        nonlocal remaining_failed_saves
        if remaining_failed_saves and any(event['kind'] == 'OBSERVATION' for event in payload.get('p_events', ())):
            remaining_failed_saves -= 1
            return httpx.Response(503, json={'code': '57P03'})
        return await db.rpc(name, payload, **kwargs)

    if failed_refined_saves:
        monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', fail_refined_save)
    completed = initial
    texts = (first_answer, *following_answers)
    for index in range(rounds):
        authored = db.query('select clock_timestamp() as authored')['rows'][0]['authored']
        completed = run(service.answer(owner,completed['thread_id'],
            question_id=completed['pending_question']['question_id'],expected_revision=completed['revision'],
            idempotency_key='natural-answer-'+str(index+1),answer_text=texts[index],authored_at=authored))
        for retry_number in range(failed_refined_saves if index == 0 else 0):
            assert completed['can_retry']
            completed = run(service.action(owner, completed['thread_id'], action='retry_response',
                expected_revision=completed['revision'], idempotency_key=f'failed-save-retry-{index}-{retry_number}',
                operation_id=completed['operation_id']))
        if index < rounds-1:
            completed = run(service.action(owner,completed['thread_id'],action='continue',
                expected_revision=completed['revision'],idempotency_key='natural-continue-'+str(index+1)))
    if stopped:
        assert completed['state']=='AWAITING_CONTINUE'
        before_stop = completed['current_observation']
        if paid_reply_bodies is not None:
            # Old data still has an intermediate response. It remains private
            # until the person finishes, then exactly that reply is reused.
            latest = run(service.store.read(owner, input_id=parent))['thread']['last_observation_event_id']
            before_stop = dict(event_id=latest, text=_archived_text(service, owner, parent, completed))
        completed = run(service.action(owner,completed['thread_id'],action='stop',
            expected_revision=completed['revision'],idempotency_key='natural-stop'))
        assert completed['current_observation']==before_stop
    assert completed['state']=='COMPLETED' and completed['body_state']=='REFINED'
    assert completed['meaning_updated'] and completed['answer_assessment']=='RESOLVED'
    assert len(calls)==rounds+1 and calls[-1]['response_purpose']=={'stage':'REFINED'}
    snapshot = run(service.store.read(owner,input_id=parent))
    if past:
        assert [row['input_id'] for row in calls[0]['past_user_records']]==[past]
        assert [row['input_id'] for row in calls[1]['past_user_records']]==[past]
        # Newer matching inputs cannot replace the cohort consumed by either
        # saved reply. The legacy context() would select these instead.
        for _ in range(7):
            _update(db, "insert into public.emotions values ($1,$2,(now()-interval '1 hour') at time zone 'UTC',$3,'',array['仕事'],array['不安'],$4::jsonb)",
                [str(uuid4()),owner,ONE,json.dumps([dict(type='不安',strength='medium')],ensure_ascii=False)])
        related=run(service.store.related_context(owner,parent,context_guards=snapshot['thread']['data']['context_guards']))
        assert [row['guard'][0] for row in related['history']]==[past]
        assert past not in [row['guard'][0] for row in run(service.store.context(owner,parent))['history']]
    cp = next(e['payload'] for e in snapshot['events'] if e['id']==snapshot['thread']['current_meaning_event_id'])
    assert cp['answer_update']['disposition']=='MATERIAL_UPDATE'
    assert all(x['operation']=='ADD' for x in cp['answer_update']['updates'])
    answer_id = snapshot['thread']['latest_answer_event_id']
    adapter = PieceSavedSourceAdapter()
    handoff = run(adapter.resolve_refined_handoff('Bearer '+token,parent,
        supplemental_answer_identity=answer_id,opted_in=True))
    reference = run(adapter.resolve_refined_source_ref('Bearer '+token,parent,
        supplemental_answer_identity=answer_id,opted_in=True))
    state = dict(case_id=case_id,tier=tier,owner=owner,source_id=parent,token=token,frame_target_origin=frame_origin,
        answer_text=texts[rounds-1],original=snapshot['original'],source_ref=reference,
        request=dict(source_ref=reference,requested_format=None,
            visual_selection=dict(theme_id=None,aspect_ratio=None,branding_mode=None)),
        initial_dto=initial,completed_dto=completed,snapshot_before=snapshot,
        # The retained workflow helper has historical counter names; evidence
        # below explicitly relabels these two real natural lifecycle calls.
        counts=dict(q2_start=1,q2_answer=rounds,piece_generation_entry=0,piece_review=0,
            preview_rpc=0,visual_rpc=0,save_rpc=0,external_model_provider=0))
    return state,handoff,calls


def test_answer_owned_relative_feeling_uses_only_thought_and_selected_answer(natural_refined_db, monkeypatch, consent):
    from dataclasses import replace
    from cocolon_meaning_experience_engine.piece_refined import (
        build_refined_meaning, supplemental_feeling_account)
    from cocolon_meaning_experience_engine.piece_v1c import PieceGenerationRequest
    from piece_v2_source_adapter import project_saved_refined_source

    reply = 'その時は重かった。'
    action = '会議で発表した。'
    state, handoff, calls = _prepare_natural(natural_refined_db, monkeypatch,
        tier='free', case_id='selected-relative-feeling', action_text=action, first_answer=reply)
    assert handoff.feeling_question_id == handoff.supplemental.question_id
    source = project_saved_refined_source(handoff, opted_in=True)
    def meaning(snapshot):
        return build_refined_meaning(PieceGenerationRequest('bound-feeling', snapshot, state['owner'],
            state['source_id'], source.original.source_version))
    assert supplemental_feeling_account(meaning(source).supplemental)
    with pytest.raises(PieceContractError, match='piece_refined_answer_not_self_contained'):
        meaning(replace(source, feeling_question_id=None))
    with pytest.raises(PieceContractError, match='piece_refined'):
        meaning(replace(source, feeling_question_id=str(uuid4())))
    blocks = [ONE, reply]
    seen = _provider(monkeypatch, state['case_id'], blocks)
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state, expected_blocks=blocks)
    assert len(calls) == 2 and len(seen) == 1
    assert result['quota_consumptions'] == 1 and result['source_unchanged'] and result['emlis_unchanged']


@pytest.mark.parametrize('memo,action,answer,times', [
    ('誘われたのに、悲しかった。', '', '今は少し嬉しい。', ['ANSWER_TIME']),
    ('褒められたのに、嬉しくなかった。', '靴のひもを結び直した。',
     '今は楽しい。今は少し悲しいです。', ['ANSWER_TIME', 'ANSWER_TIME']),
    ('褒められたのに、嬉しくなかった。', '雨具を干した。',
     'その時は寂しかった。今は少し嬉しい。', ['ORIGINAL_OCCASION', 'ANSWER_TIME']),
    ('誘われたのに、悲しかった。', '', '現在は少し楽しいです。当時は怖かった。',
     ['ANSWER_TIME', 'ORIGINAL_OCCASION']),
    ('誘われたのに、悲しかった。', '', '今はちょっと楽しいです。当時は怖かった。',
     ['ANSWER_TIME', 'ORIGINAL_OCCASION']),
    ('褒められたのに、嬉しくなかった。', '窓を少し開けた。',
     'その時は重かった。現在はちょっと寂しくないです。', ['ORIGINAL_OCCASION', 'ANSWER_TIME']),
])
def test_answer_feelings_keep_their_own_time_and_words_in_saved_piece(
        natural_refined_db, monkeypatch, memo, action, answer, times, consent):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    state, handoff, calls = _prepare_natural(natural_refined_db, monkeypatch,
        tier='plus', case_id='answer-feeling-times', memo_text=memo, action_text=action,
        first_answer=answer)
    snapshot = state['snapshot_before']
    checkpoint = next(event['payload'] for event in snapshot['events']
                      if event['id'] == snapshot['thread']['current_meaning_event_id'])
    assert [item['temporal_binding']['about_time'] for item in checkpoint['answer_update']['updates']] == times
    blocks = [memo, answer]
    seen = _provider(monkeypatch, state['case_id'], blocks,
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state, expected_blocks=blocks)
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert handoff.feeling_question_id == handoff.supplemental.question_id
    assert handoff.relative_feeling_anchor is None
    assert result['quota_consumptions'] == 1 and result['source_unchanged'] and result['emlis_unchanged']
    assert len(calls) == 2 and len(seen) == 1


@pytest.mark.parametrize('separator', ['\n', '\n\n', '\r\n', '\r', '\u2028', '\u2029'],
                         ids=['lf', 'blank-line', 'crlf', 'cr', 'line-separator', 'paragraph-separator'])
def test_confirmed_answer_paragraphs_and_times_reach_saved_piece(natural_refined_db, monkeypatch, separator, consent):
    from cocolon_meaning_experience_engine.piece_semantic_admission import piece_model_source_plan
    from cocolon_meaning_experience_engine.piece_v1c import (
        MODEL_MEMO_SELECTION_PROFILE, PieceGenerationRequest, realize_piece_model_artifact,
    )
    from piece_v2_source_adapter import project_saved_refined_source

    memo = '褒められたのに、悲しかった。'
    before, now = '当時は少し怖かったです。', '今は少し楽しいです。'
    written = separator.join((before, now))
    state, handoff, calls = _prepare_natural(natural_refined_db, monkeypatch,
        tier='plus', case_id='confirmed-answer-paragraphs', memo_text=memo, first_answer=written,
        paid_reply_bodies=('褒められたとき、悲しかったのですね。',
                           '当時は少し怖かったのですね。今は少し楽しいと感じているのですね。'))
    assert handoff.supplemental.answer_text_private == written
    checkpoint, = [event['payload'] for event in state['snapshot_before']['events'] if event['kind'] == 'MEANING_UPDATE']
    assert [item['temporal_binding']['about_time'] for item in checkpoint['answer_update']['updates']] == [
        'ORIGINAL_OCCASION', 'ANSWER_TIME',
    ]
    blocks = [memo, before, now]
    seen = _provider(monkeypatch, state['case_id'], blocks,
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state, expected_blocks=blocks)
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert result['quota_consumptions'] == 1 and result['source_unchanged'] and result['emlis_unchanged']
    assert len(calls) == 2 and len(seen) == 1
    prepared = seen[0]['prepared']
    answer_slots = [slot for slot in prepared['control']['block_partition'] if slot['field_path'] == 'answer_text_private']
    assert [written[slot['scalar_start']:slot['scalar_end']] for slot in answer_slots] == [before, now]
    source = project_saved_refined_source(handoff, opted_in=True)
    request = PieceGenerationRequest('answer-paragraph-order', source, state['owner'],
                                     state['source_id'], source.original.source_version, tier='plus')
    meaning, plan = piece_model_source_plan(request, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    with pytest.raises(PieceContractError):
        realize_piece_model_artifact(meaning, plan, body_blocks=(memo, now, before), tier='plus',
            requested_format=None, realization_profile=MODEL_MEMO_SELECTION_PROFILE)


@pytest.mark.parametrize('separator', ['', '\n', '\n\n', '\r\n', '\r', '\u2028', '\u2029'],
                         ids=['inline', 'lf', 'blank-line', 'crlf', 'cr', 'line-separator', 'paragraph-separator'])
@pytest.mark.parametrize(('written', 'reply'), [
    ('川沿いの歩道で工事柵を見かけました。週末に渡し船が動くのか、まだ分からないことが気がかりです。',
     '川沿いの歩道で工事柵を見かけたのですね。週末に渡し船が動くのか、まだ分からないことが気がかりなのですね。'),
    ('市役所前で案内板を見ました。明日、会館が開かないのか、まだわからないことが気掛かりです。',
     '市役所前で案内板を見たのですね。明日、会館が開かないのか、まだわからないことが気掛かりなのですね。'),
    ('掲示板で工事のお知らせを見かけました。週末に図書館が開くのか、まだ分からないことが気がかりです。',
     '掲示板で工事のお知らせを見かけたのですね。週末に図書館が開くのか、まだ分からないことが気がかりなのですね。'),
])
def test_witnessed_observation_and_current_uncertainty_reach_saved_piece(
        natural_refined_db, monkeypatch, written, reply, separator, consent):
    from cocolon_meaning_experience_engine.emlis_answer_update import prepare_emlis_meaning, build_updated_grounded_plan
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from emlis_thread_service import _request

    memo = 'この先のことがまだ少し不安です。'
    first, second = written.split('。', 1)
    answer_paragraphs = [first + '。', second] if separator else [written]
    written = separator.join(answer_paragraphs)
    state, handoff, calls = _prepare_natural(natural_refined_db, monkeypatch,
        tier='plus', case_id='witnessed-current-concern', memo_text=memo,
        first_answer=written, paid_reply_bodies=('この先のことが、まだ少し不安なのですね。', reply))
    assert state['initial_dto']['pending_question']['text'] == '「この先」について、どんなことが不安ですか？'
    checkpoint, = [row['payload'] for row in state['snapshot_before']['events'] if row['kind'] == 'MEANING_UPDATE']
    updates = checkpoint['answer_update']['updates']
    assert [item['temporal_binding']['about_time'] for item in updates] == ['BEFORE_ANSWER_TIME', 'ANSWER_TIME']
    assert all(item['temporal_binding']['anchor_source_ref'] == checkpoint['answer_update']['answer_source_ref']
               for item in updates)
    assert all(item['temporal_binding']['resolved_interval'] is None for item in updates)
    assert not updates[0]['target_meaning_refs'] and len(updates[1]['target_meaning_refs']) == 1
    prepared = prepare_emlis_meaning(_request(state['snapshot_before'], checkpoint_ref=checkpoint['checkpoint_id']))
    assert [(n.kind, n.semantic_frame.modality, n.semantic_frame.time_scope)
        for n in prepared.accepted_nuclei] == [('event', 'fact', 'past'), ('reaction', 'feeling', 'present')]
    assert build_updated_grounded_plan(prepared).relations == prepared.original_plan.relations
    assert handoff.supplemental.answer_text_private == written
    blocks = [memo, *answer_paragraphs]
    seen = _provider(monkeypatch, state['case_id'], blocks,
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state, expected_blocks=blocks)
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert result['quota_consumptions'] == 1 and result['source_unchanged'] and result['emlis_unchanged']
    assert len(calls) == 2 and len(seen) == 1
    answer_slots = [slot for slot in seen[0]['prepared']['control']['block_partition']
                    if slot['field_path'] == 'answer_text_private']
    assert [written[slot['scalar_start']:slot['scalar_end']] for slot in answer_slots] == answer_paragraphs


@pytest.mark.parametrize('action', ['この先について考えました。', '来年の先行きについて考えました。'])
def test_witnessed_concern_ignores_event_field_for_eligibility_and_text(
        natural_refined_db, monkeypatch, action, consent):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    memo = 'この先のことがまだ少し不安です。'
    written = '駅前の広場で交通規制の案内板を見かけました。来週に路線バスが走るのか、まだ分からないことが気がかりです。'
    reply = ('駅前の広場で交通規制の案内板を見かけたのですね。'
             '来週に路線バスが走るのか、まだ分からないことが気がかりなのですね。')
    state, handoff, calls = _prepare_natural(natural_refined_db, monkeypatch,
        tier='plus', case_id='witnessed-concern-two-original-fields', memo_text=memo, action_text=action,
        first_answer=written, paid_reply_bodies=('この先のことが、まだ少し不安なのですね。', reply))
    assert state['initial_dto']['pending_question']['text'] == '「この先」について、どんなことが不安ですか？'
    assert handoff.supplemental.answer_text_private == written
    blocks = [memo, written]
    seen = _provider(monkeypatch, state['case_id'], blocks,
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state,
                                      expected_blocks=blocks, visual_change=True)
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert result['quota_consumptions'] == 1 and result['source_unchanged'] and result['emlis_unchanged']
    assert len(calls) == 2 and len(seen) == 1
    assert [row['field_path'] for row in seen[0]['prepared']['control']['block_partition']] == [
        'memo', 'answer_text_private',
    ]


def test_confirmed_feeling_circumstance_reaches_model_and_same_saved_piece(natural_refined_db, monkeypatch, consent):
    from dataclasses import replace
    from cocolon_meaning_experience_engine.piece_refined import (
        build_refined_meaning, validate_feeling_circumstance_body,
    )
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_REALIZATION_PROFILE, PieceGenerationRequest
    from piece_v2_source_adapter import project_saved_refined_source

    memo, answer = 'つらかったんです', '会議がうまくできませんでした'
    state, handoff, calls = _prepare_natural(natural_refined_db, monkeypatch,
        tier='free', case_id='confirmed-feeling-circumstance', memo_text=memo, first_answer=answer)
    assert state['initial_dto']['pending_question']['text'] == 'お仕事でどんなことがつらかったですか？'
    assert handoff.feeling_circumstance.question_id == handoff.supplemental.question_id
    source = project_saved_refined_source(handoff, opted_in=True)
    request = PieceGenerationRequest('circumstance', source, state['owner'],
        state['source_id'], source.original.source_version)
    meaning = build_refined_meaning(request)
    malformed = replace(source, feeling_circumstance=replace(source.feeling_circumstance,
        circumstance_range=(1, len(answer))))
    with pytest.raises(PieceContractError, match='piece_feeling_circumstance_source_binding'):
        build_refined_meaning(replace(request, source=malformed))
    with pytest.raises(PieceContractError, match='piece_feeling_circumstance_meaning_not_preserved'):
        validate_feeling_circumstance_body(meaning, (memo + '。', 'というのも、会議がうまくできました。'))
    seen = _provider(monkeypatch, state['case_id'], [memo + '。', answer + '。'],
        realization_profile=MODEL_REALIZATION_PROFILE)
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state,
        expected_blocks=[memo + '。', 'というのも、' + answer + '。'])
    assert len(calls) == 2 and len(seen) == 1
    prepared = seen[0]['prepared']
    assert prepared['sources'][0]['original']['memo'] == memo
    assert prepared['sources'][1]['text_fields']['answer_text_private'] == answer
    assert prepared['control']['feeling_circumstance'] == {
        'feeling_source_id': state['source_id'], 'feeling_range': [0, len(memo)],
        'circumstance_source_id': handoff.supplemental.answer_id, 'circumstance_range': [0, len(answer)],
    }
    assert result['quota_consumptions'] == 1 and result['source_unchanged'] and result['emlis_unchanged']


@pytest.mark.parametrize('action', [
    '昼休みに窓を開けました。',
    '昼休みに窓を開けました。窓の横にかばんを置きませんでした。',
])
def test_selected_plus_answer_keeps_action_out_of_model_and_saved_text(
        natural_refined_db, monkeypatch, action, consent):
    from cocolon_meaning_experience_engine.piece_semantic_admission import piece_model_source_plan
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE, realize_piece_model_artifact
    from piece_v2_preview_service import _model_source_request

    state, handoff, calls = _prepare_natural(natural_refined_db, monkeypatch,
        tier='plus', case_id='selected-plus-copy-between-fields', action_text=action,
        first_answer=ANSWER)
    assert state['original']['memo_action'] == action
    assert handoff.supplemental.answer_text_private == ANSWER
    meaning, plan = piece_model_source_plan(_model_source_request(handoff, {'requested_format': None}),
                                            realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    for mixed in ((ONE + action, ANSWER), (ONE, action, ANSWER), (ONE + action, action, ANSWER)):
        with pytest.raises(PieceContractError):
            realize_piece_model_artifact(meaning, plan, body_blocks=mixed, tier='plus', requested_format=None,
                                         realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    blocks = [ONE, ANSWER]
    seen = _provider(monkeypatch, state['case_id'], blocks,
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state, expected_blocks=blocks)
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert result['quota_consumptions'] == 1 and result['source_unchanged'] and result['emlis_unchanged']
    assert len(calls) == 2 and len(seen) == 1
    assert action not in json.dumps(seen[0]['prepared'], ensure_ascii=False)
    assert action not in json.dumps(seen[0]['messages'], ensure_ascii=False)


@pytest.mark.parametrize('focus,action,answer,previous_lead_in', [
    ('手伝うのは好きだと思っていました。どんなときに手伝いたくなるのかはまだ分からない。',
     '',
     'できるところを自分で選べる頼み方なら、手伝いたいと思いました。', 'けれど、'),
    pytest.param(
        '紙を折って飾りを作るのは好きだと思っていました。 どんなときに友人へ飾り付けを頼みたくなるのかはまだ分からない。',
        '', '材料を用意できたら、友人へ飾り付けを頼みたいと思いました。', 'けれど、',
        id='space-after-stop'),
    pytest.param(
        '音を録るのは好きだと思っていました。　どんなときに友人に録音を頼みたくなるのかはまだ分からない。',
        '物置の扉を閉じた。',
        '録り終える時刻を先に決められる日ならば、友人に録音を頼みたいと思いました。', 'けれど、',
        id='ideographic-space-after-stop'),
    ('どんなときに散歩に出たくなるのかはまだ分からない。',
     '',
     '帰る時間を自分で決められる朝なら、散歩に出たいと思いました。', 'けれど、'),
    ('手伝うのは好きだと思っていました。どんなときに手伝いたくなるのかはまだ分からない。',
     '水槽のふたを閉じた。',
     'できるところを自分で選べる頼み方なら、手伝いたいと思いました。', 'けれど、'),
    ('店の手書きの案内を作るのは好きだと思っていました。どんなときに案内を書きたくなるのかはまだ分からない。',
     '玄関の窓を閉じた。',
     '書くところを先に自分で選べる日なら、案内を書きたいと思いました。', 'けれど、'),
    ('台所の片づけを人と進めるのは苦手だと思っていました。どんなときに家族へ声をかけたくなるのかはまだ分からない。',
     '物置の扉を閉じた。',
     '分け方を先に相談できる朝なら、家族へ声をかけたいと思いました。', 'けれど、'),
    pytest.param(
        '花壇の手入れは一人でする方が好きだと思っていました。どんなときに花壇の手入れに加わりたくなるのかはまだ分からない。',
        '封筒を箱に入れた。',
        '途中で役目を交代できない日なら、花壇の手入れに加わりたくないと思いました。', 'ただ、',
        id='negative-answer'),
    pytest.param(
        '手紙を書くのは好きだと思っていました。どんなときに手紙を書きたくなるのかはまだ分からない',
        '',
        '落ち着いて机に向かえる朝なら、手紙を書きたいと思いました。', 'けれど、',
        id='unpunctuated-focus'),
    pytest.param(
        '手紙を書くのは好きだと思っていました。どんなときに手紙を書きたくなるのかはまだ分からない',
        '物置の扉を閉じた。',
        '落ち着いて机に向かえる朝なら、手紙を書きたいと思いました。', 'けれど、',
        id='unpunctuated-focus-separate-action'),
    pytest.param(
        '下絵は一人で直す方が好きだと思っていました。\n\nどんなときに友人へ相談したくなるのかはまだ分からない。',
        '',
        '描き直す場所を先に決められる日なら、友人へ相談したいと思いました。', 'けれど、',
        id='focus-on-a-separate-paragraph'),
    pytest.param(
        '下絵は一人で直す方が好きだと思っていました。\n\nどんなときに友人へ相談したくなるのかはまだ分からない。',
        '棚の扉を閉じた。',
        '描き直す場所を先に決められる日なら、友人へ相談したいと思いました。', 'けれど、',
        id='grouped-thought-with-action'),
    pytest.param(
        '押し花は一人で続ける方が好きだと思っていました。\n\n台紙を選ぶ作業も好きだと思っていました。どんなときに友人へ相談したくなるのかはまだ分からない。',
        '棚の扉を閉じた。',
        '先に用途を決められる日なら、友人へ相談したいと思いました。', 'けれど、',
        id='three-thought-sentences-two-paragraphs-with-action'),
    pytest.param(
        '下絵は一人で直す方が好きだと思っていました。\n\n作業は一人で進める方が好きだと思っていました。\n\nどんなときに友人へ相談したくなるのかはまだ分からない。',
        '',
        '描き直す場所を先に決められる日なら、友人へ相談したいと思いました。', 'けれど、',
        id='three-thought-paragraphs'),
    pytest.param(
        '押し花は一人で続ける方が好きだと思っていました。\n\n台紙を選ぶ作業も好きだと思っていました。\n\nどんなときに友人へ相談したくなるのかはまだ分からない。',
        '棚の扉を閉じた。', '先に用途を決められる日なら、友人へ相談したいと思いました。', 'けれど、',
        id='three-thought-paragraphs-with-independent-action'),
    pytest.param(
        '展示台は一人で組む方が好きだと思っていました。\n\nどんなときに隣の班へ声をかけたくなるのかはまだ分からない',
        '封筒を箱に入れた。',
        '道具を途中で受け渡せない日なら、隣の班へ声をかけたくないと思いました。', 'ただ、',
        id='grouped-thought-unpunctuated-negative'),
    pytest.param(
        '木箱の塗装は一人でする方が好きだと思っていました。どんなときに兄へ声をかけたくなるのかはまだ分からない！',
        '棚の扉を閉じた。',
        '使う色を先に選べる日なら、兄へ声をかけたいと思いました。', 'たとえば、',
        id='authored-emphatic-focus'),
    pytest.param(
        '布の端を縫い直すのは好きだと思っていました。\n\nどんなときに家族へ声をかけたくなるのかはまだ分からない!',
        '封筒を箱に入れた。',
        '使う糸を先に選べる日なら、家族へ声をかけたいと思いました。', 'たとえば、',
        id='authored-emphatic-focus-grouped'),
    pytest.param(
        '音を録るのは好きだと思っていました。どんなときに友人に録音を頼みたくなるのかはまだ分からない。',
        '物置の扉を閉じた。',
        '録り終える時刻を先に決められる日ならば、友人に録音を頼みたいと思いました。', 'けれど、',
        id='conditional-naraba'),
    pytest.param(
        'ミシンで小物を作るのは好きだと思っていました。どんなときに友人へ手伝いを頼みたくなるのかはまだ分からない。',
        '物置の扉を閉じた。',
        '縫う順番を先に決められる日なら、私は、友人へ手伝いを頼みたいと思いました。', 'けれど、',
        id='self-subject-after-condition'),
    pytest.param(
        '紙を折って飾りを作るのは好きだと思っていました。どんなときに友人へ飾り付けを頼みたくなるのかはまだ分からない。',
        '物置の窓を閉じた。',
        '材料を用意できたら、友人へ飾り付けを頼みたいと思いました。', 'けれど、',
        id='conditional-tara'),
])
def test_plus_answer_to_saved_open_focus_keeps_uncertainty_and_condition_in_piece(
        natural_refined_db, monkeypatch, focus, action, answer, previous_lead_in, consent):
    from dataclasses import replace
    from cocolon_meaning_experience_engine.piece_semantic_admission import piece_model_source_plan
    from cocolon_meaning_experience_engine.piece_v1c import (
        MODEL_MEMO_SELECTION_PROFILE, PieceArtifact, realize_piece_model_artifact,
    )
    from hashlib import sha256
    from piece_v2_content_policy import validate_piece_model_preservation
    from piece_v2_preview_service import _model_source_request

    state, handoff, calls = _prepare_natural(natural_refined_db, monkeypatch, tier='plus',
        case_id='plus-self-understanding-piece', memo_text=focus, action_text=action,
        first_answer=answer, selection='自己理解',
        paid_reply_bodies=('まだ気づいていないところを伝えてくださったのですね。',
                           '条件について聞かせてくださって、Emlisは少し知れました。'))
    assert handoff.supplemental.answer_text_private == answer
    assert handoff.supplemental.question_id == state['initial_dto']['pending_question']['question_id']
    request = _model_source_request(handoff, {'requested_format': None})
    meaning, plan = piece_model_source_plan(request, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    control = handoff.answered_self_understanding
    assert control.question_id == handoff.supplemental.question_id
    memo_blocks = tuple(focus.split('\n\n'))
    before, focus_block = memo_blocks[:-1], memo_blocks[-1]
    grouped = len(memo_blocks) + 1 > 3
    writer_memo = (''.join(memo_blocks),) if grouped else memo_blocks
    assert ''.join(control.original_sentences) == ''.join(memo_blocks)
    invalid = replace(handoff, answered_self_understanding=replace(control, question_id=str(uuid4())))
    with pytest.raises(PieceContractError, match='piece_refined_question_binding'):
        piece_model_source_plan(_model_source_request(invalid, {'requested_format': None}))
    false_certainty = focus_block.replace('まだ分からない', 'もう分かった')
    false_memo = (''.join((*before, false_certainty)),) if grouped else (*before, false_certainty)
    lost_condition = answer.split('、', 1)[-1]
    for invalid_blocks in ((*false_memo, answer), (*writer_memo, lost_condition)):
        with pytest.raises(PieceContractError):
            realize_piece_model_artifact(meaning, plan, body_blocks=invalid_blocks, tier='plus',
                requested_format=None, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    if action:
        with pytest.raises(PieceContractError):
            realize_piece_model_artifact(meaning, plan, body_blocks=(*writer_memo, action, f'そのおかげで、{answer}'), tier='plus',
                requested_format=None, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    if 'ならば、' in answer:
        changed = answer.replace('ならば、', 'なら、', 1)
        with pytest.raises(PieceContractError):
            realize_piece_model_artifact(meaning, plan, body_blocks=(*writer_memo, changed), tier='plus',
                requested_format=None, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    if 'たら、' in answer:
        changed = answer.replace('たら、', 'たので、', 1)
        with pytest.raises(PieceContractError):
            realize_piece_model_artifact(meaning, plan, body_blocks=(*writer_memo, changed), tier='plus',
                requested_format=None, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    if 'なら、私は、' in answer:
        changed = answer.replace('なら、私は、', 'なら、友人は、', 1)
        with pytest.raises(PieceContractError):
            realize_piece_model_artifact(meaning, plan, body_blocks=(*writer_memo, changed), tier='plus',
                requested_format=None, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    if focus_block.endswith(('！', '!')):
        softened = focus_block[:-1] + '。'
        changed = (''.join((*before, softened)),) if grouped else (*before, softened)
        with pytest.raises(PieceContractError):
            realize_piece_model_artifact(meaning, plan, body_blocks=(*changed, answer), tier='plus',
                requested_format=None, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    blocks = [*writer_memo, answer]
    essay_focus = focus_block if focus_block.endswith(('。', '！', '!')) else focus_block + '。'
    composed = [*before, essay_focus + answer]
    if not grouped and essay_focus != focus_block:
        punctuated = realize_piece_model_artifact(meaning, plan, body_blocks=(*before, essay_focus, answer),
            tier='plus', requested_format=None, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
        assert punctuated.body_blocks == tuple(composed)
    literal_memo = len(memo_blocks) == 3
    wire_case = 'three-thought-literal-response' if literal_memo else state['case_id']
    wire_blocks = {'answer_text_private_1': answer, 'memo_0': focus} if literal_memo else blocks
    seen = _provider(monkeypatch, wire_case, wire_blocks,
        realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    for candidate, allowed in ((tuple(composed), False),
                               ((*before, essay_focus + lost_condition), True),
                               ((*before, f'{essay_focus}そのおかげで、{answer}'), True)):
        text = '\n\n'.join(candidate)
        altered = PieceArtifact(candidate, text, sha256(text.encode()).hexdigest(),
                                'short_essay', ('short_essay',))
        with pytest.raises(PieceContractError):
            validate_piece_model_preservation(meaning, plan, altered, allow_bound_editorial=allowed)
    previous_focus = focus_block.removesuffix('。') if previous_lead_in == 'けれど、' else essay_focus
    previous_versions = [(*before, previous_focus + previous_lead_in + answer)]
    if previous_lead_in == 'けれど、' or (previous_lead_in == 'ただ、' and not before and focus.endswith('。')):
        previous_versions.append((*before, f'{essay_focus}たとえば、{answer}'))
    for previous in previous_versions:
        text = '\n\n'.join(previous)
        stored = PieceArtifact(previous, text, sha256(text.encode()).hexdigest(),
                               'short_essay', ('short_essay',))
        validate_piece_model_preservation(meaning, plan, stored, allow_bound_editorial=True)
        with pytest.raises(PieceContractError):
            validate_piece_model_preservation(meaning, plan, stored)
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state,
                                     expected_blocks=composed, visual_change=True)
    assert result['detail']['piece_text'] == '\n\n'.join(composed)
    assert result['source_unchanged'] and result['emlis_unchanged']
    assert len(calls) == 2 and len(seen) == 1
    if literal_memo:
        from cocolon_meaning_experience_engine.piece_semantic_admission import (
            PIECE_FIELD_SLOTS_FORMAT, prepare_piece_model_request, receive_piece_model_candidate,
        )
        model_request = prepare_piece_model_request(request, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
        options = dict(finish_reason='stop', candidate_format=PIECE_FIELD_SLOTS_FORMAT,
                       realization_profile=MODEL_MEMO_SELECTION_PROFILE)
        raw = seen[0]['response']['choices'][0]['message']['content']
        receipt = receive_piece_model_candidate(model_request, raw_output=raw, **options)
        assert receipt.status == 'CANDIDATE_UNREVIEWED' and receipt.raw_output == raw
        assert json.loads(receipt.candidate_json) == {'body_blocks': blocks}
        for fields in ({**wire_blocks, 'memo_0': focus.replace('\n\n', '\n', 1)},
                       {**wire_blocks, 'memo_0': focus.replace('一人', '二人', 1)},
                       {**wire_blocks, 'answer_text_private_1': '\n' + answer}):
            changed = json.dumps({'field_blocks': fields}, ensure_ascii=False)
            rejected = receive_piece_model_candidate(model_request, raw_output=changed, **options)
            assert rejected.status == 'INVALID_FORMAT' and rejected.raw_output == changed

    if grouped or '。 ' in focus or '。\u3000' in focus:
        import api_piece_v2
        import piece_v2_owner_service
        from piece_v2_runtime_control import create_piece_preview_application
        from test_cmee_piece_request_saved_pipeline import load_legacy_piece_detail

        owner, piece_id = state['owner'], result['persisted_row']['id']

        async def verify(authorization):
            assert authorization == 'Bearer ' + state['token']
            return owner

        async def load(params):
            return load_legacy_piece_detail(natural_refined_db, owner, piece_id, params)

        monkeypatch.setattr(api_piece_v2, '_verify_bearer', verify)
        monkeypatch.setattr(piece_v2_owner_service, 'load_saved_records', load)
        app = create_piece_preview_application(owner_read_requested=True, owner_read_ready=True,
                                                export_requested=True, export_ready=True)

        async def read_artifacts():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test.invalid') as client:
                path = '/emotion/piece/' + piece_id
                headers = {'Authorization': 'Bearer ' + state['token'], 'X-Piece-Palette': '7',
                           'X-Piece-Decoration-Palette': '8', 'X-Piece-Image-Policy': '2'}
                return await client.get(path, headers=headers), await client.get(path + '/export', headers=headers)

        detail, export = run(read_artifacts())
        assert detail.status_code == export.status_code == 200
        assert detail.json() == export.json() == result['detail']

    if grouped:
        from ai.tools.serve_emlis_natural_reply import piece_output_schema

        writer = seen[0]['prepared']['control']
        assert writer['grouped_answered_thought'] is True
        fields = {'memo_0': focus, 'answer_text_private_1': answer}
        assert {key: slot['literal'] for key, slot in writer['field_slots'].items()} == fields
        schema = piece_output_schema(seen[0]['messages'])['properties']['field_blocks']
        assert schema['required'] == sorted(fields)
        changed_blocks = [(before[0] + ' ' + ''.join((*before[1:], focus_block)), answer),
                          (focus_block + ''.join(before), answer),
                          (focus_block, answer)]
        if action:
            changed_blocks.append((writer_memo[0], '玄関を掃除した。', answer))
        for changed in changed_blocks:
            with pytest.raises(PieceContractError):
                realize_piece_model_artifact(meaning, plan, body_blocks=changed, tier='plus',
                    requested_format=None, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
        artifact_text = '\n\n'.join(blocks)
        packed_artifact = PieceArtifact(tuple(blocks), artifact_text, sha256(artifact_text.encode()).hexdigest(),
                                        'short_essay', ('short_essay',))
        with pytest.raises(PieceContractError):
            validate_piece_model_preservation(meaning, plan, packed_artifact, allow_bound_editorial=True)


@pytest.mark.parametrize('tier', ['plus', 'premium'])
def test_recorded_self_understanding_piece_keeps_the_open_condition_and_saved_body(
        natural_refined_db, monkeypatch, tmp_path, tier, consent):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from piece_model_source import NINE_B_MODEL

    # Replay a synthetic two-slot response. Keep the event in the real saved record.
    memo = '庭の花を描くのは好きだと思っていました。どんなときに友人へ絵の下書きを頼みたくなるのかはまだ分からない。'
    action = '書斎の窓を閉じた。'
    answer = '描く花を先に決められたら、友人へ絵の下書きを頼みたいと思いました。'
    fields = {'answer_text_private_1': answer, 'memo_0': memo}
    raw = json.dumps({'field_blocks': fields}, ensure_ascii=False, separators=(',', ':'))
    case_id = f'{tier}-self-understanding-home-answer-piece'
    (tmp_path / (case_id + '.private.json')).write_text(json.dumps({'response': {
        'model': NINE_B_MODEL, 'candidate_format': 'piece.field_slots.v1', 'choices': [
            {'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': raw}}],
    }}, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setenv('PIECE_MODEL_RECORDED_DIR', str(tmp_path))
    # The earlier 9B reply inferred that a circumstance caused the wish.
    received = ('庭の花を描くことへの愛着と、友人に下書きを頼みたいという願望について、Emlis はこう受け取りました。\n\n'
                '最初は「どんなときに頼みたくなるのか」がまだ見えない状態だった記録でしたが、'
                '描く花を先に決めることがそのきっかけになると気づかれたことで、その想いがより具体的な形を帯びてきたように感じます。\n\n'
                '「庭の花を描くのが好き」という気持ちと、「誰かに頼みたい」という新しい発見が、'
                'あなたの創作のきっかけとしてどう結びついているのか、Emlis もとても興味深く感じています。')
    state, handoff, _ = _prepare_natural(natural_refined_db, monkeypatch, tier=tier, case_id=case_id,
        memo_text=memo, action_text=action, first_answer=answer, selection='自己理解',
        paid_reply_bodies=('まだ気づいていないところを伝えてくださったのですね。', received))
    completed = state['completed_dto']
    assert completed['issued_count'] == 1 and completed['pending_question'] is None
    assert completed['current_observation']['text'] == ('庭の花を描くのは好きだと思っていたんですね。'
        '描く花を先に決められたら、友人へ絵の下書きを頼みたいと思ったと聞けて、Emlisはうれしいです。')
    assert handoff.supplemental.answer_text_private == answer
    assert handoff.answered_self_understanding is not None
    assert handoff.answered_self_understanding.question_id == state['initial_dto']['pending_question']['question_id']
    seen = _provider(monkeypatch, case_id, fields, realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    blocks = [memo + answer]
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state, expected_blocks=blocks, visual_change=True)
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert len(seen) == 1
    assert seen[0]['response']['choices'][0]['message']['content'] == raw


@pytest.mark.parametrize('focus_stop', ['。', ''], ids=['punctuated', 'unpunctuated'])
def test_grouped_answered_piece_rejects_independent_action(
        natural_refined_db, monkeypatch, focus_stop, consent):
    from cocolon_meaning_experience_engine.piece_semantic_admission import piece_model_source_plan
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE, realize_piece_model_artifact
    from piece_v2_preview_service import _model_source_request

    earlier = '紙の飾りは一人で仕上げるのが好きだと思っていました。'
    focus = 'どんなときに友人へ仕上げを頼みたくなるのかはまだ分からない' + focus_stop
    action = '鉛筆を箱に戻した。'
    answer = '仕上げる順を自分で決められたら、友人へ仕上げを頼みたいと思いました。'
    state, handoff, calls = _prepare_natural(natural_refined_db, monkeypatch, tier='plus',
        case_id='grouped-answered-piece-action-copy', memo_text=f'{earlier}\n\n{focus}', action_text=action,
        first_answer=answer, selection='自己理解',
        paid_reply_bodies=('まだ分からないところも残っているんですね。',
                           '仕上げを頼みたいと思う条件を伝えてくださったんですね。'))
    assert handoff.supplemental.question_id == state['initial_dto']['pending_question']['question_id']
    assert handoff.answered_self_understanding is not None
    meaning, plan = piece_model_source_plan(_model_source_request(handoff, {'requested_format': None}),
                                            realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    for alternative in ((earlier, focus + action, answer),
                        (earlier + focus + '鉛筆を机に戻した。', action, answer),
                        (earlier + focus + action, '鉛筆を机に戻した。', answer),
                        (earlier + focus + action, action, '友人へ仕上げを頼みたいと思いました。'),
                        (earlier + focus + action + action, action, answer)):
        with pytest.raises(PieceContractError):
            realize_piece_model_artifact(meaning, plan, body_blocks=alternative, tier='plus',
                requested_format=None, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    writer = [earlier, focus, answer]
    seen = _provider(monkeypatch, state['case_id'], writer, realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    blocks = [earlier, focus.removesuffix('。') + '。' + answer]
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state, expected_blocks=blocks, visual_change=True)
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert result['source_unchanged'] and result['emlis_unchanged'] and len(calls) == 2 and len(seen) == 1


@pytest.mark.parametrize('memo,action,answer', [
    pytest.param('どんなときに散歩に出たくなるのかはまだ分からない。', '',
                 '余裕のある朝なら、手紙を書きたいと思いました。', id='different-activity'),
    pytest.param(
        '下絵は一人で直す方が好きだと思っていました。\n\nどんなときに友人へ相談したくなるのかはまだ分からない。',
        '棚の扉を閉じた。', '余裕のある朝ならば、手紙を書きたいと思いました。',
        id='different-activity-with-two-thought-paragraphs'),
    pytest.param(
        'どんなときに友人へ飾り付けを頼みたくなるのかはまだ分からない。',
        '物置の窓を閉じた。', '材料を用意できたら、手紙を書きたいと思いました。',
        id='conditional-tara-different-activity'),
])
def test_plus_open_focus_does_not_extend_answer_admission(natural_refined_db, monkeypatch, memo, action, answer):
    from cocolon_meaning_experience_engine.piece_semantic_admission import piece_model_source_plan
    from piece_v2_preview_service import _model_source_request

    _, handoff, _ = _prepare_natural(natural_refined_db, monkeypatch, tier='plus',
        case_id='plus-self-understanding-other-activity',
        memo_text=memo, action_text=action, first_answer=answer, selection='自己理解',
        paid_reply_bodies=('まだ気づいていないところを伝えてくださったのですね。',
                           '朝のことを聞かせてくださって、Emlisは少し知れました。'))
    assert handoff.answered_self_understanding is None
    with pytest.raises(PieceContractError, match='piece_refined_answer_not_self_contained'):
        piece_model_source_plan(_model_source_request(handoff, {'requested_format': None}))


def test_cross_frame_target_refined_reaches_piece_save_and_same_saved_artifact(natural_refined_db, monkeypatch, consent):
    state, handoff, calls = _prepare_natural(natural_refined_db,monkeypatch,
        case_id='cross-frame-refined-piece',with_frame_target=True)
    assert state['snapshot_before']['thread']['data']['frame_target_dependencies']
    assert state['frame_target_origin'] not in [g[0] for g in state['snapshot_before']['thread']['data']['context_guards']]
    blocks=[state['original']['memo'],ANSWER]
    seen=_provider(monkeypatch,'cross-frame-refined-piece',blocks)
    consent(state['owner'])
    result=_finish_refined_pipeline(natural_refined_db,monkeypatch,state,
        visual_change=True,expected_blocks=blocks)
    assert len(calls)==2 and len(seen)==1
    assert result['quota_consumptions']==1 and result['source_unchanged'] and result['emlis_unchanged']


@pytest.mark.parametrize('rounds,stopped', [(2, False), (2, True), (3, False)])
@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_later_last_add_answer_is_the_only_selected_piece_source(natural_refined_db,monkeypatch,rounds,stopped,tier, consent):
    state,handoff,calls=_prepare_natural(natural_refined_db,monkeypatch,tier=tier,
        stopped=stopped,rounds=rounds,case_id=f'later-{rounds}-{stopped}-{tier}')
    assert handoff.supplemental.round_index==rounds
    assert handoff.supplemental.answer_text_private==state['answer_text']
    from piece_v2_source_adapter import project_saved_refined_source
    from cocolon_meaning_experience_engine.piece_refined import build_refined_meaning
    from cocolon_meaning_experience_engine.piece_v1c import PieceGenerationRequest
    source=project_saved_refined_source(handoff,opted_in=True)
    meaning=build_refined_meaning(PieceGenerationRequest('later-add',source,state['owner'],
        state['source_id'],source.original.source_version))
    assert meaning.supplemental.frozen_answer.source.answer_id==state['source_ref']['supplemental_answer_identity']
    assert len(calls)==rounds+1
    blocks=[state['original']['memo'],state['answer_text']]
    seen=_provider(monkeypatch,state['case_id'],blocks)
    consent(state['owner'])
    result=_finish_refined_pipeline(natural_refined_db,monkeypatch,state,
        visual_change=tier!='free',expected_blocks=blocks)
    assert len(seen)==1 and result['quota_consumptions']==1
    assert result['source_unchanged'] and result['emlis_unchanged']


@pytest.mark.parametrize('operation',['issue','visual','save'])
@pytest.mark.parametrize('change',['edited','deleted'])
def test_cross_frame_target_piece_sql_rejects_changed_origin(natural_refined_db,monkeypatch,operation,change):
    db=natural_refined_db
    state,handoff,_=_prepare_natural(db,monkeypatch,with_frame_target=True)
    record=_RECORD();record['source_lineage']=_canonical_lineage(handoff)
    case=dict(owner=state['owner'],parent=state['source_id'],snapshot=state['snapshot_before'],
        token=state['token'],handoff=handoff,record=record,
        expected=dict(original=state['original'],thread_id=state['snapshot_before']['thread']['id'],
            thread_revision=state['snapshot_before']['thread']['revision'],lineage=record['source_lineage']))
    args=_issue_args(case)
    if operation!='issue':
        preview=rpc(db,'piece_issue_preview_v2',args); assert 'code' not in preview,preview
        args=_mutation_args(db,case,preview) if operation=='visual' else _saved_args(case,preview)
    if change=='edited':
        _update(db,'update public.emotions set memo=$2 where id=$1',[state['frame_target_origin'],'書き直した記録。'])
    else:
        _update(db,'delete from public.emotions where id=$1',[state['frame_target_origin']])
    before=_piece_state(db)
    result=rpc(db,{'issue':'piece_issue_preview_v2','visual':'piece_mutate_preview_visual_v2','save':'piece_save_v2'}[operation],args)
    assert 'code' in result and result['message']=='PIECE_CONTEXT_CHANGED',result
    assert _piece_state(db)==before


@pytest.mark.parametrize('tier',['free','plus','premium'])
@pytest.mark.parametrize('stopped',[False,True],ids=['direct','stop'])
def test_current_natural_one_answer_reaches_model_preview_visual_save_reread(
        natural_refined_db,monkeypatch,tier,stopped, consent):
    identity='natural-refined-'+tier+('-stop' if stopped else '-direct')
    state,handoff,calls = _prepare_natural(natural_refined_db,monkeypatch,
        tier=tier,stopped=stopped,case_id=identity,with_history=tier!='free')
    blocks = [state['original']['memo'],ANSWER]
    seen = _provider(monkeypatch,identity,blocks)
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db,monkeypatch,state,
        visual_change=tier!='free',expected_blocks=blocks)
    assert len(calls)==2 and len(seen)==1
    material=seen[0]['prepared']
    assert [x['role'] for x in material['sources']]==['ORIGINAL_INPUT','SUPPLEMENTAL_ANSWER']
    assert '記録を受け取る合成の返事' not in json.dumps(material,ensure_ascii=False)
    assert result['quota_consumptions']==1 and result['source_unchanged'] and result['emlis_unchanged']
    result['counts']['natural_start']=result['counts'].pop('q2_start')
    result['counts']['natural_answer']=result['counts'].pop('q2_answer')
    result['counts']['external_model_provider']=len(seen)
    result['emlis_profile']='natural_reply.v1'
    result['stopped_after_one_answer']=stopped
    result['model_material_and_raw']=seen
    result['limits']=['synthetic Auth/provider HTTP','isolated SQL','no GPU/live DB/native bitmap']
    import os
    destination=os.environ.get('NATURAL_REFINED_EVIDENCE_DIR')
    if destination:
        folder=Path(destination);folder.mkdir(parents=True,exist_ok=True)
        (folder/(identity+'.private.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')


@pytest.fixture(scope='module')
def natural_sql_case(natural_refined_db):
    with pytest.MonkeyPatch.context() as setup:
        state,handoff,_=_prepare_natural(natural_refined_db,setup,case_id='natural-fence')
    line=_canonical_lineage(handoff)
    record=_RECORD();record['source_lineage']=line
    return dict(owner=state['owner'],parent=state['source_id'],snapshot=state['snapshot_before'],
        token=state['token'],handoff=handoff,record=record,
        expected=dict(original=state['original'],thread_id=state['snapshot_before']['thread']['id'],
            thread_revision=state['snapshot_before']['thread']['revision'],lineage=line))


CHANGES=('refined_received_text','refined_received_model','refined_started_context',
    'initial_received_prefix','initial_context_chain','checkpoint_answer','checkpoint_replace',
    'unknown_profile','wrong_policy','finish_failure','duplicate_receipt','second_question','edited_original')


@pytest.fixture(scope='module',params=[2,3])
def later_sql_case(natural_refined_db,request):
    with pytest.MonkeyPatch.context() as setup:
        state,handoff,_=_prepare_natural(natural_refined_db,setup,rounds=request.param,
            case_id='later-fence-'+str(request.param))
    line=_canonical_lineage(handoff); record=_RECORD();record['source_lineage']=line
    return dict(owner=state['owner'],parent=state['source_id'],snapshot=state['snapshot_before'],
        token=state['token'],handoff=handoff,record=record,expected=dict(original=state['original'],
        thread_id=state['snapshot_before']['thread']['id'],thread_revision=state['snapshot_before']['thread']['revision'],lineage=line))


LATER_CHANGES=('prior_revise','prior_answer_text','prior_prefix','prior_reply','missing_continue','answer_before_continue')


def _change_prior_round(db,case,change):
    events=case['snapshot']['events']
    cp=next(e for e in events if e['kind']=='MEANING_UPDATE' and e['round_index']==1)
    answer=next(e for e in events if e['kind']=='ANSWER' and e['round_index']==1)
    event=cp; value=deepcopy(cp['payload'])
    if change=='prior_revise':value['answer_update']['updates'][0]['operation']='REVISE'
    elif change=='prior_prefix':value['source_prefix_ref']='foreign-prefix'
    elif change=='prior_answer_text':
        event=answer;value=deepcopy(answer['payload']);value['source']['answer_text_private']+='変更'
    elif change=='prior_reply':
        event=next(e for e in events if e['payload'].get('stage')=='NATURAL_REPLY_RECEIVED' and e['round_index']==1)
        value=deepcopy(event['payload']);value['reply']['text']='別の本文'
    elif change in {'missing_continue','answer_before_continue'}:
        event=next(e for e in events if e['payload'].get('status')=='CONTINUED' and e['round_index']==2)
        if change=='missing_continue':_update(db,'delete from public.emlis_thread_events where id=$1',[event['id']])
        else:
            answer=next(e for e in events if e['kind']=='ANSWER' and e['round_index']==2)
            _update(db,"update public.emlis_thread_events set recorded_at=$2::timestamptz+interval '1 microsecond' where id=$1",
                [event['id'],answer['payload']['source']['recorded_at']])
        return
    else:raise AssertionError(change)
    _update(db,'update public.emlis_thread_events set payload=$2::jsonb where id=$1',[event['id'],json.dumps(value)])


@pytest.mark.parametrize('change',LATER_CHANGES)
def test_later_answer_adapter_rejects_invalid_prior_round(natural_refined_db,later_sql_case,monkeypatch,change):
    db=natural_refined_db;case=later_sql_case;_bind(db,monkeypatch,case['owner'],case['token'])
    assert 'code' not in db.query('BEGIN')
    try:
        _change_prior_round(db,case,change)
        with pytest.raises(PieceContractError):
            run(PieceSavedSourceAdapter().resolve_refined_handoff('Bearer '+case['token'],case['parent'],
                supplemental_answer_identity=case['snapshot']['thread']['latest_answer_event_id'],opted_in=True))
    finally:db.query('ROLLBACK')


@pytest.mark.parametrize('operation',['issue','visual','save'])
@pytest.mark.parametrize('change',LATER_CHANGES)
def test_later_answer_sql_rejects_invalid_prior_round_without_side_effects(natural_refined_db,later_sql_case,operation,change):
    db=natural_refined_db;case=later_sql_case
    assert 'code' not in db.query('BEGIN')
    try:
        args=_issue_args(case)
        if operation!='issue':
            preview=rpc(db,'piece_issue_preview_v2',args);assert 'code' not in preview,preview
            args=_mutation_args(db,case,preview) if operation=='visual' else _saved_args(case,preview)
        _change_prior_round(db,case,change);before=_piece_state(db)
        outcome=rpc(db,{'issue':'piece_issue_preview_v2','visual':'piece_mutate_preview_visual_v2','save':'piece_save_v2'}[operation],args)
        assert 'code' in outcome and outcome['message']=='PIECE_CONFLICT',outcome
        assert _piece_state(db)==before
    finally:db.query('ROLLBACK')

def _change(db,case,change):
    snap=case['snapshot'];thread=snap['thread'];events=snap['events']
    observation=next(e for e in events if e['id']==thread['last_observation_event_id'])
    checkpoint=next(e for e in events if e['id']==thread['current_meaning_event_id'])
    def receipt(stage,round_index):
        return next(e for e in events if e['kind']=='OPERATION' and e['payload'].get('stage')==stage and e['round_index']==round_index)
    def payload(event,value):
        _update(db,'update public.emlis_thread_events set payload=$2::jsonb where id=$1',[event['id'],json.dumps(value,ensure_ascii=False)])
    if change in {'refined_received_text','refined_received_model'}:
        event=receipt('NATURAL_REPLY_RECEIVED',1);value=deepcopy(event['payload'])
        value['reply']['text' if change.endswith('text') else 'model']='altered'
        payload(event,value)
    elif change in {'refined_started_context','initial_received_prefix'}:
        event=receipt('NATURAL_REPLY_CALL_STARTED',1) if change.startswith('refined') else receipt('NATURAL_REPLY_RECEIVED',0)
        value=deepcopy(event['payload']);value['context_ref' if change.startswith('refined') else 'source_prefix_ref']='foreign'
        payload(event,value)
    elif change=='initial_context_chain':
        for event in events:
            if event['round_index']==0 and (event['kind']=='OBSERVATION' or event['payload'].get('stage') in {'NATURAL_REPLY_CALL_STARTED','NATURAL_REPLY_RECEIVED'}):
                value=deepcopy(event['payload']);value['context_ref']='foreign-consistent-initial-chain';payload(event,value)
    elif change in {'checkpoint_answer','checkpoint_replace'}:
        value=deepcopy(checkpoint['payload'])
        if change.endswith('answer'):value['answer_update']['answer_source_ref']='foreign'
        else:value['answer_update']['updates'][0]['operation']='REVISE'
        payload(checkpoint,value)
    elif change in {'unknown_profile','wrong_policy'}:
        value=deepcopy(thread['data']);value['response_profile' if change=='unknown_profile' else 'natural_question_policy']='unsupported'
        _update(db,'update public.emlis_input_threads set data=$2::jsonb where id=$1',[thread['id'],json.dumps(value)])
    elif change=='finish_failure':
        event=next(e for e in events if e['kind']=='OPERATION' and e['seq']>observation['seq'])
        value=deepcopy(event['payload']);value['failure_code']='failed';payload(event,value)
    elif change in {'duplicate_receipt','second_question'}:
        event=receipt('NATURAL_REPLY_RECEIVED',1) if change=='duplicate_receipt' else next(e for e in events if e['kind']=='QUESTION')
        _update(db,'insert into public.emlis_thread_events(id,thread_id,seq,kind,round_index,question_id,operation_id,attempt_id,payload) values ($1,$2,$3,$4,$5,$6,$7,$8,$9::jsonb)',
            [str(uuid4()),thread['id'],max(e['seq'] for e in events)+1,event['kind'],event['round_index'] if change=='duplicate_receipt' else 2,
             event['question_id'] if change=='duplicate_receipt' else 'additional-question',event['operation_id'],event['attempt_id'],json.dumps(event['payload'])])
    elif change=='edited_original':
        _update(db,"update public.emotions set memo=memo||'変更' where id=$1",[case['parent']])
    else:raise AssertionError(change)


@pytest.mark.parametrize('operation',['issue','visual','save'])
@pytest.mark.parametrize('change',CHANGES)
def test_natural_current_source_fence_rejects_modified_success_atomically(
        natural_refined_db,natural_sql_case,operation,change):
    db=natural_refined_db;case=deepcopy(natural_sql_case)
    assert 'code' not in db.query('BEGIN')
    try:
        args=_issue_args(case)
        if operation!='issue':
            preview=rpc(db,'piece_issue_preview_v2',args);assert 'code' not in preview,preview
            args=_mutation_args(db,case,preview) if operation=='visual' else _saved_args(case,preview)
        _change(db,case,change)
        before=_piece_state(db)
        outcome=rpc(db,{'issue':'piece_issue_preview_v2','visual':'piece_mutate_preview_visual_v2','save':'piece_save_v2'}[operation],args)
        assert 'code' in outcome and outcome['message'] in {'PIECE_CONFLICT','PIECE_REQUEST_INVALID'},outcome
        assert _piece_state(db)==before
    finally:db.query('ROLLBACK')


@pytest.mark.parametrize('change',CHANGES)
def test_natural_adapter_rejects_modified_source_before_piece_generation(
        natural_refined_db,natural_sql_case,monkeypatch,change):
    db=natural_refined_db;case=natural_sql_case
    _bind(db,monkeypatch,case['owner'],case['token'])
    assert 'code' not in db.query('BEGIN')
    try:
        _change(db,case,change)
        with pytest.raises(PieceContractError):
            run(PieceSavedSourceAdapter().resolve_refined_handoff('Bearer '+case['token'],case['parent'],
                supplemental_answer_identity=case['snapshot']['thread']['latest_answer_event_id'],opted_in=True))
    finally:db.query('ROLLBACK')


def test_natural_refined_migration_preserves_existing_acl_tables_and_primitive(natural_refined_db):
    assert natural_refined_db.natural_refined_catalog[0]==natural_refined_db.natural_refined_catalog[1]


@pytest.mark.parametrize('answer',['私は寂しかった。','今は、私は嬉しい。'])
def test_legacy_refined_control_keeps_visual_save_reread_after_new_migration(
        natural_refined_db,monkeypatch,answer, consent):
    seen=_provider(monkeypatch,'legacy-control',[ONE,answer])
    state = _prepare_refined_pipeline(natural_refined_db, monkeypatch, answer, 'legacy-control', tier='premium')
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state, visual_change=True)
    assert len(seen)==1 and result['quota_consumptions']==1
    assert result['source_unchanged'] and result['emlis_unchanged']


def test_zero_answer_natural_control_still_reaches_same_saved_piece(
        natural_refined_db,monkeypatch, consent):
    from test_cmee_piece_request_saved_pipeline import _prepare_saved_request, _finish_saved_request
    memo='私は同僚に資料の確認を頼みました。'
    seen=_provider(monkeypatch,'original-control',[memo])
    # Disable questions explicitly: this is the original-only control.
    state = _prepare_saved_request(natural_refined_db,monkeypatch,dict(id='original-control',
        created_at=natural_refined_db.query("select (now()-interval '5 seconds')::text as stamp")['rows'][0]['stamp'],
        memo=memo,memo_action='',category=['仕事'],emotions=['自己理解'],
        emotion_details=[dict(type='自己理解',strength='medium')]),tier='premium',receive_questions=False)
    assert state['initial_dto']['issued_count'] == 0
    assert not state['initial_dto']['answer_saved']
    consent(state['owner'])
    result = _finish_saved_request(natural_refined_db, monkeypatch, state)
    assert len(seen)==1 and result['quota_consumptions']==1
    assert [x['role'] for x in seen[0]['prepared']['sources']]==['ORIGINAL_INPUT']


@pytest.mark.parametrize('operation',['issue','visual','save'])
def test_stop_reuse_requires_the_actual_stop_terminal(
        natural_refined_db,monkeypatch,operation):
    db=natural_refined_db
    state,handoff,_=_prepare_natural(db,monkeypatch,stopped=True,case_id='stop-fence')
    line=_canonical_lineage(handoff);record=_RECORD();record['source_lineage']=line
    snapshot=state['snapshot_before'];thread=snapshot['thread']
    case=dict(owner=state['owner'],parent=state['source_id'],snapshot=snapshot,
        record=record,expected=dict(original=state['original'],thread_id=thread['id'],
        thread_revision=thread['revision'],lineage=line))
    terminal=next(e for e in snapshot['events'] if e['kind']=='TERMINAL')
    assert 'code' not in db.query('BEGIN')
    try:
        args=_issue_args(case)
        if operation!='issue':
            preview=rpc(db,'piece_issue_preview_v2',args);assert 'code' not in preview,preview
            args=_mutation_args(db,case,preview) if operation=='visual' else _saved_args(case,preview)
        payload=deepcopy(terminal['payload']);payload['reason']='skip'
        _update(db,'update public.emlis_thread_events set payload=$2::jsonb where id=$1',
            [terminal['id'],json.dumps(payload)])
        with pytest.raises(PieceContractError):
            run(PieceSavedSourceAdapter().resolve_refined_handoff('Bearer '+state['token'],state['source_id'],
                supplemental_answer_identity=thread['latest_answer_event_id'],opted_in=True))
        before=_piece_state(db)
        result=rpc(db,{'issue':'piece_issue_preview_v2','visual':'piece_mutate_preview_visual_v2','save':'piece_save_v2'}[operation],args)
        assert result.get('message')=='PIECE_CONFLICT',result
        assert _piece_state(db)==before
    finally:db.query('ROLLBACK')


@pytest.mark.parametrize('operation',['issue','visual','save'])
@pytest.mark.parametrize('change',['edit','delete'])
def test_natural_refined_invalidated_consumed_history_is_rejected(
        natural_refined_db,monkeypatch,operation,change):
    db=natural_refined_db
    state,handoff,_=_prepare_natural(db,monkeypatch,with_history=True,case_id='history-fence')
    snapshot=state['snapshot_before'];thread=snapshot['thread']
    past,=thread['data']['context_guards']
    line=_canonical_lineage(handoff);record=_RECORD();record['source_lineage']=line
    case=dict(owner=state['owner'],parent=state['source_id'],snapshot=snapshot,
        record=record,expected=dict(original=state['original'],thread_id=thread['id'],
        thread_revision=thread['revision'],lineage=line))
    assert 'code' not in db.query('BEGIN')
    try:
        args=_issue_args(case)
        if operation!='issue':
            preview=rpc(db,'piece_issue_preview_v2',args);assert 'code' not in preview,preview
            args=_mutation_args(db,case,preview) if operation=='visual' else _saved_args(case,preview)
        if change=='edit':
            _update(db,"update public.emotions set memo=memo||'変更' where id=$1",[past[0]])
        else:_update(db,'delete from public.emotions where id=$1',[past[0]])
        with pytest.raises(PieceContractError):
            run(PieceSavedSourceAdapter().resolve_refined_handoff('Bearer '+state['token'],state['source_id'],
                supplemental_answer_identity=thread['latest_answer_event_id'],opted_in=True))
        before=_piece_state(db)
        result=rpc(db,{'issue':'piece_issue_preview_v2','visual':'piece_mutate_preview_visual_v2','save':'piece_save_v2'}[operation],args)
        assert result.get('message')=='PIECE_CONFLICT',result
        assert _piece_state(db)==before
    finally:db.query('ROLLBACK')


def test_selected_wish_and_scoped_denial(natural_refined_db, monkeypatch, consent):
    from cocolon_meaning_experience_engine.piece_semantic_admission import piece_model_source_plan
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE, realize_piece_model_artifact
    from piece_v2_preview_service import _model_source_request

    memo = ('手話サークルで、発表の順番を先に選べるなら自分のペースで参加したいと気づきました。'
            'どんな場面なら進行役を引き受けたくなるのかはまだ分からない。')
    action = '次に集まるとき、自分が参加する順番だけは相談したいです。'
    wish = '参加する順番を自分で選べる日なら、進行役を引き受けたいです。'
    denial = 'みんなの役の決め方を変えたいわけではありません。'
    answer = wish + denial
    received = '手話サークルで、参加する順番を自分で選びたいと感じているんですね。'
    state, handoff, calls = _prepare_natural(natural_refined_db, monkeypatch, tier='premium',
        case_id='scoped-role-wish', memo_text=memo, action_text=action, first_answer=answer,
        selection='自己理解', paid_reply_bodies=(received, received))
    assert handoff.supplemental.answer_text_private == answer
    assert state['completed_dto']['meaning_updated']
    meaning, plan = piece_model_source_plan(_model_source_request(handoff, {'requested_format': None}),
                                            realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    assert handoff.answered_self_understanding.question_id == state['initial_dto']['pending_question']['question_id']
    for invalid_answer in (wish, denial, wish + 'みんなの役の決め方を変えたいです。',
                           '進行役を引き受けました。' + denial, 'みんなは進行役を引き受けたいです。' + denial):
        with pytest.raises(PieceContractError):
            realize_piece_model_artifact(meaning, plan, body_blocks=(memo, invalid_answer), tier='premium',
                requested_format=None, realization_profile=MODEL_MEMO_SELECTION_PROFILE)
    blocks = [memo, answer]
    seen = _provider(monkeypatch, state['case_id'], blocks, realization_profile=MODEL_MEMO_SELECTION_PROFILE,
                     qwen9b=True)
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state, expected_blocks=blocks, visual_change=True)
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert result['source_unchanged'] and result['emlis_unchanged'] and len(calls) == 2 and len(seen) == 1


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('answer', ['今は嬉しいです', '今は嬉しいです！', '今は嬉しいです!', '現在は怖いです'])
def test_bound_feeling_keeps_the_authors_ending(natural_refined_db, monkeypatch, tier, answer, consent):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE

    state, handoff, _ = _prepare_natural(natural_refined_db, monkeypatch, tier=tier, first_answer=answer,
        paid_reply_bodies=('褒められたのに、嬉しくなかったのですね。', '気持ちを教えてくださり、ありがとうございます。'))
    blocks = [ONE, answer]
    _provider(monkeypatch, state['case_id'], blocks, realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state, expected_blocks=blocks)
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert handoff.feeling_question_id == handoff.supplemental.question_id
    assert result['source_unchanged'] and result['emlis_unchanged']


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('memo,written', [
    ('新しい職場に少し不安を感じています。', '職場で一人にならないかが不安です。'),
    ('来月からの職場でうまくやれるか心配です。', '先輩に相談できるかが心配です。'),
])
def test_first_person_setting_concern_survives_selected_piece(natural_refined_db, monkeypatch, tier, memo, written, consent):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from cocolon_meaning_experience_engine.emlis_answer_update import prepare_emlis_meaning
    from emlis_thread_service import _request

    state, handoff, calls = _prepare_natural(natural_refined_db, monkeypatch, tier=tier,
        case_id='personal-setting-concern', memo_text=memo, first_answer=written,
        paid_reply_bodies=('職場のことが気になっているのですね。', '具体的に心配なことを話してくださったのですね。'))
    snapshot = state['snapshot_before']
    checkpoint, = [e['payload'] for e in snapshot['events'] if e['kind'] == 'MEANING_UPDATE']
    update, = checkpoint['answer_update']['updates']
    assert update['operation'] == 'ADD' and len(update['target_meaning_refs']) == 1
    prepared = prepare_emlis_meaning(_request(snapshot, checkpoint_ref=checkpoint['checkpoint_id']))
    item, = prepared.accepted_nuclei
    assert item.kind == 'reaction' and item.semantic_frame.actor == 'current_user'
    assert item.semantic_frame.modality == 'feeling' and item.semantic_frame.time_scope == 'present'
    material = snapshot['thread']['data']['analysis_material']
    assert material['state'] == 'GENERATED', material['reason_codes']
    observation = [e for e in snapshot['events'] if e['kind'] == 'OBSERVATION'][-1]
    assert observation['payload']['artifact']['analysis_material'] == material
    claim, = material['source_duties']['claims']
    assert claim['proposition']['arguments'] == [['が', written.split('が')[0]]]
    assert claim['proposition']['result_state'] == 'CURRENT_FEELING'
    assert claim['proposition']['modality'] == 'feeling'
    assert any(f['source_role'] == 'SUPPLEMENTAL_ANSWER' and f['text'].rstrip('。') == written.rstrip('。')
               for f in material['active_fields'])
    assert handoff.supplemental.answer_text_private == written
    blocks = [memo, written]
    seen = _provider(monkeypatch, state['case_id'], blocks,
                     realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
    consent(state['owner'])
    result = _finish_refined_pipeline(natural_refined_db, monkeypatch, state, expected_blocks=blocks)
    assert result['detail']['piece_text'] == '\n\n'.join(blocks)
    assert result['source_unchanged'] and result['emlis_unchanged'] and len(calls) == 2 and len(seen) == 1


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('stage', ['initial', 'answer', 'correction'])
def test_private_appraisal_is_readable_but_cannot_be_issued_as_a_piece(
        natural_refined_db, monkeypatch, tier, stage):
    db = natural_refined_db
    owner, parent = str(uuid4()), str(uuid4())
    token = 'synthetic-private-appraisal'
    _update(db, 'insert into auth.users values ($1)', [owner])
    _update(db, 'insert into public.profiles values ($1,$2)', [owner, tier])
    personal = '原稿が終わらなかった。僕はだめだと思った。'
    memo = {'initial': personal, 'correction': '原稿を読み返した。', 'answer': ONE}[stage]
    _update(db, "insert into public.emotions values ($1,$2,(now()-interval '5 seconds') at time zone 'UTC',"
                "$3,'',array['仕事'],array['悲しみ'],$4::jsonb)",
            [parent, owner, memo, json.dumps([dict(type='悲しみ', strength='strong')])])
    _bind(db, monkeypatch, owner, token)
    async def writer(material):
        assert personal not in material.material_json
        return NaturalReply('原稿を読み返したんですね。', 'synthetic-natural-provider', material.source_prefix_ref)
    service = EmlisThreadService(runtime_profile=Q3_PROFILE, natural_reply_source=writer)
    dto = run(service.start(owner, parent))
    if stage == 'answer':
        dto = run(answer_question(service, owner, dto, personal))
    elif stage == 'correction':
        dto = run(service.correct_interpretation(owner, dto['thread_id'],
            target_event_id=dto['current_observation']['event_id'], target_text='原稿を読み返した',
            explanation=personal, expected_revision=dto['revision'], idempotency_key='change-appraisal'))
    assert dto['body_state'] == 'SAFETY' and '原稿が終わらなかった' in dto['current_observation']['text']
    assert dto == run(service.get(owner, parent))
    adapter = PieceSavedSourceAdapter()
    with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
        run(adapter.resolve_original_source_ref('Bearer ' + token, parent))
    if stage == 'answer':
        answer_id, = [e['event_id'] for e in dto['timeline'] if e['kind'] == 'ANSWER']
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            run(adapter.resolve_refined_handoff('Bearer ' + token, parent, opted_in=True,
                supplemental_answer_identity=answer_id))
    if stage == 'correction':
        with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
            run(adapter.resolve_corrected_handoff('Bearer ' + token, parent))
