"""Prepared shared API -> real CMEE/review -> disposable native PostgreSQL.

Reuse the existing B5 fixture and its guarded disposable database unchanged.
Bearer, saved-source IO, active-user Auth and PostgREST transport are synthetic.
Generation, review, response projection and native SQL remain real. No live
service, real Auth, lifespan, RN/device or product acceptance is claimed here.
"""
import asyncio
from copy import deepcopy
from pathlib import Path
import runpy
import socket

import pytest
import httpx

import app as shared
import middleware_active_user_touch as active_touch
import piece_v2_preview_service as service
import supabase_client
from piece_v2_runtime_control import create_piece_preview_application

_H = runpy.run_path(str(Path(__file__).with_name('test_b05_reviewed_preview_issuance.py')))
_B5 = _H['_B5']
database = _H['database']
_RUNTIME = {'ttl_seconds': 600, 'renderer_version': 'synthetic-renderer.v1'}


def _save_application(kind, *, export=False):
    settings = dict(preview_requested=True, preview_ready=True,
                    preview_runtime=dict(_RUNTIME), save_requested=True, save_ready=True,
                    owner_read_requested=True, owner_read_ready=True,
                    export_requested=export, export_ready=export)
    return (shared.create_application(piece_preview_configuration=settings)
            if kind == 'shared' else create_piece_preview_application(**settings))


def _save_harness(database, monkeypatch, *, tier='free'):
    """Real generated preview, save admission and SQL; synthetic Auth/source/HTTP."""
    from psycopg import sql
    from psycopg.types.json import Jsonb
    import api_piece_v2 as api
    import piece_v2_save_service as save_service
    _, owner, request, prepared, state = _H['_preview_http_harness'](
        database, monkeypatch, tier=tier)
    conn, pg, _ = database
    conn.execute((_B5['_B4']['_ROOT'] /
        'supabase/migrations/20260911041749_emlis_q3_plan_rounds.sql').read_text())
    previous_transport = supabase_client.sb_post_rpc
    previous_verify = api._verify_bearer
    state.update(save_reads=0, save_rpc=0, save_sources=0, save_after_read=None,
                 save_after_commit=None, save_lose_ack=False, save_forbid_source=False)

    class Adapter:
        async def resolve_original_handoff(self, authorization, input_id):
            assert not state['save_forbid_source'], 'committed replay must not inspect source'
            state['save_sources'] += 1
            return await owner._source_adapter.resolve_original_handoff(authorization, input_id)

    async def verify(authorization):
        if authorization == 'Bearer synthetic-viewer':
            return str(_B5['_B4']['_VIEWER'])
        return await previous_verify(authorization)

    async def load(path, *, params, timeout):
        assert path == '/rest/v1/piece_records' and timeout == 8.0
        theme_key = 'visual_recipe->theme->>theme_id'
        font_key = 'visual_recipe->font_style->>font_style_id'
        color_key = 'visual_recipe->font_style->>text_color_id'
        alignment_key = 'visual_recipe->font_style->>text_alignment'
        size_key = 'visual_recipe->font_style->>text_size'
        background_key = 'visual_recipe->theme->>background_style'
        frame_key = 'visual_recipe->theme->>frame_style'
        accent_key = 'visual_recipe->theme->>accent_style'
        optional_colors_and_layout = {'visual_recipe->theme->>background_color': ('theme', 'background_color'),
            **{f'visual_recipe->font_style->>{key}': ('font_style', key) for key in (
                'text_color', 'line_spacing', 'paragraph_spacing', 'content_margin', 'text_position')}}
        assert set(params) <= {'select', 'id', 'owner_user_id', 'limit', 'lifecycle_status', theme_key,
                               font_key, color_key, alignment_key, size_key, background_key,
                               frame_key, accent_key, 'and', 'not.and', *optional_colors_and_layout}
        where, values = ['id=%s', 'owner_user_id=%s'], [params['id'][3:], params['owner_user_id'][3:]]
        if 'lifecycle_status' in params:
            assert params['lifecycle_status'] == 'eq.saved'
            where.append('lifecycle_status=%s'); values.append('saved')
        if theme_key in params:
            assert params[theme_key] == 'in.(soft_paper,quiet_night)'
            where.append("visual_recipe->'theme'->>'theme_id' in (%s,%s)")
            values.extend(['soft_paper', 'quiet_night'])
        if font_key in params:
            assert params[font_key] == 'eq.system_readable' and params[color_key] == 'is.null'
            where.extend(["visual_recipe->'font_style'->>'font_style_id'='system_readable'",
                          "visual_recipe->'font_style'->>'text_color_id' IS NULL"])
        if alignment_key in params:
            assert params[alignment_key] == 'is.null'
            where.append("visual_recipe->'font_style'->>'text_alignment' IS NULL")
        if size_key in params:
            assert params[size_key] == 'is.null'
            where.append("visual_recipe->'font_style'->>'text_size' IS NULL")
        if background_key in params:
            assert params[background_key] == 'is.null'
            where.append("visual_recipe->'theme'->>'background_style' IS NULL")
        if 'and' in params:
            assert params['and'] == f'(or({background_key}.is.null,{background_key}.eq.gradient))'
            where.append("(visual_recipe->'theme'->>'background_style' IS NULL "
                         "OR visual_recipe->'theme'->>'background_style'='gradient')")
        for key, field in ((frame_key, 'frame_style'), (accent_key, 'accent_style')):
            if key in params:
                assert params[key] == 'is.null'
                where.append("visual_recipe->'theme'->>'" + field + "' IS NULL")
        for key, (section, field) in optional_colors_and_layout.items():
            if key in params:
                assert params[key] == 'is.null'
                where.append(f"visual_recipe->'{section}'->>'{field}' IS NULL")
        if 'not.and' in params:
            assert params['not.and'] == (
                '(visual_recipe->theme->>theme_id.eq.quiet_night,'
                'visual_recipe->branding->>branding_mode.eq.required_small)')
            where.append("NOT (visual_recipe->'theme'->>'theme_id'=%s "
                         "AND visual_recipe->'branding'->>'branding_mode'=%s)")
            values.extend(['quiet_night', 'required_small'])
        values.append(int(params['limit']))
        query = sql.SQL('SELECT to_jsonb(r) FROM (SELECT {} FROM public.piece_records WHERE {} LIMIT %s) r').format(
            sql.SQL(',').join(sql.Identifier(k) for k in params['select'].split(',')),
            sql.SQL(' AND '.join(where)))
        with conn.transaction():
            conn.execute('SET LOCAL ROLE service_role')
            rows = [r[0] for r in conn.execute(query, values).fetchall()]
        state['save_reads'] += 1
        if state['save_after_read']:
            state['save_after_read']()
        return httpx.Response(200, json=rows)

    async def transport(name, args, *, timeout):
        if name != 'piece_save_v2':
            return await previous_transport(name, args, timeout=timeout)
        assert timeout == 8.0
        state['save_rpc'] += 1
        values = {k: Jsonb(v) if k == 'p_expected_source_state' else v for k, v in args.items()}
        try:
            result = _B5['_B4']['_rpc'](conn, name, values)
        except pg.errors.RaiseException as exc:
            return httpx.Response(400, json={'code': 'P0001', 'message': exc.diag.message_primary})
        if state['save_after_commit']:
            state['save_after_commit']()
        if state['save_lose_ack']:
            raise TimeoutError(_B5['PRIVATE'])
        return httpx.Response(200, json=result)

    monkeypatch.setattr(api, '_verify_bearer', verify)
    monkeypatch.setattr(save_service, 'PieceSavedSourceAdapter', Adapter)
    monkeypatch.setattr(supabase_client, 'sb_get', load)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', transport)
    return request, prepared, state


