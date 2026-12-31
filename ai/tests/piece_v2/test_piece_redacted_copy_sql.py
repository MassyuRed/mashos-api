"""Exercise the Piece copy API over isolated SQL and synthetic owner sessions."""
import asyncio
from copy import deepcopy
import hashlib
import json
from uuid import uuid4

import httpx
import pytest

import api_piece_v2
import piece_public_read_service
import piece_v2_source_adapter
import supabase_client
from piece_public_read_store import _validate_native_posts
from test_b05_diary_meeting import _saved
from test_b05_refined_source_fence_sql import rpc
from test_emlis_two_preparations import consent
from test_piece_free_image_limit_removed_sql import (
    client_for, corrected_db, effective_fence_db, history_piece_db, image_payload,
    image_quota_db, mixed_fence_db, natural_refined_db, piece_db, quota_rows,
    recovered_natural_db, refined_pipeline_db, revised_frame_db, saved_piece_db,
    save_definition_before_image_quota, unlimited_image_db,
)
from test_piece_saved_appearance import migrate

BASE = '/emotion/piece'
TIERS = ('free', 'plus', 'premium')
ACTION = '見本橋でミカさんに会った。'
MEMO = '朝ごはんの席で\nまどかのマグカップを見たら\n昨日の言い合いを思い出した\n私から謝ってみようかな'
SAFE = MEMO.replace('まどか', '妹')


@pytest.fixture(scope='module')
def copy_db(unlimited_image_db):
    db = unlimited_image_db
    migrate(db, '20261201085812_piece_v2_plus_image_editor.sql')
    migrate(db, '20261202213723_piece_v2_tall_free_image.sql')
    assert 'code' not in db.query('CREATE TABLE IF NOT EXISTS public.myprofile_links '
                                   '(viewer_user_id uuid, owner_user_id uuid)')
    assert 'code' not in db.query('ALTER TABLE public.emotions ADD COLUMN IF NOT EXISTS is_secret boolean DEFAULT false')
    return db


def _client(db, state, monkeypatch):
    owner, other = state['owner'], str(uuid4())
    client = client_for(db, monkeypatch, owner)
    client.headers.update({'X-Piece-Image-Quota': '2', 'X-Piece-Image-Policy': '2'})

    async def auth(header):
        return owner if header == 'Bearer owner' else other

    async def post_rpc(name, args, **_):
        result = rpc(db, name, args)
        if isinstance(result, dict) and 'code' in result:
            return httpx.Response(400, json=result)
        return httpx.Response(200, json=result)

    async def profiles(_):
        return {}

    monkeypatch.setattr(api_piece_v2, '_verify_bearer', auth)
    monkeypatch.setattr(piece_v2_source_adapter, '_require_user_id', auth)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', post_rpc)
    monkeypatch.setattr(piece_public_read_service, 'fetch_profiles_by_ids', profiles)
    return client


def _ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def _preview(client, body, key='piece-copy', *, other=False, replay=False):
    headers = {'Idempotency-Key': key}
    if other:
        headers['Authorization'] = 'Bearer other'
    return client.post(BASE + '/preview' + ('?replay_only=1' if replay else ''), headers=headers, json=body)


def _save(client, preview, key='copy-save'):
    request = dict(preview_id=preview['preview_id'], expected_preview_revision=preview['preview_revision'],
                   defer_image_quota=True, **{k: preview[k] for k in
                   ('piece_text_hash', 'content_payload_hash', 'visual_recipe_hash')})
    return client.post(BASE + '/save', headers={'Idempotency-Key': key}, json=request)


def _read(db, pid):
    return db.query('SELECT to_jsonb(r) AS row FROM public.piece_records r WHERE id=$1', [pid])['rows'][0]['row']


def _feed(db, viewer):
    result = db.query("SELECT public.piece_read_public_feed_v2($1,NULL,true,'latest',20) AS v",
                      [viewer], 'service_role', error_message=True)
    assert 'rows' in result, result
    rows = _validate_native_posts(result['rows'][0]['v'], viewer, 20, following_only=True)
    return asyncio.run(piece_public_read_service._project_native_posts(rows))


