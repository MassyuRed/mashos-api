"""Exercise the original-only history Piece through the isolated SQL writers."""

import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

import api_piece_v2
import emlis_thread_store
import piece_model_source
import piece_v2_source_adapter
import supabase_client
from cocolon_meaning_experience_engine.natural_reply import NaturalReply
from cocolon_meaning_experience_engine.piece_semantic_admission import PIECE_FIELD_SLOTS_FORMAT, receive_piece_model_candidate
from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
from cocolon_meaning_experience_engine.preparation_sources import piece_model_field_slots
from emlis_thread_service import EmlisThreadService, Q3_PROFILE
from piece_v2_contract import PieceContractError, canonical_sha256_hex
from piece_v2_preview_service import PiecePreviewService
from piece_v2_runtime_control import create_piece_preview_application
from piece_v2_visual import build_visual_recipe
from test_b05_deep_insight_lifecycle import (
    ISSUE, SAVE, VISUAL, corrected_db, effective_fence_db, mixed_fence_db,
    natural_refined_db, piece_db, recovered_natural_db, refined_pipeline_db,
    revised_frame_db, saved_piece_db,
)
from test_b05_effective_round_sql_fence import _apply
from test_b05_natural_refined_saved_pipeline import _prepare_natural
from test_b05_refined_source_fence_sql import _RECORD, _issue_args, _mutation_args, _saved_args, _update, rpc


@pytest.fixture(scope='module')
def history_piece_db(piece_db):
    _apply(piece_db, '20261129152000_piece_saved_original_history.sql')
    _apply(piece_db, '20261130100100_piece_bundled_emlis_source_read.sql')
    return piece_db


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_bundled_piece_read_preserves_refined_source_and_rechecks_it(history_piece_db, monkeypatch, tier):
    db = history_piece_db
    state, handoff, _ = _prepare_natural(db, monkeypatch, tier=tier, with_history=tier != 'free')
    owner, source, token = (state[k] for k in ('owner', 'source_id', 'token'))
    answer_id = handoff.supplemental.answer_id
    adapter = piece_v2_source_adapter.PieceSavedSourceAdapter()
    calls = []
    migration_ready = False

    async def count_reads(name, args, **kwargs):
        calls.append(name)
        if name == 'piece_emlis_source_read_v2' and not migration_ready:
            return httpx.Response(404, json={'code': 'PGRST202'})
        return await db.rpc(name, args, **kwargs)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', count_reads)
    previous = asyncio.run(adapter.resolve_refined_source_ref('Bearer ' + token, source,
        supplemental_answer_identity=answer_id, opted_in=True))
    assert calls.count('emlis_thread_read') == calls.count('emlis_thread_related_context') == 2

    migration_ready = True
    calls.clear()
    reference = asyncio.run(adapter.resolve_refined_source_ref('Bearer ' + token, source,
        supplemental_answer_identity=answer_id, opted_in=True))
    assert reference == previous == state['source_ref']
    assert calls == ['piece_emlis_source_read_v2'] * 2

    calls.clear()

    async def no_preview(_owner, _preview):
        return None

    async def write(name, args):
        assert name == ISSUE and args['p_owner_user_id'] == owner
        issued = rpc(db, name, args)
        if 'code' in issued:
            raise PieceContractError(issued['message'])
        return issued

    preview = PiecePreviewService(source_adapter=adapter, model_source=None)
    result = asyncio.run(preview.issue_original('Bearer ' + token, state['request'],
        idempotency_key='bundled-source-preview', ttl_seconds=600,
        renderer_version='piece.rn_bitmap_renderer.ios.v2', rpc=write, load_record=no_preview,
        expected_subscription_tier=tier))
    assert result['preview_revision'] == 1
    assert state['answer_text'].rstrip('。') in result['piece_text']
    assert calls == ['piece_emlis_source_read_v2'] * 2
    foreign = asyncio.run(db.rpc('piece_emlis_source_read_v2', {
        'p_user_id': str(uuid4()), 'p_input_id': source}))
    assert foreign.json()['code'] == 'P0002'


