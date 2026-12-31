"""Saved choices are authoritative across Piece reads, preview checks and save."""
import asyncio
import hashlib
from datetime import datetime, timezone
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api_piece_v2
import piece_v2_inspection as inspection
import piece_v2_source_adapter as adapter
import piece_v2_preview_service as preview
import supabase_client
from piece_v2_contract import PieceContractError
from piece_v2_save_service import PieceSaveService
from piece_v2_source_ref_http import source_ref_router
from test_b05_piece_preview_layout_fit import PreviewFixture, OWNER, INPUT
from test_b05a_piece_refined_source_handoff import snapshot, Store, ANSWER

AUTH = 'Bearer synthetic-owner'
URL = '/emotion/piece/source-ref/' + INPUT
THOUGHT = '家族とゆっくり話せて、少しほっとした。'
REPLY = '明日も一緒に過ごしたい。'
EXPLANATION = '本当は、ただ話を聞いてほしかった。'
ACTION = '昼に出かけた。'
HASH = 'sha256:' + 'a' * 64


@pytest.fixture
def api(monkeypatch):
    original = dict(id=INPUT, created_at=datetime.now(timezone.utc).isoformat(), memo=THOUGHT,
                    memo_action=ACTION, category=['生活'], emotions=['自己理解'],
                    emotion_details=[dict(type='自己理解', strength='medium')])
    binding = dict(original=original, subscription_tier='plus', commitment=HASH, texts=[])
    calls = []

    async def owner(authorization):
        assert authorization == AUTH
        return OWNER

    async def rpc(name, args, **kwargs):
        assert name == 'piece_selected_texts_binding'
        assert args == dict(p_owner=OWNER, p_saved_input=INPUT, p_expected_commitment=args['p_expected_commitment'])
        calls.append(args['p_expected_commitment'])
        return httpx.Response(200, json=binding)

    monkeypatch.setattr(api_piece_v2, '_verify_bearer', owner)
    monkeypatch.setattr(adapter, '_require_user_id', owner)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', rpc)
    app = FastAPI()
    app.state.piece_v2_runtime = dict(requested=dict(piece_v2_preview_enabled=True),
                                     ready=dict(piece_v2_preview_enabled=True))
    app.include_router(source_ref_router)
    return TestClient(app, headers={'Authorization': AUTH}), binding, calls


def _request(client):
    response = client.get(URL + '?selected_texts=1')
    assert response.status_code == 200, response.text
    assert response.json() == dict(source_kind='selected_texts', source_input_id=INPUT, source_commitment=HASH)
    assert response.headers['cache-control'] == 'no-store'
    return dict(source_ref=response.json(), requested_format=None,
                visual_selection=dict(theme_id=None, aspect_ratio=None, branding_mode=None))