def _save_request(preview):
    return dict(preview_id=preview['preview_id'], expected_preview_revision=preview['preview_revision'],
                **{k: preview[k] for k in ('piece_text_hash', 'content_payload_hash', 'visual_recipe_hash')})


def _save_call(app, preview, *, changes=None, key='synthetic-composed-save', viewer=False, method='POST'):
    async def call():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                    base_url='http://piece-test.invalid') as client:
            return await client.request(method,
                '/emotion/piece/save' if method == 'POST' else '/emotion/piece/' + preview['preview_id'],
                headers={'Authorization': 'Bearer synthetic-viewer' if viewer else _B5['AUTH'],
                         'Idempotency-Key': key},
                **({'json': dict(_save_request(preview), **(changes or {}))} if method == 'POST' else {}))
    return asyncio.run(call())


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_composed_generated_preview_private_save_replay_and_owner_detail(database, monkeypatch, kind, tier):
    conn, _, _ = database
    request, prepared, state = _save_harness(database, monkeypatch, tier=tier)
    app = _save_application(kind)
    created = _H['_preview_http_post'](app, request)
    assert created.status_code == 200
    preview = created.json()
    before = _stored(conn)
    _H['_no_author'](monkeypatch)
    saved = _save_call(app, preview)
    assert saved.status_code == 200 and saved.headers['cache-control'] == 'no-store'
    if kind == 'shared':
        assert saved.headers['x-cocolon-contract-id'] == 'emotion.piece.save.v2'
    receipt = saved.json()
    assert receipt['piece_id'] == preview['preview_id'] and receipt['visibility_scope'] == 'private'
    assert receipt['lifecycle_status'] == 'saved' and receipt['idempotency_replayed'] is False
    stored = _stored(conn)
    fields = ('piece_text', 'piece_text_hash', 'content_payload', 'content_payload_hash',
              'visual_recipe', 'visual_recipe_hash', 'renderer_version', 'source_lineage', 'preview_revision')
    assert all(stored[k] == before[k] for k in fields)
    assert stored['piece_text'] == prepared.artifact_payload()['piece_text'] == preview['piece_text']
    assert stored['row_version'] == 2 and stored['lifecycle_status'] == 'saved'
    assert _B5['_B4']['_used'](conn) == 1

    state['save_forbid_source'] = True
    # Saved data and receipt survive loss of source/tier access; no author rerun.
    replay = _save_call(app, preview)
    assert replay.status_code == 200 and replay.json() == dict(receipt, idempotency_replayed=True)
    detail = _save_call(app, preview, method='GET')
    assert detail.status_code == 200 and detail.headers['cache-control'] == 'no-store'
    detail_fields = ('piece_text', 'piece_text_hash', 'content_payload', 'content_payload_hash',
                     'visual_recipe', 'visual_recipe_hash', 'renderer_version')
    assert all(detail.json()[k] == stored[k] for k in detail_fields)
    assert detail.json()['piece_text'] == preview['piece_text']
    assert 'source_lineage' not in detail.json() and 'owner_user_id' not in detail.json()
    denied = _save_call(app, preview, method='GET', viewer=True)
    assert denied.status_code == 404 and denied.json() == {'code': 'PIECE_NOT_FOUND'}
    assert _stored(conn) == stored and _B5['_B4']['_used'](conn) == 1
    assert state['save_sources'] == state['authors'] == state['actual_reviews'] == 1
    assert state['save_rpc'] == 2
    for table in ('mymodel_reflections', 'piece_record_reads', 'piece_record_resonances', 'piece_export_receipts'):
        assert conn.execute('SELECT count(*) FROM public.' + table).fetchone() == (0,)