def test_bundled_read_is_service_only_and_owner_bound(history_piece_db):
    db = history_piece_db
    signature = 'public.piece_emlis_source_read_v2(uuid,uuid)'
    for role, expected in [('anon', False), ('authenticated', False), ('service_role', True)]:
        result = db.query("select has_function_privilege($1,$2,'EXECUTE') as allowed", [role, signature])
        assert result['rows'] == [{'allowed': expected}]
    missing = asyncio.run(db.rpc('piece_emlis_source_read_v2', {
        'p_user_id': str(uuid4()), 'p_input_id': str(uuid4())}))
    assert missing.json()['code'] == 'P0002'


@pytest.mark.parametrize('status,code,uses_legacy', [(404, 'PGRST202', True), (404, 'P0002', False), (503, '57P03', False)])
def test_bundled_read_falls_back_only_for_missing_schema_cache(monkeypatch, status, code, uses_legacy):
    calls = []
    source = {'original': {'id': 'synthetic'}}

    async def post(name, _args, **_kwargs):
        calls.append(name)
        return httpx.Response(status, json={'code': code}) if len(calls) == 1 else httpx.Response(200, json=source)

    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', post)
    read = emlis_thread_store.EmlisThreadStore().read_piece_source('owner', input_id='input')
    if uses_legacy:
        assert asyncio.run(read) == source
        assert calls == ['piece_emlis_source_read_v2', 'emlis_thread_read']
    else:
        with pytest.raises(emlis_thread_store.ThreadStoreError) as error:
            asyncio.run(read)
        assert error.value.status == status
        assert calls == ['piece_emlis_source_read_v2']


def archived_case(db, monkeypatch, generated_tier, access_tier):
    owner, source, dependency = (str(uuid4()) for _ in range(3))
    memo = '会議の資料を読み直した。終わって少し安心した。'
    emotion = json.dumps([{'type': '平穏', 'strength': 'medium'}], ensure_ascii=False)
    _update(db, 'insert into auth.users values($1)', [owner])
    _update(db, 'insert into public.profiles values($1,$2)', [owner, generated_tier])
    _update(db, """insert into public.emotions
        (id,user_id,created_at,memo,memo_action,category,emotions,emotion_details)
        values($1,$2,(now()-interval '5 seconds') at time zone 'UTC',$3,'',
            array['仕事'],array['平穏'],$4::jsonb),
        ($5,$2,(now()-interval '1 day') at time zone 'UTC',$3,'',
            array['仕事'],array['平穏'],$4::jsonb)""", [source, owner, memo, emotion, dependency])
    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', db.rpc)

    async def reply(material):
        return NaturalReply('資料を読み直し、少し安心できたのですね。', 'synthetic', material.source_prefix_ref)

    service = EmlisThreadService(runtime_profile=Q3_PROFILE, natural_reply_source=reply)
    dto = asyncio.run(service.start(owner, source))
    assert (dto['state'], dto['body_state'], dto['issued_count']) == ('COMPLETED', 'FINAL', 0), dto
    snapshot = asyncio.run(service.store.read(owner, input_id=source))
    assert len(snapshot['thread']['data']['context_guards']) == int(generated_tier != 'free')
    _update(db, 'update public.profiles set subscription_tier=$2 where id=$1', [owner, access_tier])
    original = snapshot['original']
    lineage = {
        'handoff_contract_version': 'cocolon.cross_core.source_handoff.v1',
        'piece_source_lineage_version': 'piece.source_lineage.v1',
        'source_kind': 'saved_original',
        'semantic_source_roles': ['original_input'],
        'archived_observation_id': dto['current_observation']['event_id'],
        'access_tier': access_tier,
        'body_free': True,
        'source_input': {
            'source_input_id': source,
            'source_input_version': 'emlis.current_input_bundle.v1',
            'source_input_bundle_commitment': 'sha256:' + 'a' * 64,
            'source_owner_user_id': owner,
            'source_recorded_at': datetime.fromisoformat(original['created_at']).replace(tzinfo=timezone.utc).isoformat(),
        },
    }
    record = _RECORD()
    recipe = build_visual_recipe('short_essay', tier=access_tier, theme='soft_paper')
    record.update(source_lineage=lineage, visual_recipe=recipe, visual_recipe_hash=canonical_sha256_hex(recipe))
    return dict(owner=owner, source=source, dependency=dependency, record=record,
                expected=dict(original=original, lineage=lineage, thread_id=snapshot['thread']['id'],
                              thread_revision=snapshot['thread']['revision']))


