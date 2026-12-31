"""Run deferred saves and charged images against the isolated Piece SQL owners."""
import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

import api_piece_v2
import supabase_client
from piece_v2_contract import PieceContractError
from piece_v2_runtime_control import create_piece_preview_application
from test_b05_saved_original_history_sql import (
    corrected_db, effective_fence_db, history_piece_db, mixed_fence_db,
    natural_refined_db, piece_db, recovered_natural_db, refined_pipeline_db, revised_frame_db,
)
from test_cmee_piece_request_saved_pipeline import (
    _finish_saved_request, _prepare_saved_request, saved_piece_db,
)
from test_piece_saved_appearance import RENDERER, migrate


MIGRATION = '20261201045833_piece_image_quota.sql'


@pytest.fixture(scope='module')
def save_definition_before_image_quota(history_piece_db):
    db = history_piece_db
    migrate(db, '20261121095000_piece_v2_public_feed.sql')
    migrate(db, '20261201042411_piece_saved_appearance.sql')
    return db.query("SELECT pg_get_functiondef('public.piece_save_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean)'::regprocedure) AS def")['rows'][0]['def']


@pytest.fixture(scope='module')
def image_quota_db(history_piece_db, save_definition_before_image_quota):
    db = history_piece_db
    migrate(db, MIGRATION)
    return db


def test_migration_retains_the_current_source_fences_and_closes_internal_rpcs(image_quota_db, save_definition_before_image_quota):
    db, before = image_quota_db, save_definition_before_image_quota
    after = db.query("SELECT pg_get_functiondef('public.piece_save_with_image_quota_v2(uuid,uuid,bigint,text,text,text,text,text,text,jsonb,boolean,boolean)'::regprocedure) AS def")['rows'][0]['def']
    full_guard = before[before.index('IF p_replay_only THEN'):before.index('save_limit :=')]
    late_guard = before[before.index('IF r.expires_at <= at_time'):before.index('-- Another preview')]
    assert full_guard in after and late_guard in after
    permissions = db.query('''SELECT proname, has_function_privilege('authenticated',oid,'EXECUTE') AS user_execute,
                                    has_function_privilege('service_role',oid,'EXECUTE') AS service_execute
          FROM pg_proc WHERE proname IN ('piece_save_v2','piece_save_with_image_quota_v2',
              'piece_record_image_use_v2','piece_lock_quota_month_v2','piece_append_quota_consumption_v2')''')['rows']
    assert len(permissions) == 5
    assert not any(row['user_execute'] for row in permissions)
    assert {row['proname'] for row in permissions if row['service_execute']} == {
        'piece_save_v2', 'piece_save_with_image_quota_v2', 'piece_record_image_use_v2',
    }


def prepare(db, monkeypatch, memo='余裕がある日は、ゆっくり本を読みたいです。'):
    stamp = db.query("SELECT (now()-interval '5 seconds')::text AS stamp")['rows'][0]['stamp']
    record = {'id': 'image-quota', 'created_at': stamp, 'memo': memo,
              'memo_action': '', 'category': ['生活'], 'emotions': ['平穏'],
              'emotion_details': [{'type': '平穏', 'strength': 'medium'}]}
    return _prepare_saved_request(db, monkeypatch, record, tier='free')