@pytest.mark.parametrize(('palette', 'decoration'), [
    ('7', {'background_style': 'gradient'}),
    ('8', {'background_style': 'color_wash', 'frame_style': 'double_line', 'accent_style': 'corner_marks'}),
    ('10', {'background_style': 'stripe_pattern', 'frame_style': 'line', 'background_color': '#237D92'}),
])
@pytest.mark.parametrize('android', [False, True], ids=['ios', 'android'])
def test_composed_visual_recipe_is_saved_and_exported_from_the_same_native_row(database, monkeypatch,
                                                                                   palette, decoration, android):
    conn, _, _ = database
    request, _, state = _save_harness(database, monkeypatch, tier='premium')
    migrations = _B5['_B4']['_ROOT'] / 'supabase/migrations'
    for name in (
        '20261103235434_piece_v2_expand_visual_palette.sql',
        '20261124040800_piece_v2_visual_editor.sql',
        '20261124052500_piece_v2_visual_alignment.sql',
        '20261124055500_piece_v2_visual_text_size.sql',
        '20261124062800_piece_v2_visual_gradient_background.sql',
    ):
        conn.execute((migrations / name).read_text())
    if palette in ('8', '10') or android:
        conn.execute((migrations / '20261125084000_piece_v2_visual_decorations.sql').read_text())
    if android or palette == '10':
        conn.execute((migrations / '20261128054617_piece_v2_android_appearance_renderer.sql').read_text())
    body_layout = {}
    if palette == '10':
        for name in ('20261129060000_piece_v2_premium_custom_colors.sql',
                     '20261129070000_piece_v2_premium_layout.sql'):
            conn.execute((migrations / name).read_text())
        request['requested_format'] = 'short_essay'
        body_layout = {'line_spacing': 'compact', 'paragraph_spacing': 'relaxed',
                       'content_margin': 'narrow', 'text_position': 'bottom'}
    request['visual_selection'].update(
        theme_id='sage_paper', font_style_id='serif_readable',
        text_color_id='neutral_ink', text_alignment='center', text_size='large',
        **decoration, **body_layout)
    app = _save_application('shared', export=True)
    v1, v2 = 'piece.rn_bitmap_renderer.ios.v1', 'piece.rn_bitmap_renderer.ios.v2'
    renderer = 'piece.rn_bitmap_renderer.android.v1' if android else v2
    app.state.piece_preview_runtime['renderer_version'] = v1
    state['expected_renderers'] = (renderer,) if android else (v1, v2)

    async def call(method, resource, *, client_palette=None, key=None, body=None):
        version = client_palette or palette
        headers = {'Authorization': _B5['AUTH'], 'X-Piece-Palette': '7' if int(version) > 7 else version,
                   'X-Piece-Renderer': renderer}
        if int(version) >= 8:
            headers['X-Piece-Decoration-Palette'] = '8'
        if int(version) >= 9:
            headers['X-Piece-Color-Palette'] = '9'
        if int(version) >= 10:
            headers['X-Piece-Layout-Edit'] = '10'
        if key is not None:
            headers['Idempotency-Key'] = key
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url='http://piece-test.invalid') as client:
            return await client.request(method, '/emotion/piece/' + resource,
                                        headers=headers, json=body)

    older_palette = str(int(palette) - 1)
    unavailable = asyncio.run(call('POST', 'preview', client_palette=older_palette,
                                   key='piece-visual-preview', body=request))
    assert unavailable.status_code == 422
    assert state['authors'] == state['http_rpc'] == 0
    created = asyncio.run(call('POST', 'preview', key='piece-visual-preview', body=request))
    assert created.status_code == 200, created.json()
    preview = created.json()
    record_id = preview['preview_id']
    recipe = preview['visual_recipe']
    assert preview['renderer_version'] == renderer
    assert recipe['theme'] == {'theme_id': 'sage_paper', 'theme_version': 1, **decoration}
    assert recipe['font_style']['text_size'] == 'large'
    assert recipe['font_style']['font_style_id'] == 'serif_readable'
    assert recipe['font_style']['text_color_id'] == 'neutral_ink'
    for key, selection in body_layout.items():
        assert recipe['font_style'][key] == selection
        assert selection in preview['plan_capabilities'][f'{key}_ids']
    _H['_no_author'](monkeypatch)
    saved = asyncio.run(call('POST', 'save', key='piece-visual-save', body=_save_request(preview)))
    assert saved.status_code == 200, saved.json()
    assert saved.json()['piece_id'] == record_id and saved.json()['visibility_scope'] == 'private'

    conn.execute("UPDATE public.profiles SET subscription_tier='plus' WHERE id=%s", (_B5['OWNER'],))
    detail = asyncio.run(call('GET', record_id))
    export = asyncio.run(call('GET', record_id + '/export'))
    assert detail.status_code == export.status_code == 200
    assert detail.json() == export.json()
    row = _stored(conn)
    for field in ('piece_text', 'piece_text_hash', 'content_payload_hash',
                  'visual_recipe', 'visual_recipe_hash', 'renderer_version'):
        assert detail.json()[field] == row[field] == preview[field]
    assert asyncio.run(call('GET', record_id + '/export', client_palette=older_palette)).status_code == 404
    assert state['authors'] == state['actual_reviews'] == _B5['_B4']['_used'](conn) == 1


@pytest.mark.parametrize('kind', ['preview', 'shared'])
def test_composed_save_denials_and_stop_after_load_never_commit(database, monkeypatch, kind):
    conn, _, _ = database
    request, _, state = _save_harness(database, monkeypatch)
    app = _save_application(kind)
    created = _H['_preview_http_post'](app, request)
    assert created.status_code == 200
    preview, before = created.json(), _stored(conn)
    for options, status, code in [
        ({'changes': {'visibility_scope': 'public'}}, 503, 'PIECE_FEATURE_DISABLED'),
        ({'viewer': True}, 404, 'PIECE_NOT_FOUND'),
        ({'changes': {'expected_preview_revision': 2}}, 409, 'PIECE_PREVIEW_STALE'),
        ({'changes': {'piece_text_hash': 'a' * 64}}, 409, 'PIECE_HASH_MISMATCH'),
    ]:
        denied = _save_call(app, preview, **options)
        assert denied.status_code == status and denied.json() == {'code': code}
        assert denied.headers['cache-control'] == 'no-store'
    state['save_after_read'] = lambda: app.state.piece_v2_runtime['ready'].update(piece_v2_save_enabled=False)
    stopped = _save_call(app, preview)
    assert stopped.status_code == 503 and stopped.json() == {'code': 'PIECE_FEATURE_DISABLED'}
    assert state['save_sources'] == state['save_rpc'] == 0
    assert _stored(conn) == before and _B5['_B4']['_used'](conn) == 0


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('failure', ['lost_ack', 'stop_after_commit'])
def test_composed_save_recovers_committed_receipt_without_second_consumption(database, monkeypatch, kind, failure):
    conn, _, _ = database
    request, _, state = _save_harness(database, monkeypatch)
    app = _save_application(kind)
    created = _H['_preview_http_post'](app, request)
    assert created.status_code == 200
    preview = created.json()
    _H['_no_author'](monkeypatch)
    if failure == 'lost_ack':
        state['save_lose_ack'] = True
    else:
        state['save_after_commit'] = lambda: app.state.piece_v2_runtime['ready'].update(piece_v2_save_enabled=False)
    first = _save_call(app, preview)
    assert first.status_code == 503 and first.json() == {'code': (
        'PIECE_TEMPORARILY_UNAVAILABLE' if failure == 'lost_ack' else 'PIECE_FEATURE_DISABLED')}
    assert state['save_rpc'] == 1
    stored = _stored(conn)
    assert stored['lifecycle_status'] == 'saved' and _B5['_B4']['_used'](conn) == 1
    consumption = conn.execute('SELECT consumption_id::text FROM public.piece_quota_consumptions').fetchone()[0]
    app.state.piece_v2_runtime['ready']['piece_v2_save_enabled'] = False
    stopped = _save_call(app, preview)
    assert stopped.status_code == 503 and state['save_rpc'] == 1
    state.update(save_forbid_source=True, save_lose_ack=False, save_after_commit=None)
    app.state.piece_v2_runtime['ready']['piece_v2_save_enabled'] = True
    replay = _save_call(app, preview)
    assert replay.status_code == 200 and replay.json()['idempotency_replayed'] is True
    assert replay.json()['piece_id'] == preview['preview_id'] and replay.json()['consumption_id'] == consumption
    different_key = _save_call(app, preview, key='another-key')
    assert different_key.status_code == 409 and different_key.json() == {'code': 'PIECE_CONFLICT'}
    assert _stored(conn) == stored and _B5['_B4']['_used'](conn) == 1
    assert state['save_sources'] == state['authors'] == state['actual_reviews'] == 1