@pytest.mark.parametrize('generated_tier,access_tier', [('premium', 'plus'), ('plus', 'free'), ('free', 'plus')])
def test_history_original_piece_issues_changes_and_saves_after_a_plan_change(
        history_piece_db, monkeypatch, generated_tier, access_tier):
    db = history_piece_db
    case = archived_case(db, monkeypatch, generated_tier, access_tier)
    _update(db, 'delete from public.emotions where id=$1', [case['dependency']])
    issue = _issue_args(case) | {'p_expected_subscription_tier': access_tier}
    issued = rpc(db, ISSUE, issue)
    assert issued.get('preview_revision') == 1, issued
    assert rpc(db, ISSUE, issue) == issued | {'idempotency_replayed': True}

    recipe = build_visual_recipe('short_essay', tier=access_tier, theme='quiet_night')
    visual = _mutation_args(db, case, issued) | dict(p_expected_subscription_tier=access_tier,
        p_visual_recipe=recipe, p_visual_recipe_hash=canonical_sha256_hex(recipe))
    edited = rpc(db, VISUAL, visual)
    assert edited.get('preview_revision') == 2 and edited['piece_text'] == issued['piece_text'], edited
    save = _saved_args(case, issued | edited) | {'p_expected_subscription_tier': access_tier}
    saved = rpc(db, SAVE, save)
    assert saved.get('lifecycle_status') == 'saved' and saved['visibility_scope'] == 'private', saved
    _update(db, 'delete from public.emotions where id=$1', [case['source']])
    assert rpc(db, SAVE, save | {'p_replay_only': True, 'p_expected_source_state': None}) == saved | {
        'idempotency_replayed': True,
    }
    persisted = _update(db, 'select source_lineage, piece_text from public.piece_records where id=$1', [saved['piece_id']])
    assert persisted['rows'] == [dict(source_lineage=case['record']['source_lineage'], piece_text=issued['piece_text'])]


@pytest.mark.parametrize('change,error', [
    ('new-plan', 'PIECE_CONFLICT'), ('edited-input', 'PIECE_CONFLICT'),
    ('deleted-input', 'PIECE_NOT_FOUND'), ('stale-thread', 'PIECE_CONFLICT'),
    ('unfenced-save', 'PIECE_CONFLICT'),
])
def test_history_original_piece_draft_rechecks_source_and_plan(history_piece_db, monkeypatch, change, error):
    db = history_piece_db
    case = archived_case(db, monkeypatch, 'premium', 'plus')
    issue = _issue_args(case) | {'p_expected_subscription_tier': 'plus'}
    issued = rpc(db, ISSUE, issue)
    assert issued.get('preview_id'), issued
    visual = _mutation_args(db, case, issued) | {'p_expected_subscription_tier': 'plus'}
    save = _saved_args(case, issued) | {'p_expected_subscription_tier': 'plus'}
    if change == 'unfenced-save':
        save.update(p_expected_source_state=None, p_expected_subscription_tier=None)
    else:
        sql, identifier = {
            'new-plan': ("update public.profiles set subscription_tier='free' where id=$1", case['owner']),
            'edited-input': ("update public.emotions set memo=memo||'更新' where id=$1", case['source']),
            'deleted-input': ('delete from public.emotions where id=$1', case['source']),
            'stale-thread': ('update public.emlis_input_threads set revision=revision+1 where id=$1',
                             case['expected']['thread_id']),
        }[change]
        _update(db, sql, [identifier])
        assert rpc(db, ISSUE, issue).get('message') == error
        assert rpc(db, VISUAL, visual).get('message') == error
    assert rpc(db, SAVE, save).get('message') == error
    assert _update(db, 'select count(*)::int as count from public.piece_quota_consumptions where owner_user_id=$1',
                   [case['owner']])['rows'] == [{'count': 0}]


