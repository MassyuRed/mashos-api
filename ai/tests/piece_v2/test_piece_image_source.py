"""The image editor reads only the author's text, without creating a publication."""

import httpx
import pytest

from test_piece_redacted_copy_sql import (
    _client, _saved, copy_db, consent, ACTION, TIERS, corrected_db, effective_fence_db,
    history_piece_db, image_quota_db, mixed_fence_db, natural_refined_db, piece_db,
    recovered_natural_db, refined_pipeline_db, revised_frame_db, saved_piece_db,
    save_definition_before_image_quota, unlimited_image_db,
)
from test_piece_selected_texts_sql import (
    selected_answer_db, selected_reason_db, selected_db, prepare, ANSWERS, NOTE, read,
)

BASE = '/emotion/piece'
IMAGE = BASE + '/image-source'


def editing(ref):
    return dict(source_ref=ref, requested_format=None,
                visual_selection=dict(theme_id=None, aspect_ratio=None, branding_mode=None))


def no_inference(*args, **kwargs):
    pytest.fail('private image requested a model or publication check')


@pytest.mark.parametrize('tier', TIERS)
@pytest.mark.parametrize('memo', [
    '親友は元交際相手に写真を無断でネットに載せられたそうだ。消してほしいって何度も言うの、どんなにしんどいだろう。',
    '帰りに三角晴代さんと会えた\n\nまた話したい！', 'だるい', '夕方の海は青かった。' * 49,
])
def test_owner_image_source(copy_db, monkeypatch, consent, tier, memo):
    state = _saved(copy_db, monkeypatch, tier, memo, ACTION)
    consent(state['owner'])
    client = _client(copy_db, state, monkeypatch)
    monkeypatch.setattr('piece_v2_inspection.inspect_copy', no_inference)
    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_inference)
    ref = state['request']['source_ref']
    source = client.get(BASE + '/source-ref/' + ref['source_input_id'])
    assert source.status_code == 200 and source.json() == ref
    payload = editing(ref)
    response = client.post(IMAGE, json=payload)
    assert response.status_code == 200, response.text
    assert response.json() == {'piece_text': memo}
    assert 'no-store' in response.headers['cache-control']
    for invalid in (dict(payload, owner='other'), dict(payload, body='injected'),
                    dict(payload, redaction={}), dict(payload, requested_format='quote')):
        assert client.post(IMAGE, json=invalid).status_code == 400
    changed = dict(ref, source_input_bundle_commitment='sha256:' + '1' * 64)
    assert client.post(IMAGE, json=editing(changed)).status_code == 409
    result = client.post(IMAGE, json=payload, headers={'Authorization': 'Bearer other'})
    assert result.status_code != 200 and memo not in result.text
    assert not copy_db.query('SELECT id FROM public.piece_records WHERE owner_user_id=$1',
                             [state['owner']])['rows']


@pytest.mark.parametrize('answer,note', [(True, True), (True, False), (False, True), (False, False)])
def test_only_explicitly_selected_material(selected_db, monkeypatch, consent, answer, note):
    state = prepare(selected_db, monkeypatch, [answer], note)
    owner, parent = state['owner'], state['source_id']
    consent(owner)
    client = _client(selected_db, state, monkeypatch)

    async def fetch(name, args, **kwargs):
        assert name == 'piece_selected_texts_binding'
        assert args['p_owner'] == owner and args['p_saved_input'] == parent
        return httpx.Response(200, json=read(selected_db, state, args['p_expected_commitment']))

    monkeypatch.setattr('supabase_client.sb_post_rpc', fetch)
    ref = client.get(BASE + '/source-ref/' + parent + '?selected_texts=1')
    assert ref.status_code == 200, ref.text
    result = client.post(IMAGE, json=editing(ref.json()))
    expected = [state['original']['memo']]
    if answer:
        expected.append(ANSWERS[0])
    if note:
        expected.append(NOTE)
    assert result.json() == {'piece_text': '\n'.join(expected)}


def test_composed_server_has_no_publication_routes_even_with_legacy_flags(monkeypatch):
    from app import create_application
    from piece_v2_runtime_control import piece_feature_flags_for_app
    from fastapi.testclient import TestClient
    monkeypatch.setenv('PIECE_V2_PUBLICATION_ENABLED', 'true')
    monkeypatch.setenv('PIECE_V2_PUBLICATION_READY', 'true')
    app = create_application(piece_preview_configuration=dict(
        preview_requested=True, preview_ready=True, owner_read_requested=True, owner_read_ready=True,
        save_requested=True, save_ready=True, preview_runtime=dict(
            ttl_seconds=600, renderer_version='piece.rn_bitmap_renderer.ios.v1')))
    paths = {getattr(r, "path", "") for r in app.routes}
    assert IMAGE in paths and '/nexus/emotion-log' in paths
    assert not any(path.startswith('/nexus/pieces') for path in paths)
    assert '/nexus/history/resonances' not in paths
    assert BASE + '/{piece_id}/visibility' not in paths
    assert not any(v for k, v in piece_feature_flags_for_app(app).items() if 'public' in k or 'visibility' in k)
    client = TestClient(app)
    assert client.post(IMAGE, json={}).status_code == 401
    for path in ('/save', '/preview'):
        assert client.post(BASE + path, json={}).status_code in (401, 410)


def test_available_history_returns_only_owner_boolean(monkeypatch):
    from uuid import uuid4
    from fastapi.testclient import TestClient
    from piece_v2_runtime_control import create_piece_preview_application
    owner = str(uuid4())
    app = create_piece_preview_application(owner_read_requested=True, owner_read_ready=True)
    client = TestClient(app, headers={'Authorization': 'Bearer fixture'})
    rows = []

    async def identify(_):
        return owner

    async def saved(params):
        assert params == {'select': 'owner_user_id,lifecycle_status,visibility_scope',
                          'owner_user_id': 'eq.' + owner, 'lifecycle_status': 'eq.saved',
                          'visibility_scope': 'eq.private', 'limit': '1'}
        return rows

    monkeypatch.setattr('api_piece_v2._verify_bearer', identify)
    monkeypatch.setattr('piece_v2_owner_service.load_saved_records', saved)
    url = BASE + '/history?availability=1'
    assert client.get(url).json() == {'has_saved_images': False}
    rows.append(dict(owner_user_id=owner, lifecycle_status='saved', visibility_scope='private'))
    assert client.get(url).json() == {'has_saved_images': True}
    rows[0]['owner_user_id'] = str(uuid4())
    assert client.get(url).status_code == 503
    assert client.get(url + '&limit=1').status_code == 400