def _unchanged(db, state):
    assert db.query('SELECT public.emlis_parent_source(e) AS v FROM public.emotions e WHERE id=$1',
                    [state['source_id']])['rows'][0]['v'] == state['original']
    assert db.query('SELECT to_jsonb(t) AS row FROM public.emlis_input_threads t WHERE user_id=$1',
                    [state['owner']]) == state['emlis_before']
    assert db.query('SELECT to_jsonb(e) AS row FROM public.emlis_thread_events e WHERE thread_id=$1 ORDER BY seq',
                    [state['initial_dto']['thread_id']]) == state['events_before']


def _roundtrip(client, db, state, preview):
    owner, viewer = state['owner'], str(uuid4())
    assert 'code' not in db.query('INSERT INTO public.myprofile_links (viewer_user_id,owner_user_id) VALUES ($1,$2)',
                                  [viewer, owner])
    assert preview['visibility_scope'] == 'private'
    assert not quota_rows(db, owner)
    save = _ok(_save(client, preview))
    assert save['consumption_id'] is None and _ok(_save(client, preview))['idempotency_replayed']
    pid = save['piece_id']
    row = _read(db, pid)
    assert row['visibility_scope'] == 'private' and row['piece_text'] == preview['piece_text']
    path = BASE + '/' + pid
    assert _ok(client.get(path))['piece_text'] == row['piece_text']
    assert _ok(client.get(path + '/export'))['piece_text'] == row['piece_text']
    assert not quota_rows(db, owner)
    payload = image_payload(row)
    first = _ok(client.post(path + '/image-use', json=payload))
    assert not first['idempotency_replayed']
    assert _ok(client.post(path + '/image-use', json=payload)) == first | {'idempotency_replayed': True}
    assert not _feed(db, viewer)
    public = _ok(client.patch(path + '/visibility', json={
        'expected_row_version': row['row_version'], 'visibility_scope': 'public'}))
    assert public['visibility_scope'] == 'public'
    assert client.post(path + '/image-use', json=payload).status_code == 409
    assert client.get(path + '/export', headers={'Authorization': 'Bearer other'}).status_code == 404
    current = _read(db, pid)
    assert _ok(client.post(path + '/image-use', json=image_payload(current)))['idempotency_replayed']
    assert [item['body'] for item in _feed(db, viewer)] == [row['piece_text']]
    assert not _feed(db, str(uuid4()))
    assert len(quota_rows(db, owner)) == 1
    _unchanged(db, state)


def test_unmodified_api_roundtrip(copy_db, monkeypatch, consent):
    state = _saved(copy_db, monkeypatch, 'free', SAFE, ACTION)
    consent(state['owner'])
    client = _client(copy_db, state, monkeypatch)
    preview = _ok(_preview(client, state['request']))
    _roundtrip(client, copy_db, state, preview)