def _application(*, enabled=True):
    settings = ({'preview_requested': True, 'preview_ready': True,
                 'preview_runtime': dict(_RUNTIME)} if enabled else {})
    return shared.create_application(piece_preview_configuration=settings)


@pytest.fixture(autouse=True)
def isolated_external_boundaries(monkeypatch):
    async def no_active_user(_token):
        return None
    monkeypatch.setattr(active_touch, 'resolve_user_id_verified_cached', no_active_user)
    original = socket.socket.connect
    denied = []
    def only_disposable_database(sock, address):
        if not (isinstance(address, tuple) and address[:2] == ('127.0.0.1', 5432)):
            denied.append(True)
            raise AssertionError('Only the disposable loopback PostgreSQL is allowed')
        return original(sock, address)
    monkeypatch.setattr(socket.socket, 'connect', only_disposable_database)
    yield
    assert not denied


def test_shared_candidate_generates_persists_and_replays_exact_body(database, monkeypatch):
    conn, _, _ = database
    _, _, request, prepared, state = _H['_preview_http_harness'](database, monkeypatch)
    first = _H['_preview_http_post'](_application(), request)
    assert first.status_code == 200
    assert first.headers['x-cocolon-contract-id'] == 'emotion.piece.preview.v2'
    assert first.headers['cache-control'] == 'no-store'
    value = first.json()
    fields = ('piece_text', 'piece_text_hash', 'content_payload',
              'content_payload_hash', 'visual_recipe', 'visual_recipe_hash')
    for field in fields:
        assert value[field] == prepared.artifact_payload()[field]
    assert not ({'source_lineage', 'owner_user_id', 'safety_state',
                 'idempotency_replayed'} & set(value))
    stored = conn.execute('SELECT to_jsonb(r) FROM public.piece_records r').fetchone()[0]
    for field in fields:
        assert stored[field] == value[field]
    assert state['authors'] == state['actual_reviews'] == state['http_rpc'] == 1

    _H['_no_author'](monkeypatch)
    replay = _H['_preview_http_post'](_application(), request)
    assert replay.status_code == 200 and replay.json() == value
    assert replay.headers['x-cocolon-contract-id'] == 'emotion.piece.preview.v2'
    assert conn.execute('SELECT to_jsonb(r) FROM public.piece_records r').fetchone()[0] == stored
    assert conn.execute('SELECT count(*) FROM public.piece_records').fetchone() == (1,)
    assert state['authors'] == state['actual_reviews'] == state['http_rpc'] == 1
    assert _B5['_B4']['_used'](conn) == 0


def test_shared_candidate_empty_configuration_never_generates_or_persists(database, monkeypatch):
    conn, _, _ = database
    _, _, request, _, state = _H['_preview_http_harness'](database, monkeypatch)
    result = _H['_preview_http_post'](_application(enabled=False), request)
    assert result.status_code == 503 and result.json() == {'code': 'PIECE_FEATURE_DISABLED'}
    assert result.headers['x-cocolon-contract-id'] == 'emotion.piece.preview.v2'
    assert state['authors'] == state['actual_reviews'] == state['http_rpc'] == 0
    assert conn.execute('SELECT count(*) FROM public.piece_records').fetchone() == (0,)
    assert _B5['_B4']['_used'](conn) == 0


def _visual_application(kind):
    if kind == 'shared':
        return _application()
    assert kind == 'preview'
    return create_piece_preview_application(preview_requested=True,
        preview_ready=True, preview_runtime=dict(_RUNTIME))


def _visual_harness(database, monkeypatch, *, tier='premium'):
    """Use real orchestration/SQL; replace only Auth/source and HTTP transport."""
    from psycopg.types.json import Jsonb
    _, owner, request, prepared, state = _H['_preview_http_harness'](
        database, monkeypatch, tier=tier)
    conn, pg, _ = database
    # The older issuer fixture installs Q2 only. Visual mutation also requires
    # the existing Q3 context/feedback schema, even for original-only previews.
    conn.execute((_B5['_B4']['_ROOT'] /
        'supabase/migrations/20260911041749_emlis_q3_plan_rounds.sql').read_text())
    conn.execute((_B5['_B4']['_ROOT'] /
        'supabase/migrations/20261010050940_piece_v2_preview_visual_change.sql').read_text())
    previous_transport = supabase_client.sb_post_rpc
    state.update(visual_rpc=0, visual_reads=0, visual_after_commit=None,
                 visual_lose_ack=False)

    async def load(owner_id, preview_id):
        state['visual_reads'] += 1
        row = conn.execute('SELECT to_jsonb(r) FROM (SELECT ' +
            ','.join(service._REPLAY_COLUMNS) +
            ' FROM public.piece_records WHERE id=%s AND owner_user_id=%s) r',
            (preview_id, owner_id)).fetchone()
        return deepcopy(row[0]) if row else None

    async def transport(name, args, *, timeout):
        if name != 'piece_mutate_preview_visual_v2':
            return await previous_transport(name, args, timeout=timeout)
        assert timeout == 8.0
        state['visual_rpc'] += 1
        values = {k: Jsonb(v) if k in (
            'p_expected_record', 'p_visual_recipe', 'p_expected_source_state') else v
            for k, v in args.items()}
        try:
            result = _B5['_B4']['_rpc'](conn, name, values)
        except pg.errors.RaiseException as exc:
            # The same closed PostgREST error envelope read by production.
            return httpx.Response(400, json={'code': 'P0001', 'message': exc.diag.message_primary})
        if state['visual_after_commit']:
            state['visual_after_commit']()
        if state['visual_lose_ack']:
            raise TimeoutError(_B5['PRIVATE'])
        return httpx.Response(200, json=result)

    monkeypatch.setattr(service, '_load_owned_preview_for_replay', load)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', transport)
    return owner, request, prepared, state