def client_for(db, monkeypatch, owner):
    other = str(uuid4())

    async def verify(authorization):
        return owner if authorization == 'Bearer owner' else other

    async def get(path, *, params, timeout):
        if path != '/rest/v1/piece_records':
            raise AssertionError(path)
        rows = db.query('SELECT to_jsonb(r) AS row FROM public.piece_records r WHERE owner_user_id=$1 AND id=$2',
                        [params['owner_user_id'][3:], params['id'][3:]], 'service_role')['rows']
        visible = [{key: entry['row'][key] for key in params['select'].split(',')} for entry in rows]
        return httpx.Response(200, json=visible)

    async def post_rpc(name, args, *, timeout):
        assert name in {'piece_record_image_use_v2', 'piece_save_v2', 'piece_save_with_image_quota_v2',
                        'piece_read_quota_v2',
                        'piece_set_visibility_v2', 'piece_delete_v2'}
        named = ','.join(f'{key} => ${i}' for i, key in enumerate(args, 1))
        params = [json.dumps(value) if isinstance(value, dict) else value for value in args.values()]
        result = db.query(f'SELECT public.{name}({named}) AS value', params, 'service_role', error_message=True)
        if 'code' in result:
            return httpx.Response(400, json=result)
        return httpx.Response(200, json=result['rows'][0]['value'])

    monkeypatch.setattr(api_piece_v2, '_verify_bearer', verify)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', post_rpc)
    monkeypatch.setattr(supabase_client, 'sb_get', get)
    app = create_piece_preview_application(preview_requested=True, preview_ready=True,
        preview_runtime={'ttl_seconds': 600, 'renderer_version': RENDERER},
        save_requested=True, save_ready=True, owner_read_requested=True, owner_read_ready=True,
        export_requested=True, export_ready=True, public_read_requested=True, public_read_ready=True,
        public_write_requested=True, public_write_ready=True,
        visibility_toggle_requested=True, visibility_toggle_ready=True,
        owner_delete_requested=True, owner_delete_ready=True)
    return TestClient(app, headers={'Authorization': 'Bearer owner', 'X-Piece-Publication': '1',
                                    'X-Piece-Renderer': RENDERER})


def image_payload(artifact):
    return dict(expected_row_version=artifact['row_version'], piece_text_hash=artifact['piece_text_hash'],
                visual_recipe_hash=artifact['visual_recipe_hash'])


def quota_rows(db, owner):
    return db.query('SELECT piece_id,reason,consumption_id FROM public.piece_quota_consumptions WHERE owner_user_id=$1',
                    [owner])['rows']


@pytest.mark.parametrize('memo', [
    '三角晴代と明日どこ行こ。', '三角晴代と何しよっかな。', '父が明日から入院らしい', '弟の再手術が決まった',
    '玲奈に靴の紐を結んでもらった', '帰り道でサトシが温かいお茶をくれた',
    '亜紀の傘を借りたままだった', '涼が洗濯物を畳んでくれた',
])
def test_older_private_piece_stays_readable_but_cannot_be_released(image_quota_db, monkeypatch, memo):
    db = image_quota_db
    # Reproduce a save made before the disclosure check was introduced.
    with monkeypatch.context() as previous:
        previous.setattr('piece_v2_submitted_note.private_piece_disclosure', lambda text: False)
        state = prepare(db, previous, memo)
        result = _finish_saved_request(db, previous, state, defer_image_quota=True, expected_piece_author_calls=0)
    row = result['persisted_row']
    assert row['safety_state'] == 'ready' and row['visibility_scope'] == 'private'
    client = client_for(db, monkeypatch, state['owner'])
    path = f"/emotion/piece/{row['id']}"
    assert client.get(path).json()['piece_text'] == memo
    version = {'expected_row_version': row['row_version']}
    for response in (
        client.get(path + '/export'),
        client.post(path + '/image-use', json=image_payload(row)),
        client.patch(path + '/visibility', json=version | {'visibility_scope': 'public'}),
    ):
        assert response.status_code == 422
        assert response.json() == {'code': 'PIECE_PUBLICATION_NOT_ALLOWED'}
    assert quota_rows(db, state['owner']) == []
    assert client.get(path + '/export', headers={'Authorization': 'Bearer other'}).status_code == 404
    kept = client.patch(path + '/visibility', json=version | {'visibility_scope': 'private'})
    assert kept.status_code == 200 and kept.json()['row_version'] == row['row_version']
    assert client.get(path).json()['piece_text'] == memo