def _hash(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _range(text, phrase, replacement, *, after=0):
    i = text.index(phrase, after)
    return dict(start=len(text[:i].encode('utf-16-le')) // 2,
                end=len(text[:i+len(phrase)].encode('utf-16-le')) // 2, replacement=replacement)


def _copy(state, kind, text, ranges, row=None):
    body = deepcopy(state['request'])
    spec = dict(kind=kind, text_hash=_hash(text), ranges=ranges)
    if kind != 'memo':
        body.pop('source_ref')
        spec.update(id=row['id'], version=row['row_version' if kind == 'saved' else 'preview_revision'])
    body['redaction'] = spec
    return body


def _issue_copy(client, body, expected):
    preview = _ok(_preview(client, body))
    assert preview['content_payload']['body_blocks'] == preview['piece_text'].split('\n\n')
    assert preview['piece_text_hash'] == _hash(preview['piece_text'])
    assert preview['piece_text'] == expected
    assert preview['content_status'] == 'adjusted'
    assert ACTION not in json.dumps(preview, ensure_ascii=False)
    assert 'redaction' not in preview and 'source_lineage' not in preview
    assert _ok(_preview(client, body, replay=True)) == preview
    return preview


def _reject(result, allowed):
    assert result.status_code in allowed, result.text
    assert set(result.json()) == {'code'}


@pytest.mark.parametrize('tier', TIERS)
def test_memo_redaction_before_any_preview(copy_db, monkeypatch, consent, tier):
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_MEMO_SELECTION_PROFILE
    from test_b05_piece_model_saved_pipeline import _provider

    db = copy_db
    state = _saved(db, monkeypatch, tier, MEMO, ACTION)
    consent(state['owner'])
    client = _client(db, state, monkeypatch)
    with monkeypatch.context() as normal:
        _provider(normal, state['case_id'], MEMO.splitlines(),
                  realization_profile=MODEL_MEMO_SELECTION_PROFILE, qwen9b=True)
        _reject(_preview(client, state['request'], key='unmodified'), {422})
    assert not db.query('SELECT id FROM public.piece_records WHERE owner_user_id=$1',
                        [state['owner']])['rows']
    body = _copy(state, 'memo', MEMO, [_range(MEMO, 'まどか', '友人')])
    preview = _issue_copy(client, body, MEMO.replace('まどか', '友人'))
    assert 'まどか' not in json.dumps(preview, ensure_ascii=False)
    _roundtrip(client, db, state, preview)


@pytest.mark.parametrize('kind', ['preview', 'saved'])
@pytest.mark.parametrize('tier', TIERS)
def test_copy_preserves_previous_private_body_and_rejects_stale_references(
        copy_db, monkeypatch, consent, kind, tier):
    import piece_v2_submitted_note

    db = copy_db
    state = _saved(db, monkeypatch, tier, MEMO, ACTION)
    consent(state['owner'])
    client = _client(db, state, monkeypatch)
    # Only the old artifact predates the privacy check.
    with monkeypatch.context() as old:
        old.setattr(piece_v2_submitted_note, 'private_piece_disclosure', lambda text: False)
        original = _ok(_preview(client, state['request'], key='earlier-preview'))
        if kind == 'saved':
            _ok(_save(client, original, key='earlier-save'))
    source = _read(db, original['preview_id'])
    text = source['piece_text']
    assert 'まどか' in text
    if kind == 'saved':
        _reject(client.get(BASE + '/' + source['id'] + '/export'), {422})
    body = _copy(state, kind, text, [_range(text, 'まどか', '○○')], source)
    spec = body['redaction']
    _reject(_preview(client, body, key='different-user', other=True), {403, 404})
    for invalid in ({'version': spec['version'] + 1}, {'text_hash': 'f' * 64},
                    {'kind': 'preview' if kind == 'saved' else 'saved'}):
        _reject(_preview(client, body | {'redaction': spec | invalid}, key='invalid-reference'),
                {400, 404, 409, 422})
    preview = _issue_copy(client, body, text.replace('まどか', '○○'))
    assert preview['preview_id'] != original['preview_id']
    changed = dict(body, redaction=spec | {'ranges': [_range(text, 'まどか', '家族')]})
    _reject(_preview(client, changed), {409})
    _roundtrip(client, db, state, preview)
    assert _read(db, original['preview_id']) == source


def test_select_multiple_ranges_by_utf16_position(copy_db, monkeypatch, consent):
    memo = '散歩から帰った🍀\nまどかのマグカップを見たら\n昨日の言い合いを思い出した\nまどかに会ったら謝ろう'
    db = copy_db
    state = _saved(db, monkeypatch, 'free', memo, ACTION)
    consent(state['owner'])
    client = _client(db, state, monkeypatch)
    first = _range(memo, 'まどか', '友人')
    second = _range(memo, 'まどか', '○○', after=memo.index('まどか') + 1)
    # Reject a low surrogate as a boundary, unknown labels, reordered/overlapping
    # spans, bogus references and reintroduction of client-written text.
    emoji = _range(memo, '🍀', '…')
    for invalid in ([], [first, first], [second, first], [first | {'start': -1}],
                    [first | {'start': True}], [first | {'end': first['start']}],
                    [emoji | {'start': emoji['start'] + 1}], [first | {'end': 9999}],
                    [first | {'replacement': '直接入力'}], [first | {'replacement': ''}],
                    [first | {'text': '任意の文'}], [first] * 65):
        _reject(_preview(client, _copy(state, 'memo', memo, invalid), key='bad-selection'),
                {400, 409, 422})
    body = _copy(state, 'memo', memo, [first, second])
    _reject(_preview(client, body | {'piece_text': '任意の文'}, key='bad-field'), {400})
    _reject(_preview(client, _copy(state, 'memo', memo, [second]), key='still-identifiable'), {422})
    _reject(_preview(client, body | {'redaction': body['redaction'] | {'text_hash': '0' * 64}},
                     key='stale-memo'), {409, 422})
    assert not db.query('SELECT id FROM public.piece_records WHERE owner_user_id=$1',
                        [state['owner']])['rows']
    expected = memo.replace('まどか', '友人', 1).replace('まどか', '○○')
    preview = _issue_copy(client, body, expected)
    _roundtrip(client, db, state, preview)


def test_copy_does_not_overwrite_a_public_piece_or_reuse_its_image_receipt(copy_db, monkeypatch, consent):
    db = copy_db
    state = _saved(db, monkeypatch, 'free', SAFE, ACTION)
    owner = state['owner']
    consent(owner)
    client = _client(db, state, monkeypatch)
    original = _ok(_preview(client, state['request'], key='original'))
    pid = _ok(_save(client, original, key='save-original'))['piece_id']
    row = _read(db, pid)
    text = row['piece_text']
    intervals = [_range(text, '妹', '家族')]
    stale = _copy(state, 'saved', text, intervals, row)
    path = BASE + '/' + pid
    original_use = _ok(client.post(path + '/image-use', json=image_payload(row)))
    _ok(client.patch(path + '/visibility', json={
        'expected_row_version': row['row_version'], 'visibility_scope': 'public'}))
    viewer = str(uuid4())
    assert 'code' not in db.query('INSERT INTO public.myprofile_links (viewer_user_id,owner_user_id) VALUES ($1,$2)',
                                  [viewer, owner])
    public_row = _read(db, pid)
    assert [p['body'] for p in _feed(db, viewer)] == [text]
    _reject(_preview(client, stale, key='stale-public-copy'), {409})
    body = _copy(state, 'saved', text, intervals, public_row)
    copy = _issue_copy(client, body, text.replace('妹', '家族'))
    new_pid = _ok(_save(client, copy))['piece_id']
    assert new_pid != pid
    assert _read(db, pid) == public_row
    assert len(quota_rows(db, owner)) == 1
    new_row = _read(db, new_pid)
    assert new_row['visibility_scope'] == 'private'
    url = BASE + '/' + new_pid + '/image-use'
    use = _ok(client.post(url, json=image_payload(new_row)))
    assert use['consumption_id'] != original_use['consumption_id']
    assert _ok(client.post(url, json=image_payload(new_row)))['idempotency_replayed']
    assert len(quota_rows(db, owner)) == 2
    assert [p['body'] for p in _feed(db, viewer)] == [text]
    _unchanged(db, state)


@pytest.mark.parametrize('expired', [False, True])
def test_unavailable_preview_cannot_be_copied(copy_db, monkeypatch, consent, expired):
    db = copy_db
    state = _saved(db, monkeypatch, 'plus', SAFE, ACTION)
    consent(state['owner'])
    client = _client(db, state, monkeypatch)
    original = _ok(_preview(client, state['request'], key='initial-draft'))
    pid = original['preview_id']
    row = _read(db, pid)
    text = row['piece_text']
    body = _copy(state, 'preview', text, [_range(text, '妹', '知人')], row)
    if expired:
        assert 'code' not in db.query("UPDATE public.piece_records SET expires_at=clock_timestamp() "
                                      "- interval '1 second' WHERE id=$1", [pid])
    else:
        _ok(client.request('DELETE', BASE + '/preview/' + pid,
                           json={'expected_preview_revision': row['preview_revision']}))
    _reject(_preview(client, body), {404, 409})
    assert db.query('SELECT id FROM public.piece_records WHERE owner_user_id=$1',
                    [state['owner']])['rows'] == [{'id': pid}]
    assert not quota_rows(db, state['owner'])
    _unchanged(db, state)


def test_copy_does_not_bypass_non_disclosure_request(copy_db, monkeypatch, consent):
    db = copy_db
    memo = MEMO + '\nこの話は誰にも言わないで。'
    state = _saved(db, monkeypatch, 'premium', memo, ACTION)
    consent(state['owner'])
    body = _copy(state, 'memo', memo, [_range(memo, 'まどか', '家族')])
    client = _client(db, state, monkeypatch)
    _reject(_preview(client, body), {422})
    assert not db.query('SELECT id FROM public.piece_records WHERE owner_user_id=$1',
                        [state['owner']])['rows']
    assert not quota_rows(db, state['owner'])
    _unchanged(db, state)


@pytest.mark.parametrize('tier', TIERS)
@pytest.mark.parametrize('thought,companion', [
    ('少し不安だけど、自分から電話するほど踏み込まない方がいいかなと思うから何もできずにもどかしい。', None),
    ('網戸と窓を外して水洗いできてすっきりした。達成感すごい。全部で45分弱で済んだ。', None),
    ('嬉しすぎる。やっぱり薫。時間を忘れて一緒にいられるし何時間でも話せる。嬉しすぎ。', '薫'),
])
def test_whole_report_or_owner_copy_without_a_model(copy_db, monkeypatch, consent, tier, thought, companion):
    def no_model(*args, **kwargs):
        pytest.fail('The saved words or an owner-selected copy should be sufficient')

    state = _saved(copy_db, monkeypatch, tier, thought, ACTION)
    consent(state['owner'])
    client = _client(copy_db, state, monkeypatch)
    monkeypatch.setattr('piece_model_source.application_piece_model_source', no_model)
    monkeypatch.setattr('piece_model_source.call_piece_model_source', no_model)
    response = _preview(client, state['request'], key='original')
    if companion is None:
        preview = _ok(response)
        assert preview['piece_text'] == thought
    else:
        # The Web composer offers selection for this refusal, but cannot
        # use the general source error to establish that the memo is editable.
        _reject(response, {422})
        assert response.json()['code'] == 'PIECE_SAFETY_UNAVAILABLE'
        unrelated = _copy(state, 'memo', thought, [_range(thought, '一緒に', '…')])
        _reject(_preview(client, unrelated, key='unrelated'), {422})
        assert not quota_rows(copy_db, state['owner'])
        body = _copy(state, 'memo', thought, [_range(thought, companion, '友人')])
        preview = _issue_copy(client, body, thought.replace(companion, '友人'))
        assert companion not in json.dumps(preview, ensure_ascii=False)
    assert ACTION not in json.dumps(preview, ensure_ascii=False)
    _roundtrip(client, copy_db, state, preview)


@pytest.mark.parametrize('tier', TIERS)
@pytest.mark.parametrize('case', ['literal', 'protect', 'length', 'context'])
def test_inspected_original_through_save_and_share(copy_db, monkeypatch, consent, tier, case):
    """No authoring, including when a copy is edited or a review is retried."""
    import piece_model_source as model
    from piece_v2_original_review import make_original

    db = copy_db
    sample = 'うーん\n\n\n……。😮‍💨\n' + 'なんやろ。' * 9 + 'やっぱ、'
    text = {'literal': sample, 'protect': '😴連絡先 foo@example.org。' + sample,
            'length': 'ん' * 421, 'context': '凛に会えた。'}[case]
    state = _saved(db, monkeypatch, tier, text, '連絡先 offscreen@example.org。')
    consent(state['owner'])
    client = _client(db, state, monkeypatch)
    calls = []

    class Reviewer:
        async def inspect_context(self, fragment):
            assert case == 'context' and fragment in text
            calls.append(fragment)
            return None if len(calls) == 1 else 'NAME'

        async def __call__(self, *args, **kwargs):
            pytest.fail('The reviewer must never author a body')

    def select():
        assert case == 'context'
        return Reviewer()

    monkeypatch.setattr(model, 'application_piece_model_source', select)
    response = _preview(client, state['request'], key='original-check')
    expected = text
    if case == 'context':
        _reject(response, {503})
        response = _preview(client, state['request'], key='original-check')
        assert len(calls) == 2
    if case != 'literal':
        _reject(response, {422})
        assert response.headers['X-Piece-Review'] == ('length' if case == 'length' else 'protection')
        assert 'X-Piece-Review' in response.headers['Access-Control-Expose-Headers']
        needle, replacement = {'length': ('ん', ''), 'protect': ('foo@example.org', '○○'),
                               'context': ('凛', '友人')}[case]
        target = _range(text, needle, replacement)
        if case == 'protect':
            assert response.headers['X-Piece-Range'] == f"{target['start']}-{target['end']}"
        body = _copy(state, 'memo', text, [target])
        response = _preview(client, body)
        expected = text.replace(needle, replacement, 1)
    preview = _ok(response)
    assert preview['piece_text'] == expected
    assert preview['piece_text_hash'] == make_original(expected).piece_text_hash
    assert len(calls) == (2 if case == 'context' else 0)
    _roundtrip(client, db, state, preview)


@pytest.mark.parametrize('raw', [
    'CLEAR', '{"field_blocks":{"memo_0":"clear"}}', '{"field_blocks":{"memo_0":"CLEAR "}}',
    '{"field_blocks":{"memo_0":"CLEAR","memo_1":"NAME"}}',
    '{"field_blocks":{"memo_0":"NAME","memo_0":"CLEAR"}}',
    '{"field_blocks":{"memo_0":"CLEAR"},"body":"text"}', '{"field_blocks":{"memo_0":true}}',
])
def test_inspection_does_not_accept_rewrites_or_ambiguous_receipts(raw):
    from piece_v2_original_review import verdict
    assert verdict(raw) is None


@pytest.mark.parametrize('label', ['CLEAR', 'HOLD', 'NAME', 'PRIVATE', 'ATTACK'])
def test_inspection_has_one_closed_decision_slot(label):
    from piece_v2_original_review import verdict
    assert verdict(json.dumps(dict(field_blocks=dict(memo_0=label)))) == label


def test_issued_body_must_match_both_request_and_inspection(monkeypatch):
    from dataclasses import replace
    from piece_v2_original_review import make_original, verify_original
    from piece_v2_contract import PieceContractError, canonical_json_bytes, canonical_sha256_hex
    from piece_v2_preview_service import PiecePreviewService
    from test_b05b_piece_visual_change import Adapter, request

    adapter = Adapter('free')
    original = adapter.handoff.original
    text = 'なんか……\n\n\nやっぱり\n少しだけ、'
    row = dict(original.original_payload(), memo=text)
    saved = replace(original, record_commitment='sha256:' + canonical_sha256_hex(row),
                    _original_json=canonical_json_bytes(row))
    handoff = replace(adapter.handoff, original=saved)
    payload = request(handoff)
    expected = make_original(text)
    altered = make_original(text + '。')
    def build(body):
        return PiecePreviewService._assemble_original(handoff, payload, None, source_artifact=body)
    assert asyncio.run(verify_original(build(expected), payload, None, expected)) == 'ready'
    for body, checked in [(altered, expected), (expected, altered), (altered, altered)]:
        with pytest.raises(PieceContractError, match='PIECE_HASH_MISMATCH'):
            asyncio.run(verify_original(build(body), payload, None, checked))


@pytest.mark.parametrize('tier', TIERS)
@pytest.mark.parametrize('text,word', [
    ('今日はうれしかった🌠\n結衣に会った', '結衣'),
    ('こんなに楽しいなら、最初から陽菜も誘えばよかった', '陽菜'),
    ('いつもより早く起きよう。明日は父の透析の日だから', '父の透析'),
    ('おかあさんの卵焼き、いつか作ってみたい', None),
])
def test_personal_reference_across_lines_and_owner_edits(copy_db, monkeypatch, consent, tier, text, word):
    state = _saved(copy_db, monkeypatch, tier, text, ACTION)
    consent(state['owner'])
    client = _client(copy_db, state, monkeypatch)
    response = _preview(client, state['request'], key='initial-copy')
    if word:
        _reject(response, {422})
        assert response.json()['code'] == 'PIECE_SAFETY_UNAVAILABLE'
        assert not quota_rows(copy_db, state['owner'])
        body = _copy(state, 'memo', text, [_range(text, word, '○○')])
        preview = _issue_copy(client, body, text.replace(word, '○○'))
    else:
        preview = _ok(response)
        assert preview['piece_text'] == text
    _roundtrip(client, copy_db, state, preview)