@pytest.mark.parametrize('tier,texts', [
    *[(tier, texts) for tier in ('plus', 'premium')
      for texts in ([], [REPLY], [EXPLANATION], [REPLY, EXPLANATION])],
    ('premium', [REPLY, 'また話せることが嬉しかった。', 'まだ迷っている。', EXPLANATION]),
])
def test_private_choices_preview_and_save(api, monkeypatch, tier, texts):
    client, binding, calls = api
    binding.update(subscription_tier=tier, texts=texts)
    request = _request(client)
    selected = '\n'.join([THOUGHT, *texts])
    seen = []

    inspect = inspection.inspect_copy
    def inspect_words(text):
        seen.append(text)
        return inspect(text)

    def forbidden(*args, **kwargs):
        pytest.fail('personal Piece should not request authored text')

    monkeypatch.setattr(inspection, 'inspect_copy', inspect_words)
    fixture = PreviewFixture(tier=tier)
    service = preview.PiecePreviewService(model_source=forbidden)
    issued = asyncio.run(service.issue_original(AUTH, request, idempotency_key='preview-selected',
        ttl_seconds=300, renderer_version='synthetic-renderer.v1', load_record=fixture.load_record,
        rpc=fixture.rpc, expected_subscription_tier=tier))
    assert issued['piece_text'] == selected
    assert seen and all(text == selected for text in seen)
    assert ACTION not in issued['piece_text']
    assert 'source_lineage' not in issued
    fence = fixture.writes[0]['p_expected_source_state']
    assert set(fence) == {'original', 'lineage'}
    assert fence['original'] == binding['original']
    assert fence['lineage']['selected_texts'] == {
        'source_version': 'piece.selected_texts.v1', 'source_commitment': HASH}
    assert all(text not in str(fence['lineage']) for text in [THOUGHT, *texts])

    saved = []
    async def save_rpc(name, args):
        assert name == 'piece_save_v2'
        saved.append(args)
        return dict(piece_id=issued['preview_id'], consumption_id=str(uuid4()), lifecycle_status='saved',
                    visibility_scope='private', row_version=2, saved_at=datetime.now(timezone.utc).isoformat(),
                    idempotency_replayed=False)

    save = PieceSaveService(load_record=fixture.load_record, rpc=save_rpc)
    payload = {key: issued[key] for key in ('preview_id', 'piece_text_hash', 'content_payload_hash', 'visual_recipe_hash')}
    payload['expected_preview_revision'] = issued['preview_revision']
    def commit():
        return asyncio.run(save.save(AUTH, authenticated_user_id=OWNER,
                                     request=payload, idempotency_key='save-selected'))

    binding['commitment'] = 'sha256:' + 'b' * 64
    with pytest.raises(PieceContractError, match='PIECE_CONFLICT'):
        commit()
    assert not saved
    binding['commitment'] = HASH
    assert commit()['lifecycle_status'] == 'saved'
    assert saved[0]['p_expected_source_state'] == fence
    assert len(calls) >= 5 and calls == [None, *([HASH] * (len(calls)-1))]


@pytest.mark.parametrize('query', ['selected_texts=0', 'selected_texts=1&selected_texts=1',
    'selected_texts=1&supplemental_answer_identity=' + ANSWER, 'selected_texts=1&deep_insight_question_id=' + INPUT])
def test_selected_texts_is_exclusive(api, query):
    client, _, calls = api
    assert client.get(URL + '?' + query).status_code == 400
    assert not calls


@pytest.mark.parametrize('patch', [dict(subscription_tier='free'), dict(texts=[None]),
    dict(texts=[' ']), dict(texts=[REPLY] * 3), dict(question='forbidden'), dict(commitment='wrong')])
def test_invalid_bindings_fail_closed(api, patch):
    client, binding, _ = api
    binding.update(patch)
    response = client.get(URL + '?selected_texts=1')
    assert response.status_code == 503 and response.json() == {'code': 'PIECE_TEMPORARILY_UNAVAILABLE'}


def test_client_may_not_inject_words(api):
    client, _, calls = api
    request = _request(client)
    request['source_ref']['texts'] = [REPLY]
    with pytest.raises(PieceContractError, match='PIECE_REQUEST_INVALID'):
        asyncio.run(preview.PiecePreviewService().prepare_original(AUTH, request))
    assert calls == [None]


@pytest.mark.parametrize('choice', [True, False])
def test_legacy_answer_id_cannot_override_saved_choice(api, choice):
    value = snapshot(tier='plus')
    next(e for e in value['events'] if e['kind'] == 'ANSWER')['payload']['include_in_piece'] = choice
    source = adapter.PieceSavedSourceAdapter(store=Store(value))
    with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
        asyncio.run(source.resolve_refined_handoff(AUTH, INPUT, supplemental_answer_identity=ANSWER, opted_in=True))


