"""Exercise adjusted saved-input Pieces with the existing transactional writers."""

import asyncio
from dataclasses import replace
from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

import piece_model_source
import piece_v2_preview_service as preview_service
from cocolon_meaning_experience_engine.piece_deep_insight import PieceDeepInsightSourceSnapshot
from cocolon_meaning_experience_engine.piece_refined import PieceCorrectedSourceSnapshot, PieceRefinedSourceSnapshot
from piece_v2_contract import PieceContractError, canonical_json_bytes, canonical_sha256_hex
from piece_v2_generation import PieceSourceSnapshot
from piece_v2_preview_service import PiecePreviewService
from piece_v2_safety_review import review_prepared_original
from test_b05_piece_preview_layout_fit import FIT_KEY, PreviewFixture
from test_cmee_piece_request_saved_pipeline import _finish_saved_request, _prepare_saved_request
from test_piece_image_quota_sql import (
    client_for, corrected_db, effective_fence_db, history_piece_db, image_quota_db,
    image_payload, mixed_fence_db, natural_refined_db, piece_db, recovered_natural_db,
    refined_pipeline_db, revised_frame_db, save_definition_before_image_quota, saved_piece_db,
)


def saved_source(db, monkeypatch, memo, action='', *, tier='free'):
    stamp = db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp']
    record = dict(id='adjusted-piece', created_at=stamp, memo=memo, memo_action=action,
                  category=['生活'], emotions=['不安'],
                  emotion_details=[dict(type='不安', strength='medium')])
    return _prepare_saved_request(db, monkeypatch, record, tier=tier, receive_questions=False)


def no_piece_provider(*_args, **_kwargs):
    pytest.fail('A sensitive source must not be handed to the Piece provider')


@pytest.mark.parametrize('tier,memo,action,unsafe,retained', [
    ('free', '連絡先は 202-555-0142。何度も連絡が来て疲れた。', '今日は休みたい。',
     '202-555-0142', '何度も連絡が来て疲れた。'),
    ('plus', '東京都新宿区西新宿99丁目99番99号で不安になった。', '',
     '東京都新宿区西新宿99丁目99番99号', '不安になった。'),
    ('free', 'あいつは最低。あの言い方に腹が立った。', '',
     'あいつは最低', 'あの言い方に腹が立った。'),
])
def test_owner_reviews_same_adjusted_body_before_saving_exporting_and_posting(
        image_quota_db, monkeypatch, tier, memo, action, unsafe, retained):
    db = image_quota_db
    state = saved_source(db, monkeypatch, memo, action, tier=tier)
    monkeypatch.setattr(piece_model_source, 'application_piece_model_source', no_piece_provider)
    monkeypatch.setattr(piece_model_source, 'call_piece_model_source', no_piece_provider)
    result = _finish_saved_request(db, monkeypatch, state, expected_piece_author_calls=0,
        visual_selection={'theme_id': 'quiet_night', 'aspect_ratio': None, 'branding_mode': None},
        defer_image_quota=True)
    preview, detail = result['preview'], result['detail']
    assert preview['visibility_scope'] == detail['visibility_scope'] == 'private'
    assert preview['safety_state'] == detail['content_status'] == 'adjusted'
    assert result['persisted_row']['safety_state'] == 'adjusted'
    assert preview['piece_text'] == detail['piece_text'] == retained
    assert detail['content_payload']['body_blocks'] == retained.split('\n\n')
    for surface in (preview, result['replay'], result['save'], detail):
        assert unsafe not in json.dumps(surface, ensure_ascii=False)
        assert 'source_lineage' not in surface
        if action:
            assert action not in json.dumps(surface, ensure_ascii=False)
    assert result['source_unchanged'] and result['emlis_unchanged']

    client = client_for(db, monkeypatch, state['owner'])
    client.headers['X-Piece-Palette'] = '3'
    path = f"/emotion/piece/{detail['piece_id']}"
    assert client.get(path + '/export', headers={'Authorization': 'Bearer other'}).status_code == 404
    export = client.get(path + '/export')
    assert export.status_code == 200, export.text
    assert export.json()['piece_text'] == retained and unsafe not in export.text
    image = client.post(path + '/image-use', json=image_payload(detail))
    assert image.status_code == 200, image.text
    posted = client.patch(path + '/visibility', json={
        'expected_row_version': detail['row_version'], 'visibility_scope': 'public',
    })
    assert posted.status_code == 200, posted.text
    public = client.get(path)
    assert public.status_code == 200, public.text
    assert public.json()['piece_text'] == retained and public.json()['visibility_scope'] == 'public'
    assert public.json()['content_status'] == 'adjusted' and unsafe not in public.text
    assert public.json()['piece_text_hash'] == detail['piece_text_hash']