@pytest.mark.parametrize('post_first', [False, True])
def test_image_and_post_both_orders_charge_once_and_preserve_current_artifact(image_quota_db, monkeypatch, post_first):
    db = image_quota_db
    state = prepare(db, monkeypatch)
    persisted = _finish_saved_request(db, monkeypatch, state, defer_image_quota=True)
    artifact, owner, save = persisted['persisted_row'], state['owner'], persisted['save']
    pid = artifact['id']
    assert save['consumption_id'] is None and quota_rows(db, owner) == []
    path = f'/emotion/piece/{pid}'
    client = client_for(db, monkeypatch, owner)

    def post():
        response = client.patch(path + '/visibility', json={
            'expected_row_version': artifact['row_version'], 'visibility_scope': 'public',
        })
        assert response.status_code == 200, response.text
        artifact.update(response.json())

    def read_row():
        return db.query('SELECT to_jsonb(p) AS row FROM public.piece_records p WHERE id=$1', [pid])['rows'][0]['row']

    if post_first:
        post()
        assert quota_rows(db, owner) == []

    payload = image_payload(artifact)
    assert client.get(path + '/export').status_code == 200
    assert quota_rows(db, owner) == []
    assert client.post(path + '/image-use', json=payload, headers={'Authorization': 'Bearer other'}).status_code == 404
    assert client.post(path + '/image-use', json=payload | {'expected_row_version': 999}).json() == {'code': 'PIECE_CONFLICT'}
    assert client.post(path + '/image-use', json=payload | {'visual_recipe_hash': 'f' * 64}).json() == {'code': 'PIECE_HASH_MISMATCH'}
    assert client.post(path + '/image-use', json=payload | {'owner_user_id': owner}).status_code == 400
    assert quota_rows(db, owner) == []

    before = read_row()
    first = client.post(path + '/image-use', json=payload)
    assert first.status_code == 200, first.text
    receipt = first.json()
    assert receipt['piece_id'] == pid and receipt['idempotency_replayed'] is False
    assert read_row() == before
    assert quota_rows(db, owner) == [dict(piece_id=pid, consumption_id=receipt['consumption_id'], reason='first_image_use')]
    if not post_first:
        post()

    replay = client.post(path + '/image-use', json=image_payload(artifact))
    assert replay.status_code == 200 and replay.json() == receipt | {'idempotency_replayed': True}
    preview = persisted['preview']
    saved_body = dict(preview_id=pid, expected_preview_revision=preview['preview_revision'],
                      **{key: preview[key] for key in ('piece_text_hash', 'content_payload_hash', 'visual_recipe_hash')})
    headers = {'Idempotency-Key': 'ar04-save'}
    saved_replay = client.post('/emotion/piece/save', headers=headers, json=saved_body | {'defer_image_quota': True})
    assert saved_replay.status_code == 200, saved_replay.text
    assert saved_replay.json() == save | {'row_version': artifact['row_version'], 'visibility_scope': 'public', 'idempotency_replayed': True}
    wrong_mode = client.post('/emotion/piece/save', headers=headers, json=saved_body)
    assert wrong_mode.status_code == 409 and wrong_mode.json() == {'code': 'PIECE_CONFLICT'}
    deleted = client.request('DELETE', path, headers={'Idempotency-Key': 'synthetic-delete'},
                             json={'expected_row_version': artifact['row_version']})
    assert deleted.status_code == 200, deleted.text
    assert client.post(path + '/image-use', json=image_payload(artifact)).status_code == 404
    assert len(quota_rows(db, owner)) == 1