def test_history_original_piece_low_level_issue_cannot_use_another_observation(history_piece_db, monkeypatch):
    db = history_piece_db
    case = archived_case(db, monkeypatch, 'premium', 'plus')
    issue = _issue_args(case)
    issue.pop('p_expected_subscription_tier')
    issue.pop('p_expected_source_state')
    issue['p_record'] = deepcopy(case['record'])
    issue['p_record']['source_lineage']['archived_observation_id'] = str(uuid4())
    assert rpc(db, ISSUE, issue).get('message') == 'PIECE_CONFLICT'


@pytest.mark.parametrize('tier,renderer', [
    ('free', 'piece.rn_bitmap_renderer.android.v1'),
    ('plus', 'piece.rn_bitmap_renderer.ios.v2'),
])
def test_history_original_piece_reaches_http_preview_edit_save_and_export(history_piece_db, monkeypatch, tier, renderer):
    db = history_piece_db
    case = archived_case(db, monkeypatch, 'premium', tier)
    owner, source = case['owner'], case['source']
    source_memo = case['expected']['original']['memo']
    historical_memo = 'ほかの保存した記録は、作品の材料に含めません。'
    _update(db, 'update public.emotions set memo=$2 where id=$1', [case['dependency'], historical_memo])
    server = create_piece_preview_application(
        preview_requested=True, preview_ready=True, save_requested=True, save_ready=True,
        owner_read_requested=True, owner_read_ready=True, export_requested=True, export_ready=True,
        preview_runtime={'ttl_seconds': 600, 'renderer_version': 'piece.rn_bitmap_renderer.ios.v1'},
    )
    authorization = 'Bearer synthetic-history-piece-owner'
    model = object()
    model_inputs = []

    async def authenticate(value):
        assert value == authorization
        return owner

    async def post_rpc(name, args, **_kwargs):
        result = rpc(db, name, args)
        if isinstance(result, dict) and 'code' in result:
            return httpx.Response(400, json=result)
        if result is None:
            return httpx.Response(200, content=b'null', headers={'Content-Type': 'application/json'})
        return httpx.Response(200, json=result)

    async def read_table(path, *, params, **_kwargs):
        assert path == '/rest/v1/piece_records'
        columns = params['select'].split(',')
        assert all(column.replace('_', '').isalnum() for column in columns)
        result = _update(db, f"select {','.join(columns)} from public.piece_records where id=$1 and owner_user_id=$2",
                         [params['id'][3:], params['owner_user_id'][3:]])
        return httpx.Response(200, json=result['rows'])

    async def call_model(selected, prepared, *, source_request):
        assert selected is model and source_request.tier == tier
        assert historical_memo not in prepared.private_json
        assert '資料を読み直し、少し安心できたのですね。' not in prepared.private_json
        slots = piece_model_field_slots(prepared.payload())
        model_inputs.append(tuple(slot['literal'] for slot in slots.values()))
        return receive_piece_model_candidate(prepared, raw_output=json.dumps({
            'field_blocks': {key: slot['literal'] for key, slot in slots.items()},
        }, ensure_ascii=False), finish_reason='stop', candidate_format=PIECE_FIELD_SLOTS_FORMAT,
            realization_profile=MODEL_MEMO_SELECTION_PROFILE)

    monkeypatch.setattr(api_piece_v2, '_verify_bearer', authenticate)
    monkeypatch.setattr(piece_v2_source_adapter, '_require_user_id', authenticate)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', post_rpc)
    monkeypatch.setattr(supabase_client, 'sb_get', read_table)
    monkeypatch.setattr(piece_model_source, 'application_piece_model_source', lambda: model)
    monkeypatch.setattr(piece_model_source, 'application_piece_realization_profile', lambda: MODEL_MEMO_SELECTION_PROFILE)
    monkeypatch.setattr(piece_model_source, 'require_current_piece_model_source', lambda selected: None)
    monkeypatch.setattr(piece_model_source, 'call_piece_model_source', call_model)
    client = TestClient(server, headers={
        'Authorization': authorization, 'X-Piece-Palette': '3', 'X-Piece-Renderer': renderer,
    })

    ref_response = client.get(f'/emotion/piece/source-ref/{source}')
    assert ref_response.status_code == 200, ref_response.text
    ref = ref_response.json()
    assert ref == {
        'source_input_id': source,
        'source_input_version': 'emlis.current_input_bundle.v1',
        'source_input_bundle_commitment': ref['source_input_bundle_commitment'],
        'emlis_observation_stage': 'normal_observation',
        'emlis_observation_result_identity': ref['emlis_observation_result_identity'],
        'question_need_decision_identity': None,
        'supplemental_answer_identity': None,
    }
    assert ref['emlis_observation_result_identity'].startswith('saved-original:')
    assert case['record']['source_lineage']['archived_observation_id'] not in ref_response.text
    assert not model_inputs

    preview_url = '/emotion/piece/preview'
    visuals = {'theme_id': 'soft_paper', 'aspect_ratio': '4:5', 'branding_mode': None}
    request = {'source_ref': ref, 'requested_format': None, 'visual_selection': visuals}
    issue_headers = {'Idempotency-Key': 'original-history-preview'}
    issued = client.post(preview_url, headers=issue_headers, json=request)
    assert issued.status_code == 200, issued.text
    preview = issued.json()
    assert model_inputs == [(source_memo,)] and preview['piece_text'] == source_memo
    assert preview['renderer_version'] == renderer
    assert 'source_lineage' not in preview
    replayed = client.post(preview_url, headers=issue_headers, json=request)
    assert replayed.status_code == 200 and replayed.json()['preview_id'] == preview['preview_id']

    edited = client.patch(f"{preview_url}/{preview['preview_id']}", json={
        'expected_preview_revision': preview['preview_revision'],
        'visual_selection': visuals | {'theme_id': 'quiet_night'},
    })
    assert edited.status_code == 200, edited.text
    revised = edited.json()
    assert revised['preview_revision'] == 2
    assert revised['piece_text_hash'] == preview['piece_text_hash']
    assert revised['content_payload_hash'] == preview['content_payload_hash']
    assert revised['visual_recipe_hash'] != preview['visual_recipe_hash']

    save = {'preview_id': revised['preview_id'], 'expected_preview_revision': revised['preview_revision'],
            **{key: revised[key] for key in ('piece_text_hash', 'content_payload_hash', 'visual_recipe_hash')}}
    saved = client.post('/emotion/piece/save', headers={'Idempotency-Key': 'original-history-save'}, json=save)
    assert saved.status_code == 200, saved.text
    piece_id = saved.json()['piece_id']
    detail = client.get(f'/emotion/piece/{piece_id}')
    assert detail.status_code == 200, detail.text
    for key in ('piece_text', 'piece_text_hash', 'content_payload_hash', 'visual_recipe_hash', 'visual_recipe'):
        assert detail.json()[key] == revised[key]
    assert 'source_lineage' not in detail.json()
    assert client.get(f'/emotion/piece/{piece_id}/export').json() == detail.json()
    assert model_inputs == [(source_memo,)]
    stored = _update(db, 'select source_lineage from public.piece_records where id=$1', [piece_id])
    lineage = deepcopy(case['record']['source_lineage'])
    lineage['source_input']['source_input_bundle_commitment'] = ref['source_input_bundle_commitment']
    assert stored['rows'] == [{'source_lineage': lineage}]
