"""Same saved text, publication time and quota through independent image edits."""
from pathlib import Path
import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

import api_piece_v2 as api
import piece_v2_owner_service as owner_service
import supabase_client
from piece_v2_contract import canonical_sha256_hex
from piece_v2_runtime_control import create_piece_preview_application
from test_cmee_piece_request_saved_pipeline import (
    _finish_saved_request, _prepare_saved_request, _run_saved_request, saved_piece_db,
)


RENDERER = 'piece.rn_bitmap_renderer.ios.v2'
RPC = 'piece_set_saved_appearance_v2'


def migrate(db, name):
    path = Path(__file__).parents[3] / 'supabase/migrations' / name
    db.proc.stdin.write(json.dumps(dict(sql=path.read_text(), script=True)) + '\n')
    db.proc.stdin.flush()
    result = json.loads(db.proc.stdout.readline())
    assert 'code' not in result, (name, result)


@pytest.fixture(scope='module')
def db(saved_piece_db):
    migrate(saved_piece_db, '20261104002458_piece_v2_export_receipt.sql')
    migrate(saved_piece_db, '20261121095000_piece_v2_public_feed.sql')
    migrate(saved_piece_db, '20261201042411_piece_saved_appearance.sql')
    migrate(saved_piece_db, '20261201085812_piece_v2_plus_image_editor.sql')
    migrate(saved_piece_db, '20261202213723_piece_v2_tall_free_image.sql')
    assert 'code' not in saved_piece_db.query('''
        CREATE TABLE IF NOT EXISTS public.myprofile_links
        (viewer_user_id uuid, owner_user_id uuid)''')
    assert 'code' not in saved_piece_db.query('ALTER TABLE public.emotions ADD COLUMN IF NOT EXISTS is_secret boolean DEFAULT false')
    return saved_piece_db


def test_tall_free_recipe_reaches_preview_replay_save_and_owner_read(db, monkeypatch):
    stamp = db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp']
    record = dict(id='tall-free', created_at=stamp, memo='余裕がある日は、ゆっくり本を読みたいです。',
                  memo_action='', category=['生活'], emotions=['平穏'],
                  emotion_details=[dict(type='平穏', strength='medium')])
    state = _prepare_saved_request(db, monkeypatch, record, tier='free')
    saved = _finish_saved_request(db, monkeypatch, state, fixed_image_format=True)
    assert saved['detail']['visual_recipe']['aspect_ratio'] == '9:16'
    assert saved['detail']['visual_recipe']['branding']['branding_mode'] == 'required_small'