def _visual_patch(app, preview, tier='premium'):
    selection = {'theme_id': 'quiet_night' if tier != 'free' else 'soft_paper',
                 'aspect_ratio': '9:16' if tier == 'premium' else '4:5',
                 'branding_mode': ('off' if tier == 'premium' else
                                   'required_small' if tier == 'free' else 'required_subtle')}

    async def call():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                    base_url='http://piece-test.invalid') as client:
            return await client.patch('/emotion/piece/preview/' + preview['preview_id'],
                headers={'Authorization': _B5['AUTH']}, json={
                    'expected_preview_revision': preview['preview_revision'],
                    'visual_selection': selection})
    return asyncio.run(call())


def _stored(conn):
    return conn.execute('SELECT to_jsonb(r) FROM public.piece_records r').fetchone()[0]


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('lost_ack', [False, True])
def test_composed_cancel_after_visual_change_replays_terminal_native_row_even_when_stopped(
        database, monkeypatch, kind, lost_ack):
    conn, pg, _ = database
    _, request, _, state = _visual_harness(database, monkeypatch)
    app = _visual_application(kind)
    created = _H['_preview_http_post'](app, request)
    assert created.status_code == 200
    first = created.json()
    updated = _visual_patch(app, first)
    assert updated.status_code == 200
    latest = updated.json()
    _H['_no_author'](monkeypatch)
    previous_transport = supabase_client.sb_post_rpc
    attempts = []

    async def transport(name, args, *, timeout):
        if name != 'piece_cancel_preview_v2':
            return await previous_transport(name, args, timeout=timeout)
        attempts.append(deepcopy(args))
        try:
            result = _B5['_B4']['_rpc'](conn, name, args)
        except pg.errors.RaiseException as exc:
            return httpx.Response(400, json={'code': 'P0001', 'message': exc.diag.message_primary})
        if lost_ack and len(attempts) == 2:
            raise TimeoutError(_B5['PRIVATE'])
        return httpx.Response(200, json=result)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', transport)

    def cancel(preview):
        async def call():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                        base_url='http://piece-test.invalid') as client:
                return await client.request('DELETE', '/emotion/piece/preview/' + preview['preview_id'],
                    headers={'Authorization': _B5['AUTH']},
                    json={'expected_preview_revision': preview['preview_revision']})
        return asyncio.run(call())

    # Stopping generation does not remove the existing owner cleanup path.
    app.state.piece_v2_runtime = {}
    stale = cancel(first)
    assert stale.status_code == 409 and stale.json() == {'code': 'PIECE_PREVIEW_STALE'}
    assert _stored(conn)['lifecycle_status'] == 'preview_draft'
    result = cancel(latest)
    assert result.status_code == (503 if lost_ack else 200)
    if lost_ack:
        assert result.json() == {'code': 'PIECE_TEMPORARILY_UNAVAILABLE'}
    else:
        assert result.json()['idempotency_replayed'] is False
    stored = _stored(conn)
    assert stored['lifecycle_status'] == 'cancelled' and stored['row_version'] == 3
    assert stored['preview_revision'] == latest['preview_revision'] == 2
    assert stored['piece_text_hash'] == latest['piece_text_hash']
    assert stored['visual_recipe_hash'] == latest['visual_recipe_hash']
    # Terminal replay must precede expiry; do not invent a new preview/key.
    conn.execute("UPDATE public.piece_records SET expires_at=clock_timestamp()-interval '1 second'")
    repeated = cancel(latest)
    assert repeated.status_code == 200
    assert repeated.json() == dict(preview_id=latest['preview_id'], preview_revision=2,
        row_version=3, lifecycle_status='cancelled', idempotency_replayed=True)
    assert repeated.headers['cache-control'] == 'no-store'
    if kind == 'shared':
        assert repeated.headers['x-cocolon-contract-id'] == 'emotion.piece.preview.cancel.v2'
    assert attempts[1] == attempts[2] and len(attempts) == 3
    assert _stored(conn)['row_version'] == 3
    assert state['authors'] == state['http_rpc'] == state['visual_rpc'] == 1
    assert _B5['_B4']['_used'](conn) == 0


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
def test_composed_visual_change_replays_current_native_revision_without_new_author(
        database, monkeypatch, kind, tier):
    conn, _, _ = database
    _, request, _, state = _visual_harness(database, monkeypatch, tier=tier)
    app = _visual_application(kind)
    created = _H['_preview_http_post'](app, request)
    assert created.status_code == 200
    first, before = created.json(), _stored(conn)
    _H['_no_author'](monkeypatch)
    updated = _visual_patch(app, first, tier)
    assert updated.status_code == 200, updated.text
    assert updated.headers['cache-control'] == 'no-store'
    if kind == 'shared':
        assert updated.headers['x-cocolon-contract-id'] == 'emotion.piece.preview.visual.v2'
    latest, after = updated.json(), _stored(conn)
    assert latest['preview_revision'] == latest['row_version'] == 2
    changed = {'visual_recipe', 'visual_recipe_hash', 'preview_revision', 'row_version', 'updated_at'}
    assert {k: v for k, v in after.items() if k not in changed} == {
        k: v for k, v in before.items() if k not in changed}
    assert {k: v for k, v in latest.items() if k not in changed} == {
        k: v for k, v in first.items() if k not in changed}
    assert after['visual_recipe'] == latest['visual_recipe']
    assert latest['visual_recipe']['theme']['theme_id'] == ('soft_paper' if tier == 'free' else 'quiet_night')
    assert latest['visual_recipe']['aspect_ratio'] == ('9:16' if tier == 'premium' else '4:5')
    assert latest['visual_recipe']['branding']['branding_mode'] == (
        'off' if tier == 'premium' else 'required_small' if tier == 'free' else 'required_subtle')
    assert state['authors'] == state['http_rpc'] == state['visual_rpc'] == 1
    assert state['actual_reviews'] == 2

    stale = _visual_patch(app, first, tier)
    assert stale.status_code == 409 and stale.json() == {'code': 'PIECE_PREVIEW_STALE'}
    replay = _H['_preview_http_post'](_visual_application(kind), request)
    assert replay.status_code == 200 and replay.json() == latest
    assert _stored(conn) == after
    assert state['authors'] == state['http_rpc'] == state['visual_rpc'] == 1
    assert state['actual_reviews'] == 2
    assert conn.execute('SELECT count(*) FROM public.piece_records').fetchone() == (1,)
    assert _B5['_B4']['_used'](conn) == 0


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('failure', ['stop_before_rpc', 'stop_after_commit', 'lost_ack'])
def test_composed_visual_unknown_outcome_recovers_same_native_record(
        database, monkeypatch, kind, failure):
    conn, _, _ = database
    _, request, _, state = _visual_harness(database, monkeypatch)
    app = _visual_application(kind)
    created = _H['_preview_http_post'](app, request)
    assert created.status_code == 200
    first, before = created.json(), _stored(conn)
    _H['_no_author'](monkeypatch)
    if failure == 'stop_before_rpc':
        original_review = _H['review'].review_prepared_original
        async def stop_after_review(candidate):
            result = await original_review(candidate)
            app.state.piece_v2_runtime = {}
            return result
        monkeypatch.setattr(_H['review'], 'review_prepared_original', stop_after_review)
    elif failure == 'stop_after_commit':
        state['visual_after_commit'] = lambda: setattr(app.state, 'piece_v2_runtime', {})
    else:
        state['visual_lose_ack'] = True
    failed = _visual_patch(app, first)
    assert failed.status_code == 503
    assert failed.json() == {'code': 'PIECE_TEMPORARILY_UNAVAILABLE'
        if failure == 'lost_ack' else 'PIECE_FEATURE_DISABLED'}
    assert failed.headers['cache-control'] == 'no-store'
    assert _B5['PRIVATE'] not in failed.text and first['piece_text'] not in failed.text
    committed = int(failure != 'stop_before_rpc')
    stored = _stored(conn)
    assert stored['preview_revision'] == stored['row_version'] == 1 + committed
    assert stored['piece_text'] == before['piece_text']
    assert stored['expires_at'] == before['expires_at']
    if not committed:
        assert stored == before
    replay = _H['_preview_http_post'](_visual_application(kind), request)
    assert replay.status_code == 200
    value = replay.json()
    assert value['preview_id'] == first['preview_id']
    assert value['preview_revision'] == 1 + committed
    assert value['visual_recipe'] == stored['visual_recipe']
    assert value['visual_recipe_hash'] == stored['visual_recipe_hash']
    assert value['piece_text'] == first['piece_text']
    assert _stored(conn) == stored
    assert state['visual_rpc'] == committed
    assert state['authors'] == state['http_rpc'] == 1
    assert state['actual_reviews'] == 2
    assert _B5['_B4']['_used'](conn) == 0