def test_missing_thought_and_sensitive_selected_text_do_not_reach_model(api):
    client, binding, _ = api
    binding['texts'] = ['連絡先は test@example.com です。']
    request = _request(client)
    def forbidden(*args):
        pytest.fail('private material reached the model')
    service = preview.PiecePreviewService(model_source=forbidden)
    fixture = PreviewFixture(tier='plus')
    with pytest.raises(PieceContractError, match='PIECE_SAFETY_UNAVAILABLE'):
        asyncio.run(service.issue_original(AUTH, request, idempotency_key='blocked-selected',
            ttl_seconds=300, renderer_version='synthetic-renderer.v1', load_record=fixture.load_record,
            rpc=fixture.rpc, expected_subscription_tier='plus'))
    assert not fixture.writes
    binding['original']['memo'] = ''
    assert client.get(URL + '?selected_texts=1').status_code == 422


@pytest.mark.parametrize('case,fallback', [('answer_off', True), ('answer_off', False),
                                            ('old_answer_with_new_eius', False)])
def test_legacy_preview_stops_before_unselected_answer_reaches_writer(api, monkeypatch, case, fallback):
    import emlis_thread_store
    value = snapshot(tier='plus')
    source = adapter.PieceSavedSourceAdapter(store=Store(value))
    legacy = asyncio.run(source.resolve_refined_source_ref(
        AUTH, INPUT, supplemental_answer_identity=ANSWER, opted_in=True))
    requests = []
    if case == 'answer_off':
        next(e for e in value['events'] if e['kind'] == 'ANSWER')['payload']['include_in_piece'] = False
    else:
        value['selected_texts_required'] = True

    async def rpc(name, payload, **kwargs):
        requests.append(name)
        if name == 'piece_emlis_source_read_v2' and fallback:
            return httpx.Response(404, json={'code': 'PGRST202'})
        if name in ('piece_emlis_source_read_v2', 'emlis_thread_read'):
            return httpx.Response(200, json=value)
        pytest.fail('legacy source may not look up a selection or consume the model')

    def forbidden(*args, **kwargs):
        pytest.fail('legacy selection reached the writer')
    monkeypatch.setattr(emlis_thread_store, 'sb_post_rpc', rpc)
    monkeypatch.setattr(preview, '_project_handoff_source', forbidden)
    service = preview.PiecePreviewService(model_source=forbidden)
    fixture = PreviewFixture(tier='plus')
    request = dict(source_ref=legacy, requested_format=None,
                   visual_selection=dict(theme_id=None, aspect_ratio=None, branding_mode=None))
    with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
        asyncio.run(service.issue_original(AUTH, request, idempotency_key='legacy-selection',
            ttl_seconds=300, renderer_version='synthetic-renderer.v1', load_record=fixture.load_record,
            rpc=fixture.rpc, expected_subscription_tier='plus'))
    assert not fixture.writes
    expected = ['piece_emlis_source_read_v2']
    if fallback:
        expected.append('emlis_thread_read')
    assert requests == expected


def test_revalidation_binds_exact_original_and_selected_words(api):
    client, binding, _ = api
    binding['texts'] = [REPLY]
    _request(client)
    source = adapter.PieceSavedSourceAdapter()
    previous = asyncio.run(source.resolve_selected_handoff(AUTH, INPUT, expected_commitment=HASH))
    binding['texts'].append(EXPLANATION)
    with pytest.raises(PieceContractError, match='PIECE_CONFLICT'):
        asyncio.run(source.revalidate_selected_handoff(AUTH, previous))
    binding['texts'] = [REPLY]
    binding['original']['memo_action'] += ' '
    with pytest.raises(PieceContractError, match='PIECE_CONFLICT'):
        asyncio.run(source.revalidate_selected_handoff(AUTH, previous))