@pytest.mark.parametrize(('publish_first', 'plus_editor'), [(False, False), (True, False), (False, True)])
def test_appearance_edit_and_post_commute_on_same_saved_artifact(db, monkeypatch, publish_first, plus_editor):
    stamp = db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp']
    record = dict(id='saved-appearance', created_at=stamp, memo='余裕がある日は、ゆっくり本を読みたいです。',
                  memo_action='', category=['生活'], emotions=['平穏'],
                  emotion_details=[dict(type='平穏', strength='medium')])
    saved = _run_saved_request(db, monkeypatch, record, tier='plus')
    original = saved['persisted_row']
    piece_id, owner = original['id'], original['owner_user_id']
    other = str(uuid4())
    headers = {'Authorization': 'Bearer owner', 'X-Piece-Renderer': RENDERER,
               'X-Piece-Palette': '7', 'X-Piece-Decoration-Palette': '8', 'X-Piece-Color-Palette': '9',
               'X-Piece-Layout-Edit': '10', 'X-Piece-Publication': '1'}
    if plus_editor:
        headers['X-Piece-Plus-Editor'] = '11'
    path = f'/emotion/piece/{piece_id}'
    app = create_piece_preview_application(preview_requested=True, preview_ready=True,
        preview_runtime={'ttl_seconds': 600, 'renderer_version': RENDERER},
        save_requested=True, save_ready=True, owner_read_requested=True, owner_read_ready=True,
        export_requested=True, export_ready=True, export_receipt_ready=True,
        public_read_requested=True, public_read_ready=True,
        public_write_requested=True, public_write_ready=True,
        visibility_toggle_requested=True, visibility_toggle_ready=True)

    def row():
        return db.query('SELECT to_jsonb(p) AS value FROM public.piece_records p WHERE id=$1',
                        [piece_id])['rows'][0]['value']

    def read_feed():
        result = db.query("SELECT public.piece_read_public_feed_v2($1,$1,false,'latest',20) AS value",
                          [owner], 'service_role', error_message=True)
        assert 'code' not in result, result
        return result['rows'][0]['value']

    async def verify(auth):
        return owner if auth == 'Bearer owner' else other

    async def load(params):
        user = params['owner_user_id'][3:]
        if 'id' in params:
            assert params['id'] == 'eq.' + piece_id
            selected = db.query('SELECT to_jsonb(r) AS row FROM public.piece_records r WHERE owner_user_id=$1 AND id=$2',
                               [user, piece_id], 'service_role')['rows']
        else:
            assert params['lifecycle_status'] == 'eq.saved' and params['order'] == 'saved_at.desc,id.desc'
            posted_only = params.get('visibility_scope') == 'eq.public'
            selected = db.query('''SELECT to_jsonb(r) AS row FROM public.piece_records r
                    WHERE owner_user_id=$1 AND lifecycle_status='saved' AND (NOT $2 OR visibility_scope='public')
                    ORDER BY saved_at DESC,id DESC LIMIT $3''',
                    [user, posted_only, int(params['limit'])], 'service_role')['rows']
        return [{key: item['row'][key] for key in params['select'].split(',')} for item in selected]

    def sql_rpc(name, args, role='service_role'):
        params = [json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
                  for value in args.values()]
        named = ','.join(f'{key} => ${position}' for position, key in enumerate(args, 1))
        return db.query(f'SELECT public.{name}({named}) AS value', params, role, error_message=True)

    calls = []

    async def rpc(name, args, *, timeout):
        calls.append((name, args))
        result = sql_rpc(name, args)
        return httpx.Response(400, json=result) if 'code' in result else httpx.Response(200, json=result['rows'][0]['value'])

    async def get(table, *, params, timeout):
        assert table == '/rest/v1/piece_records'
        return httpx.Response(200, json=await load(params))

    monkeypatch.setattr(api, '_verify_bearer', verify)
    monkeypatch.setattr(owner_service, 'load_saved_records', load)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', rpc)
    monkeypatch.setattr(supabase_client, 'sb_get', get)
    client = TestClient(app, headers=headers)

    def publish(version):
        result = client.patch(path + '/visibility', json={'expected_row_version': version, 'visibility_scope': 'public'})
        assert result.status_code == 200, result.text
        return result.json()['row_version']

    def history_ids(query=''):
        response = client.get('/emotion/piece/history' + query)
        assert response.status_code == 200, response.text
        return [item['piece_id'] for item in response.json()['items']]

    assert history_ids() == [piece_id] and history_ids('?posted_only=1') == []
    version = publish(original['row_version']) if publish_first else original['row_version']
    before = row()
    feed_before = read_feed()
    caps = client.get(path + '/appearance')
    assert caps.status_code == 200, caps.text
    assert caps.json()['row_version'] == version and caps.json()['piece_id'] == piece_id
    assert 'quiet_night' in caps.json()['plan_capabilities']['theme_ids']
    assert read_feed() == feed_before
    selected = dict(theme_id='quiet_night', aspect_ratio='4:5', branding_mode='off')
    if plus_editor:
        plan = caps.json()['plan_capabilities']
        assert plan['font_style_ids'] == ['system_readable', 'serif_readable']
        assert plan['background_styles'] == ['solid', 'dot_pattern', 'stripe_pattern', 'floral_pattern']
        assert plan['text_alignments'] == ['left', 'center', 'right']
        assert plan['text_sizes'] == ['small_expanded', 'standard', 'large_expanded']
        selected.update(theme_id='warm_coral', background_style='floral_pattern',
                        font_style_id='serif_readable', text_alignment='right', text_size='large_expanded')
    edit = {'expected_row_version': version, 'visual_selection': selected}
    assert client.patch(path + '/appearance', json=edit, headers={'Authorization': 'Bearer other'}).status_code == 404
    assert client.patch(path + '/appearance', json={**edit, 'piece_text': 'tamper'}).status_code == 400
    if plus_editor:
        assert client.patch(path + '/appearance', json=edit, headers={'X-Piece-Plus-Editor': '10'}).status_code == 422
        assert client.patch(path + '/appearance', json={**edit, 'visual_selection': {
            **selected, 'text_color': '#FFFFFF'}}).status_code == 422
    else:
        assert client.patch(path + '/appearance', json={**edit, 'visual_selection': {
            **selected, 'font_style_id': 'serif_readable'}}).status_code == 422
    response = client.patch(path + '/appearance', json=edit)
    assert response.status_code == 200, response.text
    after = row()
    if plus_editor:
        assert after['visual_recipe']['theme']['background_style'] == 'floral_pattern'
        assert after['visual_recipe']['font_style']['text_alignment'] == 'right'
        assert after['visual_recipe']['font_style']['text_size'] == 'large_expanded'
        assert client.get(path, headers={'X-Piece-Plus-Editor': '10'}).status_code == 404
    assert {key for key in after if before[key] != after[key]} == {'save_visual_recipe_hash', 'visual_recipe', 'visual_recipe_hash', 'row_version'}
    assert after['save_visual_recipe_hash'] == original['visual_recipe_hash']
    assert after['row_version'] == version + 1
    assert response.json() == {'piece_id': piece_id, 'row_version': version + 1,
                               'visual_recipe_hash': canonical_sha256_hex(after['visual_recipe'])}
    assert read_feed() == feed_before
    rpc_args = next(args for name, args in calls if name == RPC)
    for role in ('anon', 'authenticated'):
        assert sql_rpc(RPC, rpc_args, role)['code'] == '42501'
    sql_tier_race = sql_rpc(RPC, {**rpc_args, 'p_expected_row_version': after['row_version'],
        'p_expected_visual_recipe_hash': after['visual_recipe_hash'], 'p_expected_subscription_tier': 'free'})
    assert sql_tier_race['message'] == 'PIECE_CONFLICT'
    assert client.patch(path + '/appearance', json=edit).status_code == 409
    identical = client.patch(path + '/appearance', json={**edit, 'expected_row_version': version + 1})
    assert identical.json() == response.json() and row() == after

    final_version = version + 1 if publish_first else publish(version + 1)
    assert history_ids('?posted_only=1') == [piece_id]
    exported = client.get(path + '/export').json()
    assert exported['row_version'] == final_version and exported['visibility_scope'] == 'public'
    for key in ('piece_text', 'piece_text_hash', 'content_payload_hash', 'saved_at', 'renderer_version'):
        assert exported[key] == original[key]
    assert exported['visual_recipe_hash'] == after['visual_recipe_hash']
    assert read_feed()[0]['body'] == original['piece_text']
    receipt = {'p_owner_user_id': owner, 'p_piece_id': piece_id, 'p_expected_row_version': final_version,
        'p_idempotency_key_hash': 'a'*64, 'p_request_identity_hash': 'b'*64, 'p_piece_text_hash': original['piece_text_hash'],
        'p_visual_recipe_hash': original['visual_recipe_hash'], 'p_asset_sha256': 'c'*64,
        'p_renderer_version': RENDERER, 'p_output_profile': 'png_1080x1350_srgb_v1'}
    assert sql_rpc('piece_record_export_receipt_v2', receipt)['message'] == 'PIECE_CONFLICT'
    assert 'code' not in sql_rpc('piece_record_export_receipt_v2',
        {**receipt, 'p_visual_recipe_hash': exported['visual_recipe_hash']})

    saved_request = {'expected_preview_revision': original['preview_revision'], 'preview_id': piece_id,
        **{key: original[key] for key in ('piece_text_hash', 'content_payload_hash', 'visual_recipe_hash')}}
    replay = client.post('/emotion/piece/save', json=saved_request, headers={'Idempotency-Key': 'ar04-save'})
    assert replay.status_code == 200 and replay.json()['idempotency_replayed'] is True
    assert replay.json()['piece_id'] == piece_id and replay.json()['row_version'] == final_version
    changed_save = client.post('/emotion/piece/save', json={**saved_request, 'visual_recipe_hash': after['visual_recipe_hash']},
        headers={'Idempotency-Key': 'ar04-save'})
    assert changed_save.json() == {'code': 'PIECE_HASH_MISMATCH'}
    assert db.query('SELECT count(*)::int AS n FROM public.piece_quota_consumptions WHERE owner_user_id=$1',
                    [owner])['rows'][0]['n'] == 1

    withdrawn = client.patch(path + '/visibility', json={'expected_row_version': final_version,
                                                         'visibility_scope': 'private'})
    assert withdrawn.status_code == 200, withdrawn.text
    assert history_ids('?posted_only=1') == [] and history_ids() == [piece_id]
    assert client.get(path + '/export').json()['visual_recipe_hash'] == exported['visual_recipe_hash']