@pytest.mark.parametrize('kind', ['preview', 'shared'])
def test_composed_owner_reads_persisted_private_public_pages_without_generation(
        database, monkeypatch, kind):
    """Persist synthetic artifacts through real SQL/projection; Auth/HTTP are doubles."""
    import api_piece_v2 as api
    from cocolon_meaning_experience_engine.engine import MeaningExperienceEngine
    from piece_v2_source_adapter import PieceSavedSourceAdapter
    from piece_v2_runtime_control import PIECE_FEATURE_NAMES, piece_feature_flags_for_app
    h = runpy.run_path(str(Path(__file__).parents[1] / 'test_b07_piece_v2_owner_api.py'))
    conn, _, _ = database
    private = h['_native_save'](conn, visibility='private')
    public = h['_native_save'](conn, visibility='public')
    unsaved = h['_B5']['_issue'](conn, key='unsaved-owner-read')
    # The saved artifact remains readable without any source tables and even
    # when current entitlement cannot be resolved. No preview renderer/TTL.
    conn.execute("UPDATE public.profiles SET subscription_tier='unknown'")
    state = {'handler': None}
    h['_native_connect'](state, database)
    reads = []
    async def load(path, *, params, timeout):
        assert path == '/rest/v1/piece_records' and timeout == 8.0
        assert not (h['_FORBIDDEN_SELECT'] & set(params['select'].split(',')))
        reads.append(deepcopy(params))
        return state['handler'](params)
    async def verify(authorization):
        assert authorization in ('Bearer synthetic-owner', 'Bearer synthetic-viewer')
        return h['VIEWER'] if authorization.endswith('viewer') else h['OWNER']
    def forbidden(*args, **kwargs):
        pytest.fail('saved read may not author, inspect source/tier or write')
    monkeypatch.setattr(api, '_verify_bearer', verify)
    monkeypatch.setattr(supabase_client, 'sb_get', load)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', forbidden)
    monkeypatch.setattr(MeaningExperienceEngine, 'generate', forbidden)
    monkeypatch.setattr(PieceSavedSourceAdapter, 'resolve_original_handoff', forbidden)
    settings = dict(owner_read_requested=True, owner_read_ready=True)
    app = shared.create_application(piece_preview_configuration=settings) if kind == 'shared' else (
        create_piece_preview_application(**settings))
    assert piece_feature_flags_for_app(app) == {
        name: name == 'piece_v2_owner_read_enabled' for name in PIECE_FEATURE_NAMES}
    assert not hasattr(app.state, 'piece_preview_runtime')
    def get(path='history', *, params=None, viewer=False):
        async def call():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                        base_url='http://piece-test.invalid') as client:
                return await client.get('/emotion/piece/' + path, params=params,
                    headers={'Authorization': 'Bearer synthetic-viewer' if viewer else 'Bearer synthetic-owner'})
        return asyncio.run(call())
    before = h['_native_state'](conn)
    expected = sorted([private, public], key=lambda row: (row['saved_at'], row['id']), reverse=True)
    first = get(params={'limit': '1'})
    assert first.status_code == 200 and first.json()['next_cursor']
    second = get(params={'limit': '1', 'cursor': first.json()['next_cursor']})
    assert second.status_code == 200 and second.json()['next_cursor'] is None
    for page, row in zip([first, second], expected):
        assert len(page.json()['items']) == 1
        h['_detail'](page.json()['items'][0], row)
        for identity in (row['id'], row['public_id']):
            detail = get(identity)
            assert detail.status_code == 200
            h['_detail'](detail.json(), row)
            assert detail.headers['cache-control'] == 'no-store'
            if kind == 'shared':
                assert detail.headers['x-cocolon-contract-id'] == 'emotion.piece.detail.v2'
    if kind == 'shared':
        assert first.headers['x-cocolon-contract-id'] == 'emotion.piece.history.v2'
    assert get(viewer=True).json()['items'] == []
    for row in (private, public):
        hidden = get(row['id'], viewer=True)
        assert hidden.status_code == 404 and hidden.json() == {'code': 'PIECE_NOT_FOUND'}
    assert get(unsaved['preview_id']).status_code == 404
    assert h['_native_state'](conn) == before

    # Stop after SQL returned the saved body. The HTTP boundary must suppress
    # that body, and subsequent reads must stop before database IO.
    original_handler = state['handler']
    def stop_after_read(params):
        result = original_handler(params)
        app.state.piece_v2_runtime['ready']['piece_v2_owner_read_enabled'] = False
        return result
    state['handler'] = stop_after_read
    stopped = get(private['id'])
    assert stopped.status_code == 503 and stopped.json() == {'code': 'PIECE_FEATURE_DISABLED'}
    assert private['piece_text'] not in stopped.text
    count = len(reads)
    assert get().status_code == 503 and len(reads) == count
    assert h['_native_state'](conn) == before


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('outcome', ['success', 'lost_ack', 'stop_after_commit'])
def test_composed_owner_delete_purges_and_recovers_same_receipt_without_quota_refund(
        database, monkeypatch, kind, outcome):
    """Real SQL purge/replay; saved artifacts, bearer and PostgREST are synthetic."""
    import api_piece_v2 as api
    from cocolon_meaning_experience_engine.engine import MeaningExperienceEngine
    from piece_v2_source_adapter import PieceSavedSourceAdapter
    from piece_v2_runtime_control import PIECE_FEATURE_NAMES, piece_feature_flags_for_app
    h = runpy.run_path(str(Path(__file__).parents[1] / 'test_b07_piece_v2_owner_api.py'))
    conn, pg, _ = database
    row = h['_native_save'](conn, visibility='public')
    b4 = _B5['_B4']
    b2 = b4['_B2']
    b2['_insert'](conn, 'piece_record_metrics', dict(piece_id=row['id']))
    b2['_insert'](conn, 'piece_record_reads', dict(piece_id=row['id'], viewer_user_id=b4['_VIEWER']))
    b2['_insert'](conn, 'piece_record_resonances', dict(piece_id=row['id'],
        owner_user_id=b4['_OWNER'], viewer_user_id=b4['_VIEWER']))
    legacy = b2['_legacy_identity'](conn)
    quota = conn.execute('SELECT to_jsonb(q) FROM public.piece_quota_consumptions q').fetchall()
    assert b4['_used'](conn) == 1
    # Deletion has no source/current tier/renderer dependency.
    conn.execute("UPDATE public.profiles SET subscription_tier='unknown'")
    settings = dict(owner_read_requested=True, owner_read_ready=True,
                    owner_delete_requested=True, owner_delete_ready=True)
    app = shared.create_application(piece_preview_configuration=settings) if kind == 'shared' else (
        create_piece_preview_application(**settings))
    assert piece_feature_flags_for_app(app) == {
        name: name in ('piece_v2_owner_read_enabled', 'piece_v2_delete_enabled')
        for name in PIECE_FEATURE_NAMES}
    assert not hasattr(app.state, 'piece_preview_runtime')
    state = {'handler': None, 'rpc': [], 'failure': None, 'reads': 0}
    h['_native_connect'](state, database)
    async def verify(authorization):
        assert authorization in ('Bearer synthetic-owner', 'Bearer synthetic-viewer')
        return h['VIEWER'] if authorization.endswith('viewer') else h['OWNER']
    async def load(path, *, params, timeout):
        assert path == '/rest/v1/piece_records' and timeout == 8.0
        state['reads'] += 1
        return state['handler'](params)
    async def rpc(name, args, *, timeout):
        assert name == 'piece_delete_v2' and timeout == 8.0
        state['rpc'].append(deepcopy(args))
        try:
            value = b4['_rpc'](conn, name, args)
        except pg.Error as exc:
            return httpx.Response(400, json={'code': exc.sqlstate,
                'message': exc.diag.message_primary, 'details': 'SYNTHETIC PRIVATE'})
        if state['failure'] == 'lost_ack':
            raise httpx.ReadTimeout('SYNTHETIC PRIVATE')
        if state['failure'] == 'stop_after_commit':
            app.state.piece_v2_runtime['ready']['piece_v2_delete_enabled'] = False
        return httpx.Response(200, json=value)
    def forbidden(*args, **kwargs):
        pytest.fail('saved deletion must not generate or reread its source')
    monkeypatch.setattr(api, '_verify_bearer', verify)
    monkeypatch.setattr(supabase_client, 'sb_get', load)
    monkeypatch.setattr(supabase_client, 'sb_post_rpc', rpc)
    monkeypatch.setattr(MeaningExperienceEngine, 'generate', forbidden)
    monkeypatch.setattr(PieceSavedSourceAdapter, 'resolve_original_handoff', forbidden)
    def call(method='DELETE', *, identity=None, owner='owner', version=None, key='synthetic-owner-delete'):
        async def request():
            options = dict(headers={'Authorization': 'Bearer synthetic-' + owner,
                                    'Idempotency-Key': key})
            if method == 'DELETE':
                options['json'] = {'expected_row_version': row['row_version'] if version is None else version}
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                        base_url='http://piece-test.invalid') as client:
                return await client.request(method, '/emotion/piece/' + (identity or row['public_id']), **options)
        return asyncio.run(request())
    def error(response, status, code):
        assert response.status_code == status and response.json() == {'code': code}
        assert response.headers['cache-control'] == 'no-store'
        assert row['piece_text'] not in response.text and 'SYNTHETIC PRIVATE' not in response.text
    for stopped_flag in ('piece_v2_owner_read_enabled', 'piece_v2_delete_enabled'):
        app.state.piece_v2_runtime['ready'][stopped_flag] = False
        error(call(), 503, 'PIECE_FEATURE_DISABLED')
        assert state['rpc'] == [] and state['reads'] == 0
        app.state.piece_v2_runtime['ready'][stopped_flag] = True
    error(call(owner='viewer'), 404, 'PIECE_NOT_FOUND')
    error(call(version=row['row_version'] - 1), 409, 'PIECE_CONFLICT')
    assert conn.execute('SELECT count(*) FROM public.piece_records').fetchone() == (1,)
    assert conn.execute('SELECT count(*) FROM public.piece_delete_receipts').fetchone() == (0,)
    state['rpc'].clear()
    state['failure'] = outcome
    deleted = call()
    assert len(state['rpc']) == 1 and state['reads'] == 0
    if outcome == 'success':
        assert deleted.status_code == 200 and deleted.json()['idempotency_replayed'] is False
    else:
        error(deleted, 503, 'PIECE_FEATURE_DISABLED' if outcome == 'stop_after_commit'
              else 'PIECE_TEMPORARILY_UNAVAILABLE')
    if kind == 'shared':
        assert deleted.headers['x-cocolon-contract-id'] == 'emotion.piece.delete.v2'
    for table in ('piece_records', 'piece_record_metrics', 'piece_record_reads', 'piece_record_resonances'):
        assert conn.execute('SELECT count(*) FROM public.' + table).fetchone() == (0,)
    receipt_id = conn.execute('SELECT receipt_id::text FROM public.piece_delete_receipts').fetchone()[0]
    if outcome == 'stop_after_commit':
        error(call(), 503, 'PIECE_FEATURE_DISABLED')
        assert len(state['rpc']) == 1
    error(call('GET'), 404, 'PIECE_NOT_FOUND')
    assert call('GET', identity='history').json()['items'] == []
    # Only an explicit same-key retry recovers the committed terminal receipt.
    state['failure'] = None
    app.state.piece_v2_runtime['ready']['piece_v2_delete_enabled'] = True
    replay = call(identity=row['id'])
    assert replay.status_code == 200
    assert replay.json() == dict(piece_id=row['id'], receipt_id=receipt_id,
                                 outcome='succeeded', idempotency_replayed=True)
    assert len(state['rpc']) == 2 and state['rpc'][0] == state['rpc'][1]
    error(call(owner='viewer'), 404, 'PIECE_NOT_FOUND')
    error(call(key='different-delete-key'), 404, 'PIECE_NOT_FOUND')
    assert conn.execute('SELECT count(*) FROM public.piece_delete_receipts').fetchone() == (1,)
    assert conn.execute('SELECT to_jsonb(q) FROM public.piece_quota_consumptions q').fetchall() == quota
    assert b4['_used'](conn) == 1 and b2['_legacy_identity'](conn) == legacy