def test_redaction_is_bound_to_joined_text_and_reinspected(api):
    client, binding, _ = api
    sensitive = '連絡先は test@example.com です。'
    binding['texts'] = [sensitive]
    request = _request(client)
    joined = THOUGHT + '\n' + sensitive
    start = joined.index('test@example.com')
    request['redaction'] = dict(kind='memo', text_hash=hashlib.sha256(joined.encode()).hexdigest(),
        ranges=[dict(start=start, end=start + len('test@example.com'), replacement='○○')])
    fixture = PreviewFixture(tier='plus')
    service = preview.PiecePreviewService(model_source=None)
    def issue():
        return asyncio.run(service.issue_original(AUTH, request, idempotency_key='protected-selected',
            ttl_seconds=300, renderer_version='synthetic-renderer.v1', load_record=fixture.load_record,
            rpc=fixture.rpc, expected_subscription_tier='plus'))
    digest = request['redaction']['text_hash']
    request['redaction']['text_hash'] = hashlib.sha256(THOUGHT.encode()).hexdigest()
    with pytest.raises(PieceContractError, match='PIECE_HASH_MISMATCH'):
        issue()
    request['redaction']['text_hash'] = digest
    assert issue()['piece_text'] == joined.replace('test@example.com', '○○')
    assert fixture.writes[0]['p_record']['safety_state'] == 'adjusted'


def test_selection_length_limit_never_truncates_the_thought(api):
    client, binding, _ = api
    binding['texts'] = ['あ' * 420]
    request = _request(client)
    fixture = PreviewFixture(tier='plus')
    with pytest.raises(PieceContractError, match='PIECE_FORMAT_NOT_ELIGIBLE:length'):
        asyncio.run(preview.PiecePreviewService(model_source=None).issue_original(
            AUTH, request, idempotency_key='long-selected', ttl_seconds=300,
            renderer_version='synthetic-renderer.v1', load_record=fixture.load_record,
            rpc=fixture.rpc, expected_subscription_tier='plus'))
    assert not fixture.writes


@pytest.mark.parametrize('decision', ['CLEAR', 'HOLD'])
def test_ambiguous_phrase_context_can_only_use_the_selected_words(api, decision):
    client, binding, _ = api
    binding['texts'] = ['楓とご飯を食べた。']
    request = _request(client)
    selected = THOUGHT + '\n' + binding['texts'][0]
    fixture = PreviewFixture(tier='plus')
    context = []

    class ContextReview:
        async def inspect_context(self, text):
            context.append(text)
            return decision

        async def __call__(self, *args, **kwargs):
            pytest.fail('the reviewer may not author the Piece')

    service = preview.PiecePreviewService(model_source=ContextReview())
    def issue():
        return asyncio.run(service.issue_original(AUTH, request, idempotency_key='context-selected',
            ttl_seconds=300, renderer_version='synthetic-renderer.v1', load_record=fixture.load_record,
            rpc=fixture.rpc, expected_subscription_tier='plus'))
    if decision == 'HOLD':
        with pytest.raises(PieceContractError, match='PIECE_SAFETY_UNAVAILABLE:context'):
            issue()
        assert not fixture.writes
    else:
        assert issue()['piece_text'] == selected
    assert context == [selected]


def test_appearance_change_never_replaces_the_selected_words(api):
    client, binding, _ = api
    binding['texts'] = [EXPLANATION]
    request = _request(client)
    fixture = PreviewFixture(tier='plus')
    service = preview.PiecePreviewService(model_source=None)
    issued = asyncio.run(service.issue_original(AUTH, request, idempotency_key='edit-selected',
        ttl_seconds=300, renderer_version='synthetic-renderer.v1', load_record=fixture.load_record,
        rpc=fixture.rpc, expected_subscription_tier='plus'))
    async def mutate(name, args):
        assert name == 'piece_mutate_preview_visual_v2'
        assert args['p_expected_source_state'] == fixture.writes[0]['p_expected_source_state']
        return dict(issued, visual_recipe=args['p_visual_recipe'], visual_recipe_hash=args['p_visual_recipe_hash'],
                    row_version=2, preview_revision=2)
    after = asyncio.run(service.mutate_original_visual(AUTH, authenticated_user_id=OWNER,
        preview_id=issued['preview_id'], expected_subscription_tier='plus',
        request=dict(expected_preview_revision=1, visual_selection=dict(request['visual_selection'],
                     aspect_ratio='9:16')), rpc=mutate, load_record=fixture.load_record))
    assert after['piece_text'] == THOUGHT + '\n' + EXPLANATION
    assert after['preview_revision'] == 2


