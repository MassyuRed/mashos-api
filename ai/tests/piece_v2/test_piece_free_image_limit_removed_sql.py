"""Exercise Free image use across the former cap and a same-Piece retry."""
import pytest

from test_cmee_piece_request_saved_pipeline import _finish_saved_request, saved_piece_db
from test_piece_image_quota_sql import (
    client_for, corrected_db, effective_fence_db, history_piece_db, image_payload,
    image_quota_db, mixed_fence_db, natural_refined_db, piece_db, prepare, quota_rows,
    recovered_natural_db, refined_pipeline_db, revised_frame_db, save_definition_before_image_quota,
)
from test_piece_saved_appearance import migrate


@pytest.fixture(scope='module')
def unlimited_image_db(image_quota_db):
    migrate(image_quota_db, '20261206022026_piece_remove_free_image_limit.sql')
    return image_quota_db


@pytest.mark.parametrize('defer_image_quota', [False, True])
def test_free_can_export_after_five_and_retry_without_another_receipt(
        unlimited_image_db, monkeypatch, defer_image_quota):
    db = unlimited_image_db
    state = prepare(db, monkeypatch)
    owner = state['owner']
    assert 'code' not in db.query('''INSERT INTO public.piece_quota_consumptions
            (owner_user_id,piece_id,month_key,subscription_tier_at_consumption,save_idempotency_key_hash,reason)
        SELECT $1,gen_random_uuid(),to_char(now() AT TIME ZONE 'Asia/Tokyo','YYYY-MM'),'free',
               lpad(i::text,64,'0'),'first_image_use' FROM generate_series(1,5) i''', [owner])
    assert len(quota_rows(db, owner)) == 5

    saved = _finish_saved_request(db, monkeypatch, state, defer_image_quota=defer_image_quota)
    artifact = saved['persisted_row']
    client = client_for(db, monkeypatch, owner)
    image_path = f"/emotion/piece/{artifact['id']}/image-use"
    payload = image_payload(artifact)
    assert client.post(image_path, json=payload, headers={'Authorization': 'Bearer other'}).status_code == 404

    first_image = client.post(image_path, json=payload)
    assert first_image.status_code == 200, first_image.text
    receipt = first_image.json()
    assert receipt['piece_id'] == artifact['id']
    assert receipt['idempotency_replayed'] is not defer_image_quota
    if not defer_image_quota:
        assert receipt['consumption_id'] == saved['save']['consumption_id']
    again = client.post(image_path, json=payload)
    assert again.status_code == 200 and again.json() == receipt | {'idempotency_replayed': True}
    assert len(quota_rows(db, owner)) == 6

    signature = 'public.piece_append_quota_consumption_v2(uuid,uuid,text,timestamptz,text,text)'
    for role in ('anon', 'authenticated', 'service_role'):
        assert db.query("SELECT has_function_privilege($1,$2,'EXECUTE') AS allowed",
                        [role, signature])['rows'] == [{'allowed': False}]