@pytest.mark.parametrize('paid_tier', ['plus', 'premium'])
def test_exhausted_free_images_leave_posting_available_and_paid_images_unlimited(image_quota_db, monkeypatch, paid_tier):
    db = image_quota_db
    state = prepare(db, monkeypatch)
    old = _finish_saved_request(db, monkeypatch, state, preview_key='legacy-preview')
    owner = state['owner']
    assert 'code' not in db.query('''INSERT INTO public.piece_quota_consumptions
            (owner_user_id,piece_id,month_key,subscription_tier_at_consumption,save_idempotency_key_hash)
        SELECT $1,gen_random_uuid(),to_char(now() AT TIME ZONE 'Asia/Tokyo','YYYY-MM'),'free',
               lpad(i::text,64,'0') FROM generate_series(1,4) i''', [owner])
    deferred = _finish_saved_request(db, monkeypatch, state, defer_image_quota=True)
    artifact = deferred['persisted_row']
    client = client_for(db, monkeypatch, owner)
    quota_headers = {'X-Piece-Image-Quota': '1'}
    free_quota = client.get('/emotion/piece/quota', headers=quota_headers).json()
    assert (free_quota['save_limit'], free_quota['remaining_count'], free_quota['can_save']) == (5, 0, False)
    path = f"/emotion/piece/{artifact['id']}"
    posted = client.patch(path + '/visibility', json={
        'expected_row_version': artifact['row_version'], 'visibility_scope': 'public',
    })
    assert posted.status_code == 200, posted.text
    artifact.update(posted.json())
    response = client.post(path + '/image-use', json=image_payload(artifact))
    assert response.status_code == 409 and response.json() == {'code': 'PIECE_QUOTA_EXHAUSTED'}
    assert len(quota_rows(db, owner)) == 5

    legacy = old['persisted_row']
    existing = client.post(f"/emotion/piece/{legacy['id']}/image-use", json=image_payload(legacy))
    assert existing.status_code == 200 and existing.json() == dict(piece_id=legacy['id'],
        consumption_id=old['save']['consumption_id'], idempotency_replayed=True)
    assert len(quota_rows(db, owner)) == 5

    assert 'code' not in db.query('UPDATE public.profiles SET subscription_tier=$2 WHERE id=$1', [owner, paid_tier])
    assert 'code' not in db.query('''INSERT INTO public.piece_quota_consumptions
            (owner_user_id,piece_id,month_key,subscription_tier_at_consumption,save_idempotency_key_hash)
        SELECT $1,gen_random_uuid(),to_char(now() AT TIME ZONE 'Asia/Tokyo','YYYY-MM'),$2,
               lpad(i::text,64,'0') FROM generate_series(5,29) i''', [owner, paid_tier])
    read = client.get('/emotion/piece/quota', headers=quota_headers)
    assert read.status_code == 200 and read.json() == free_quota | dict(subscription_tier=paid_tier,
        save_limit=None, remaining_count=None, saved_count=30, can_save=True)
    legacy_read = client.get('/emotion/piece/quota').json()
    legacy_limit = 30 if paid_tier == 'plus' else None
    assert legacy_read['save_limit'] == legacy_limit and legacy_read['saved_count'] == 30
    image = client.post(path + '/image-use', json=image_payload(artifact))
    assert image.status_code == 200 and len(quota_rows(db, owner)) == 31


def test_free_quota_uses_japan_calendar_month(image_quota_db, monkeypatch):
    db = image_quota_db
    state = prepare(db, monkeypatch)
    owner = state['owner']
    assert 'code' not in db.query('''INSERT INTO public.piece_quota_consumptions
            (owner_user_id,piece_id,month_key,subscription_tier_at_consumption,consumed_at,save_idempotency_key_hash)
        SELECT $1,gen_random_uuid(),to_char(stamp AT TIME ZONE 'Asia/Tokyo','YYYY-MM'),'free',stamp,
               lpad(i::text,64,'0') FROM generate_series(1,5) i
        CROSS JOIN LATERAL (SELECT (date_trunc('month',now() AT TIME ZONE 'Asia/Tokyo') - interval '1 second')
                                    AT TIME ZONE 'Asia/Tokyo' AS stamp) month''', [owner])
    deferred = _finish_saved_request(db, monkeypatch, state, defer_image_quota=True)
    artifact = deferred['persisted_row']
    client = client_for(db, monkeypatch, owner)
    display = client.get('/emotion/piece/quota', headers={'X-Piece-Image-Quota': '1'}).json()
    assert (display['saved_count'], display['remaining_count']) == (0, 5)
    result = client.post(f"/emotion/piece/{artifact['id']}/image-use", json=image_payload(artifact))
    assert result.status_code == 200
    ledger = db.query('SELECT month_key FROM public.piece_quota_consumptions WHERE piece_id=$1', [artifact['id']])['rows']
    assert ledger == [{'month_key': display['month_key']}]


def test_same_deferred_key_cannot_save_two_previews(image_quota_db, monkeypatch):
    db = image_quota_db
    state = prepare(db, monkeypatch)
    first = _finish_saved_request(db, monkeypatch, state, defer_image_quota=True, preview_key='first')
    with pytest.raises(PieceContractError) as failure:
        _finish_saved_request(db, monkeypatch, state, defer_image_quota=True, preview_key='second')
    assert failure.value.code == 'PIECE_CONFLICT'
    rows = db.query('SELECT id,lifecycle_status FROM public.piece_records WHERE owner_user_id=$1', [state['owner']])['rows']
    assert {row['lifecycle_status'] for row in rows} == {'saved', 'preview_draft'}
    assert [row['id'] for row in rows if row['lifecycle_status'] == 'saved'] == [first['save']['piece_id']]
    assert quota_rows(db, state['owner']) == []