@pytest.mark.parametrize('extra', [0, 1])
def test_http_length_boundary_includes_checked_words_only(api, monkeypatch, extra):
    from unittest.mock import AsyncMock
    from piece_v2_quota import project_piece_quota
    client, binding, _ = api
    binding['texts'] = ['あ' * (420 - len(THOUGHT) + extra)]
    request = _request(client)
    app = client.app
    app.include_router(api_piece_v2.router)
    app.state.piece_preview_runtime = {'ttl_seconds': 300, 'renderer_version': 'synthetic-renderer.v1'}
    fixture = PreviewFixture(tier='plus')
    async def read(*args, **kwargs):
        return httpx.Response(200, json=[])
    monkeypatch.setattr(supabase_client, 'sb_get', read)
    monkeypatch.setattr(api_piece_v2, '_preview_rpc', fixture.rpc)
    monkeypatch.setattr('piece_v2_quota.read_piece_quota', AsyncMock(return_value=project_piece_quota(
        server_tier='plus', saved_count=0, server_now=datetime.now(timezone.utc))))
    response = client.post('/emotion/piece/preview', headers={'Idempotency-Key': 'size-selected',
                           'X-Piece-Image-Policy': '2'}, json=request)
    if extra:
        assert response.status_code == 422 and response.headers['X-Piece-Review'] == 'length'
        assert not fixture.writes
    else:
        assert response.status_code == 200, response.text
        assert response.json()['piece_text'] == THOUGHT + '\n' + binding['texts'][0]


def test_explicit_old_draft_can_be_replayed_and_saved_but_not_regenerated(api, monkeypatch):
    import test_b05a_piece_refined_source_handoff as legacy
    from piece_v2_contract import canonical_sha256_hex
    from piece_v2_store import _key_hash

    monkeypatch.setattr(legacy, 'ANSWER_TEXT', '私は嬉しかった。')
    value = snapshot(profile=legacy.Q3_PROFILE, tier='plus')
    source = adapter.PieceSavedSourceAdapter(store=Store(value))
    ref = asyncio.run(source.resolve_refined_source_ref(AUTH, INPUT, supplemental_answer_identity=ANSWER,
                                                       opted_in=True))
    request = dict(source_ref=ref, requested_format=None,
                   visual_selection=dict(theme_id=None, aspect_ratio=None, branding_mode=None))
    service = preview.PiecePreviewService(source_adapter=source, model_source=None)
    fixture = PreviewFixture(tier='plus')
    # Seed the exact legacy artifact and its immutable draft identity as they
    # would have existed before introducing per-answer choices.
    old = asyncio.run(service.prepare_original(AUTH, request))
    record = old.artifact_payload()
    for key in ('api_contract_version', 'piece_contract_version', 'visibility_scope'):
        record.pop(key)
    record.update(source_lineage=preview._canonical_handoff_lineage(old.handoff),
                  renderer_version='synthetic-renderer.v1', safety_state='ready')
    issued = asyncio.run(fixture.rpc('piece_issue_preview_v2', {
        'p_owner_user_id': OWNER, 'p_record': record, 'p_request_hash': canonical_sha256_hex(request),
        'p_idempotency_key_hash': _key_hash('old-accepted'),
    }))

    # An EIUS submission made after this preview has its own saved choice.
    value['selected_texts_required'] = True
    def forbidden(*args, **kwargs):
        pytest.fail('an old draft must not be regenerated')
    monkeypatch.setattr(preview, 'generate_piece_candidate', forbidden)
    def reopen(key):
        return asyncio.run(service.issue_original(AUTH, request, idempotency_key=key,
            ttl_seconds=300, renderer_version='synthetic-renderer.v1', load_record=fixture.load_record,
            rpc=fixture.rpc, expected_subscription_tier='plus'))
    with pytest.raises(PieceContractError, match='PIECE_SOURCE_NOT_ELIGIBLE'):
        reopen('different-key')
    replay = reopen('old-accepted')
    assert replay['idempotency_replayed'] and replay['piece_text'] == issued['piece_text']
    assert len(fixture.writes) == 1
    async def save(name, args):
        assert name == 'piece_save_v2' and args['p_expected_source_state']['lineage'] == record['source_lineage']
        return dict(piece_id=issued['preview_id'], consumption_id=str(uuid4()), lifecycle_status='saved',
                    visibility_scope='private', row_version=2, saved_at=datetime.now(timezone.utc).isoformat(),
                    idempotency_replayed=False)
    saver = PieceSaveService(source_adapter=source, load_record=fixture.load_record, rpc=save)
    body = {key: issued[key] for key in ('preview_id', 'piece_text_hash', 'content_payload_hash', 'visual_recipe_hash')}
    assert asyncio.run(saver.save(AUTH, authenticated_user_id=OWNER, idempotency_key='save-old-draft',
                                  request=dict(body, expected_preview_revision=1)))['lifecycle_status'] == 'saved'