@pytest.mark.parametrize('memo', [
    '連絡先は 202-555-0142。',
    '住所を晒してやる。私は悲しかった。',
    '私は相手を殺してやる。私は不安になった。',
    '友人は詐欺師だ。それで私は距離を置きたい。',
])
def test_unadjustable_source_has_no_model_or_draft_side_effect(image_quota_db, monkeypatch, memo):
    db = image_quota_db
    state = saved_source(db, monkeypatch, memo, tier='plus')
    monkeypatch.setattr(piece_model_source, 'application_piece_model_source', no_piece_provider)
    service = PiecePreviewService()
    authorization = 'Bearer ' + state['token']

    async def no_draft(_owner, _identifier):
        return None

    with pytest.raises(PieceContractError, match='^PIECE_SAFETY_UNAVAILABLE$'):
        asyncio.run(service.prepare_original(authorization, state['request']))
    with pytest.raises(PieceContractError, match='^PIECE_SAFETY_UNAVAILABLE$'):
        asyncio.run(service.issue_original(authorization, state['request'], idempotency_key='blocked-adjusted',
            ttl_seconds=600, renderer_version='piece.rn_bitmap_renderer.ios.v2',
            expected_subscription_tier='plus', rpc=no_piece_provider, load_record=no_draft))
    assert db.query('SELECT id FROM public.piece_records WHERE owner_user_id=$1', [state['owner']])['rows'] == []


def test_forged_complete_artifact_does_not_pass_adjusted_original_review(image_quota_db, monkeypatch):
    db = image_quota_db
    state = saved_source(db, monkeypatch, 'あいつは最低。あの言い方に腹が立った。')
    monkeypatch.setattr(piece_model_source, 'application_piece_model_source', no_piece_provider)
    prepared = asyncio.run(PiecePreviewService().prepare_original('Bearer ' + state['token'], state['request']))
    assert asyncio.run(review_prepared_original(prepared)) == 'transformed'
    value = prepared.artifact_payload()
    original_hash = value['piece_text_hash']
    value['piece_text'] = 'あの言い方には腹が立たなかった。'
    value['piece_text_hash'] = sha256(value['piece_text'].encode()).hexdigest()
    value['content_payload']['body_blocks'] = [value['piece_text']]
    value['content_payload_hash'] = canonical_sha256_hex(value['content_payload'])
    assert value['piece_text_hash'] != original_hash
    fabricated = replace(prepared, _artifact_json=canonical_json_bytes(value))
    assert asyncio.run(review_prepared_original(fabricated)) == 'ineligible'


def test_adjusted_preview_remains_available_when_image_fit_cannot_retain_its_body():
    fixture = PreviewFixture(tier='plus', record={
        'memo': 'あいつは最低。あの言い方に腹が立った。',
    })
    fixture.request['requested_format'] = None
    original = fixture.original()
    assert original['safety_state'] == 'adjusted'
    fit = fixture.fit_request(original, len(original['piece_text']) - 1)
    with pytest.raises(PieceContractError, match='^PIECE_FORMAT_NOT_ELIGIBLE$'):
        fixture.issue(FIT_KEY, fit)
    assert fixture.original() == dict(original, idempotency_replayed=True)
    assert not fixture.model_calls and len(fixture.writes) == 1


@pytest.mark.parametrize('kind', ['deep-insight', 'refined-prior', 'corrected-explanation', 'unrecognized'])
def test_non_original_source_preflight_never_returns_an_adjusted_original(monkeypatch, kind):
    original = PieceSourceSnapshot('owner', 'input', 'version', '今日は早めに休みたい。')
    unsafe_text = '東京都新宿区西新宿99丁目99番99号で不安になった。'
    safe_answer = SimpleNamespace(answer_text_private='今朝は安心した。')
    unsafe_answer = SimpleNamespace(answer_text_private=unsafe_text)
    if kind == 'deep-insight':
        source = PieceDeepInsightSourceSnapshot(original, 'question', unsafe_text, '', '')
    elif kind == 'refined-prior':
        source = PieceRefinedSourceSnapshot(original, safe_answer, 'owner', '', '', '', '', True, 'ADD',
                                            prior_revisions=((unsafe_answer, (0, 3)),))
    elif kind == 'corrected-explanation':
        correction = SimpleNamespace(explanation=unsafe_text, target_text='安心した。')
        source = PieceCorrectedSourceSnapshot(original, correction, '', '', '', True, (), None, 'REVISE', '')
    else:
        source = object()
    handoff = object()
    monkeypatch.setattr(preview_service, '_project_handoff_source', lambda resolved: source)
    with pytest.raises(PieceContractError, match='^PIECE_SAFETY_UNAVAILABLE$'):
        preview_service._adjusted_original(handoff, {'requested_format': None})


def test_eius_response_target_never_becomes_piece_source(monkeypatch):
    # The target is a locator from Emlis. Only the user's explanation is eligible.
    original = PieceSourceSnapshot('owner', 'input', 'version', '今日は早めに休みたい。')
    correction = SimpleNamespace(explanation='少し疲れていた。', target_text='東京都新宿区西新宿99丁目99番99号')
    source = PieceCorrectedSourceSnapshot(original, correction, '', '', '', True, (), None, 'REVISE', '')
    monkeypatch.setattr(preview_service, '_project_handoff_source', lambda resolved: source)
    assert preview_service._source_texts(source) == (original.original_text, correction.explanation)
    assert preview_service._adjusted_original(object(), {'requested_format': None}) is None