@pytest.mark.parametrize('kind', ['preview', 'shared'])
@pytest.mark.parametrize('tier,count,limit', [('free', 5, 5), ('plus', 2, 30), ('premium', 7, None)])
def test_composed_quota_reads_real_usage_and_matches_preview_without_writing(
        database, monkeypatch, kind, tier, count, limit):
    conn, _, _ = database
    _, _, request, _, state = _H['_preview_http_harness'](database, monkeypatch, tier=tier)
    b4 = _B5['_B4']
    b4['_seed_usage'](conn, count)
    legacy = b4['_B2']['_legacy_identity'](conn)
    app = _visual_application(kind)
    def get():
        async def call():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                        base_url='http://piece-test.invalid') as client:
                return await client.get('/emotion/piece/quota',
                                        headers={'Authorization': _B5['AUTH']})
        return asyncio.run(call())
    def snapshot():
        return tuple(conn.execute('SELECT to_jsonb(r) FROM public.' + table + ' r ORDER BY 1').fetchall()
                     for table in ('piece_records', 'piece_quota_consumptions', 'profiles'))
    before = snapshot()
    response = get()
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    if kind == 'shared':
        assert response.headers['x-cocolon-contract-id'] == 'emotion.piece.quota.v2'
    quota = response.json()
    assert quota == dict(contract_version='piece.quota_consumption.v1', subscription_tier=tier,
        month_key=conn.execute("SELECT to_char(statement_timestamp() AT TIME ZONE 'Asia/Tokyo','YYYY-MM')").fetchone()[0],
        save_limit=limit, saved_count=count, remaining_count=None if limit is None else max(0, limit-count),
        can_save=limit is None or count < limit)
    assert snapshot() == before
    assert state['quota_rpc'] == 1 and state['authors'] == state['http_rpc'] == 0
    assert not state['reads'] and not state['posts']
    from piece_v2_runtime_control import piece_feature_flags_for_app
    assert piece_feature_flags_for_app(app)['piece_v2_save_enabled'] is False

    # Preview and the dedicated GET expose the same saved-use display. An
    # exhausted quota does not prevent preview, and neither operation saves.
    preview = _H['_preview_http_post'](app, request)
    assert preview.status_code == 200 and preview.json()['quota'] == quota
    assert b4['_used'](conn) == count
    after_preview = snapshot()
    assert get().json() == quota and snapshot() == after_preview
    b4['_seed_usage'](conn, 1)
    before_fresh = snapshot()
    assert get().json()['saved_count'] == count + 1
    assert snapshot() == before_fresh
    assert state['quota_rpc'] == 4 and state['authors'] == state['http_rpc'] == 1
    assert b4['_B2']['_legacy_identity'](conn) == legacy


@pytest.mark.parametrize('kind', ['preview', 'shared'])
def test_composed_quota_missing_rpc_is_unavailable_without_legacy_fallback(
        database, monkeypatch, kind):
    conn, _, _ = database
    _, _, _, _, state = _H['_preview_http_harness'](database, monkeypatch)
    conn.execute('DROP FUNCTION public.piece_read_quota_v2(uuid)')
    app = _visual_application(kind)
    async def call():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                    base_url='http://piece-test.invalid') as client:
            return await client.get('/emotion/piece/quota', headers={'Authorization': _B5['AUTH']})
    response = asyncio.run(call())
    assert response.status_code == 503 and response.json() == {'code': 'PIECE_TEMPORARILY_UNAVAILABLE'}
    assert response.headers['cache-control'] == 'no-store'
    assert state['quota_rpc'] == 1 and state['authors'] == state['http_rpc'] == 0
    assert not state['reads'] and not state['posts']
    assert conn.execute('SELECT count(*) FROM public.piece_records').fetchone() == (0,)
    assert _B5['_B4']['_used'](conn) == 0