def test_legacy_explicit_selection_without_a_new_choice_still_works(api, monkeypatch):
    import test_b05a_piece_refined_source_handoff as legacy
    monkeypatch.setattr(legacy, 'ANSWER_TEXT', '私は嬉しかった。')
    source = adapter.PieceSavedSourceAdapter(store=Store(snapshot(profile=legacy.Q3_PROFILE, tier='plus')))
    ref = asyncio.run(source.resolve_refined_source_ref(AUTH, INPUT, supplemental_answer_identity=ANSWER,
                                                       opted_in=True))
    request = dict(source_ref=ref, requested_format=None,
                   visual_selection=dict(theme_id=None, aspect_ratio=None, branding_mode=None))
    service = preview.PiecePreviewService(source_adapter=source, model_source=None)
    fixture = PreviewFixture(tier='plus')
    issued = asyncio.run(service.issue_original(AUTH, request, idempotency_key='legacy-opted-in',
        ttl_seconds=300, renderer_version='synthetic-renderer.v1', load_record=fixture.load_record,
        rpc=fixture.rpc, expected_subscription_tier='plus'))
    assert issued['piece_text'] == legacy.ORIGINAL_TEXT + '\n\n' + legacy.ANSWER_TEXT


@pytest.mark.parametrize('tier', ['plus', 'premium'])
@pytest.mark.parametrize('leading', [[], ['本当は嬉しかった']])
def test_selected_personal_words_start_a_line_even_after_unpunctuated_text(api, tier, leading):
    client, binding, _ = api
    binding['original']['memo'] = 'すこし安心した🌙'
    binding.update(subscription_tier=tier, texts=[*leading, '結衣に会った'])
    request = _request(client)
    fixture = PreviewFixture(tier=tier)
    service = preview.PiecePreviewService(model_source=None)

    def issue():
        return asyncio.run(service.issue_original(AUTH, request, idempotency_key='selected-name',
            ttl_seconds=300, renderer_version='synthetic-renderer.v1', load_record=fixture.load_record,
            rpc=fixture.rpc, expected_subscription_tier=tier))

    with pytest.raises(PieceContractError, match='PIECE_SAFETY_UNAVAILABLE') as caught:
        issue()
    assert not fixture.writes
    original = '\n'.join([binding['original']['memo'], *binding['texts']])
    start = len(original[:original.index('結衣')].encode('utf-16-le')) // 2
    assert caught.value.review_range == (start, start + 2)
    request['redaction'] = dict(kind='memo', text_hash=hashlib.sha256(original.encode()).hexdigest(),
        ranges=[dict(start=start, end=start + 2, replacement='友人')])
    assert issue()['piece_text'] == original.replace('結衣', '友人')
    assert binding['texts'][-1] == '結衣に会った'
