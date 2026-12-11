"""B7 owner history/detail through ASGI, shared HTTP client and native SQL.

Authentication and the PostgREST HTTP envelope are synthetic. Native cases
issue and save admitted synthetic previews with real candidate M4 functions in
B4's explicitly acknowledged disposable PostgreSQL database. No production
registration, real Auth, safety issuer, source author, or device is claimed.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
import runpy
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException

_B6 = runpy.run_path(str(Path(__file__).with_name('test_b06_piece_v2_save_api.py')))
_B4, _B5, _ROOT = _B6['_B4'], _B6['_B5'], _B6['_ROOT']
database = _B6['database']
OWNER, VIEWER = _B6['OWNER'], _B6['VIEWER']
PRIVATE = 'SYNTHETIC_PRIVATE_SOURCE_OR_PROVIDER_DIAGNOSTIC'
_DETAIL_FIELDS = {'api_contract_version', 'piece_contract_version', 'piece_id', 'public_id',
    'lifecycle_status', 'visibility_scope', 'row_version', 'saved_at', 'format_type',
    'piece_text', 'piece_text_hash', 'content_payload', 'content_payload_hash', 'content_status',
    'visual_recipe', 'visual_recipe_hash', 'renderer_version', 'export_contract_version',
    'render_interface_version', 'render_reproducibility_version'}
_FORBIDDEN_SELECT = {'source_input_id', 'source_input_version', 'source_input_bundle_commitment',
    'source_lineage', 'save_idempotency_key_hash', 'preview_request_hash', 'preview_eligible_formats'}


def _row(*, owner=OWNER, stamp='2026-10-06T00:00:00+00:00', state='saved', fmt='short_essay'):
    row = _B6['_row']('premium', fmt=fmt)
    row.update(owner_user_id=owner, public_id='piece:'+row['id'], lifecycle_status=state,
        expires_at=None, row_version=2, saved_at=stamp, source_input_id=PRIVATE,
        renderer_version='synthetic-test-renderer.v1',
        export_contract_version='piece.export_contract.v1',
        render_interface_version='piece.render_interface.v1',
        render_reproducibility_version='piece.render_reproducibility.v1')
    return row


def _stamp(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def _boundary(params):
    expression = params.get('or')
    if expression is None:
        return None
    # This translates the observed PostgREST keyset predicate, not the opaque
    # client cursor. The database below performs the actual ordering/filter.
    comparison = 'gt' if params['order'] == 'saved_at.asc,id.asc' else 'lt'
    match = re.fullmatch(
        rf'\(saved_at\.{comparison}\.([^,]+),and\(saved_at\.eq\.([^,]+),id\.{comparison}\.([0-9a-f-]+)\)\)',
        expression,
    )
    assert match and match[1] == match[2]
    return match[1], match[3]


def _memory_rows(rows, params):
    rows = [r for r in rows if r['owner_user_id'] == params['owner_user_id'][3:]
        and r['lifecycle_status'] == 'saved']
    if 'visibility_scope' in params:
        assert params['visibility_scope'] == 'eq.public'
        rows = [r for r in rows if r['visibility_scope'] == 'public']
    if 'visual_recipe->theme->>theme_id' in params:
        themes = params['visual_recipe->theme->>theme_id'].removeprefix('in.(').removesuffix(')').split(',')
        rows = [r for r in rows if r['visual_recipe']['theme']['theme_id'] in themes]
    if 'visual_recipe->font_style->>font_style_id' in params:
        assert params['visual_recipe->font_style->>font_style_id'] == 'eq.system_readable'
        assert params['visual_recipe->font_style->>text_color_id'] == 'is.null'
        rows = [r for r in rows if r['visual_recipe']['font_style']['font_style_id'] == 'system_readable'
                and 'text_color_id' not in r['visual_recipe']['font_style']]
    if 'visual_recipe->font_style->>text_alignment' in params:
        assert params['visual_recipe->font_style->>text_alignment'] == 'is.null'
        rows = [r for r in rows if 'text_alignment' not in r['visual_recipe']['font_style']]
    if 'visual_recipe->font_style->>text_size' in params:
        assert params['visual_recipe->font_style->>text_size'] == 'is.null'
        rows = [r for r in rows if 'text_size' not in r['visual_recipe']['font_style']]
    if 'visual_recipe->theme->>background_style' in params:
        assert params['visual_recipe->theme->>background_style'] == 'is.null'
        rows = [r for r in rows if 'background_style' not in r['visual_recipe']['theme']]
    if 'and' in params:
        filters = {
            ('or(visual_recipe->>aspect_ratio.eq.4:5,'
             'visual_recipe->branding->>branding_mode.neq.required_small)'):
                lambda r: (r['visual_recipe']['aspect_ratio'] == '4:5'
                           or r['visual_recipe']['branding']['branding_mode'] != 'required_small'),
            'or(visual_recipe->theme->>background_style.is.null,visual_recipe->theme->>background_style.eq.gradient)':
                lambda r: r['visual_recipe']['theme'].get('background_style') in (None, 'gradient'),
            'or(visual_recipe->theme->>background_style.is.null,visual_recipe->theme->>background_style.neq.floral_pattern)':
                lambda r: r['visual_recipe']['theme'].get('background_style') != 'floral_pattern',
            ('or(visual_recipe->font_style->>text_size.is.null,'
             'visual_recipe->font_style->>text_size.not.in.(small_expanded,large_expanded))'):
                lambda r: r['visual_recipe']['font_style'].get('text_size') not in ('small_expanded', 'large_expanded'),
            'or(visual_recipe->font_style->>text_alignment.is.null,visual_recipe->font_style->>text_alignment.neq.right)':
                lambda r: r['visual_recipe']['font_style'].get('text_alignment') != 'right',
        }
        for condition in re.split(r'(?<=\)),(?=or\()', params['and'][1:-1]):
            rows = list(filter(filters[condition], rows))
    for field in ('frame_style', 'accent_style'):
        key = 'visual_recipe->theme->>' + field
        if key in params:
            assert params[key] == 'is.null'
            rows = [r for r in rows if field not in r['visual_recipe']['theme']]
    for section, field in (('theme', 'background_color'), ('font_style', 'text_color'),
                           ('font_style', 'line_spacing'), ('font_style', 'paragraph_spacing'),
                           ('font_style', 'content_margin'), ('font_style', 'text_position')):
        key = f'visual_recipe->{section}->>{field}'
        if key in params:
            assert params[key] == 'is.null'
            rows = [r for r in rows if field not in r['visual_recipe'][section]]
    if 'not.and' in params:
        assert params['not.and'] == ('(visual_recipe->theme->>theme_id.eq.quiet_night,'
            'visual_recipe->branding->>branding_mode.eq.required_small)')
        rows = [r for r in rows if not (r['visual_recipe']['theme']['theme_id'] == 'quiet_night'
            and r['visual_recipe']['branding']['branding_mode'] == 'required_small')]
    if 'id' in params:
        rows = [r for r in rows if r['id'] == params['id'][3:]]
    else:
        oldest = params['order'] == 'saved_at.asc,id.asc'
        def key(row):
            return _stamp(row['saved_at']), row['id']
        rows = sorted(rows, key=key, reverse=not oldest)
        boundary = _boundary(params)
        if boundary:
            anchor = _stamp(boundary[0]), boundary[1]
            rows = [r for r in rows if (anchor < key(r) if oldest else key(r) < anchor)]
    columns = params['select'].split(',')
    return [{k: r[k] for k in columns} for r in rows[:int(params['limit'])]]


@pytest.fixture
def harness(monkeypatch):
    import api_piece_v2 as api
    import supabase_client as shared
    from piece_v2_source_adapter import PieceSavedSourceAdapter
    from cocolon_meaning_experience_engine.engine import MeaningExperienceEngine
    state = {'rows': [_row()], 'reads': [], 'auth': [], 'handler': None,
        'verified': OWNER, 'auth_error': None}
    async def verify(authorization):
        state['auth'].append(authorization)
        if state['auth_error']:
            raise state['auth_error']
        if authorization not in ('Bearer synthetic-owner', 'Bearer synthetic-viewer'):
            raise HTTPException(401, PRIVATE)
        return VIEWER if authorization.endswith('viewer') else state['verified']
    def no_author(*args, **kwargs):
        pytest.fail('an owner read must not author a replacement Piece')
    async def no_source(*args, **kwargs):
        pytest.fail('an owner read must not re-read the original source or current tier')
    monkeypatch.setattr(api, '_verify_bearer', verify)
    monkeypatch.setattr(MeaningExperienceEngine, 'generate', no_author)
    monkeypatch.setattr(PieceSavedSourceAdapter, 'resolve_original_handoff', no_source)
    monkeypatch.setattr(shared, 'SUPABASE_URL', 'https://piece.invalid')
    monkeypatch.setattr(shared, 'SUPABASE_SERVICE_ROLE_KEY', 'synthetic-service-only')
    app = FastAPI(); app.include_router(api.router)
    from piece_v2_runtime_control import PIECE_FEATURE_NAMES
    app.state.piece_v2_runtime = {
        'requested': dict.fromkeys(PIECE_FEATURE_NAMES, True),
        'ready': dict.fromkeys(PIECE_FEATURE_NAMES, True)}
    state['app'] = app
    def upstream(request):
        assert request.method == 'GET', 'history/detail must not issue writes'
        assert request.url.path == '/rest/v1/piece_records'
        assert request.headers['authorization'] == 'Bearer synthetic-service-only'
        assert request.headers['apikey'] == 'synthetic-service-only'
        assert request.extensions['timeout']['read'] == 8.0
        params = dict(request.url.params)
        assert params['owner_user_id'].startswith('eq.')
        assert params['lifecycle_status'] == 'eq.saved'
        assert not (_FORBIDDEN_SELECT & set(params['select'].split(',')))
        assert '*' not in params['select']
        if 'id' in params:
            assert params['limit'] == '2'
        else:
            assert params['order'] in ('saved_at.desc,id.desc', 'saved_at.asc,id.asc')
            assert 'offset' not in params
        state['reads'].append(params)
        if state['handler']:
            return state['handler'](params)
        return httpx.Response(200, json=_memory_rows(state['rows'], params))
    def call(path='history', *, query=None, headers=None):
        async def run():
            async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as backend:
                async def client(): return backend
                monkeypatch.setattr(shared, 'get_async_client', client)
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                    base_url='https://test.invalid') as http:
                    return await http.get('/emotion/piece/'+path, params=query,
                        headers={'Authorization':'Bearer synthetic-owner'} if headers is None else headers)
        return asyncio.run(run())
    return call, state


def _error(response, status, code):
    assert response.status_code == status and response.json() == {'code': code}
    assert response.headers['cache-control'] == 'no-store'
    assert PRIVATE not in response.text


def _detail(payload, row):
    assert set(payload) == _DETAIL_FIELDS
    assert payload['api_contract_version'] == 'piece.api.v2'
    assert payload['piece_contract_version'] == 'piece.record.v2'
    assert payload['piece_id'] == row['id'] and payload['public_id'] == 'piece:'+row['id']
    assert _stamp(payload['saved_at']) == _stamp(row['saved_at'])
    assert payload['content_status'] == row['safety_state']
    for key in _DETAIL_FIELDS - {'api_contract_version','piece_id','saved_at','content_status'}:
        assert payload[key] == row[key]
    assert PRIVATE not in str(payload)


def test_history_is_owner_only_saved_and_returns_exact_persisted_artifacts(harness):
    call, state = harness
    private, public = state['rows'][0], _row(stamp='2026-10-05T00:00:00+00:00')
    public['visibility_scope'] = 'public'; public['safety_state'] = 'adjusted'
    state['rows'] += [public, _row(owner=VIEWER), _row(state='preview_draft')]
    response = call()
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    body = response.json()
    assert set(body) == {'api_contract_version', 'items', 'next_cursor'}
    assert body['api_contract_version'] == 'piece.api.v2' and body['next_cursor'] is None
    assert len(body['items']) == 2
    _detail(body['items'][0], private); _detail(body['items'][1], public)
    assert state['reads'][0]['owner_user_id'] == 'eq.'+OWNER
    assert state['reads'][0]['limit'] == '21'


@pytest.mark.parametrize('public_form', [False, True])
def test_detail_accepts_piece_identity_and_authenticates_every_repeat(harness, public_form):
    call, state = harness; row = state['rows'][0]
    path = ('piece:' if public_form else '')+row['id']
    for _ in range(2):
        response = call(path)
        assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
        _detail(response.json(), row)
    assert state['auth'] == ['Bearer synthetic-owner']*2
    assert [p['id'] for p in state['reads']] == ['eq.'+row['id']]*2


@pytest.mark.parametrize('headers', [{}, {'Authorization':'Basic invalid'},
    [('Authorization','Bearer synthetic-owner'),('Authorization','Bearer synthetic-viewer')]])
def test_read_auth_is_required_before_backend_access(harness, headers):
    call, state = harness
    _error(call(headers=headers), 401, 'PIECE_AUTH_REQUIRED')
    assert state['reads'] == []


@pytest.mark.parametrize('query', [{'limit':'0'}, {'limit':'101'}, {'limit':'1.5'},
    {'limit':'not-a-number'}, [('limit','1'),('limit','2')], {'user_id':VIEWER},
    {'cursor':PRIVATE}, [('cursor','a'),('cursor','b')], {'posted_only':'yes'},
    [('posted_only','1'),('posted_only','true')], {'sort':'newest'}, {'sort':''}, [('sort','latest'),('sort','oldest')]])
def test_history_rejects_untrusted_query_before_backend_read(harness, query):
    call, state = harness
    _error(call(query=query), 400, 'PIECE_REQUEST_INVALID')
    assert state['reads'] == []


def test_detail_query_and_invalid_id_remain_body_free(harness):
    call, state = harness
    _error(call(state['rows'][0]['id'], query={'user_id':VIEWER}), 400, 'PIECE_REQUEST_INVALID')
    _error(call('not-a-uuid-'+PRIVATE), 404, 'PIECE_NOT_FOUND')
    assert state['reads'] == []


def test_empty_owner_history_has_no_cursor(harness):
    call, state = harness; state['rows'] = []
    response = call()
    assert response.status_code == 200
    assert response.json() == {'api_contract_version':'piece.api.v2','items':[],'next_cursor':None}


@pytest.mark.parametrize('kind', ['other-owner', 'preview', 'missing'])
def test_inaccessible_detail_is_always_concealed_404(harness, kind):
    call, state = harness; row = state['rows'][0]
    if kind == 'other-owner': row['owner_user_id'] = VIEWER
    elif kind == 'preview': row['lifecycle_status'] = 'preview_draft'
    else: state['rows'] = []
    _error(call(row['id']), 404, 'PIECE_NOT_FOUND')


@pytest.mark.parametrize('changed', [
    {'piece_text':PRIVATE}, {'content_payload_hash':'a'*64}, {'visual_recipe_hash':'b'*64},
    {'safety_state':'unavailable'}, {'public_id':'piece:'+str(uuid4())},
    {'saved_at':PRIVATE}, {'row_version':True}, {'renderer_version':''},
    {'export_contract_version':'unsupported'},
])
def test_corrupt_stored_artifact_never_returns_partial_content(harness, changed):
    call, state = harness
    state['rows'][0].update(changed)
    _error(call(state['rows'][0]['id']), 503, 'PIECE_TEMPORARILY_UNAVAILABLE')


@pytest.mark.parametrize('status,payload', [(404,{'message':PRIVATE}), (401,{'message':PRIVATE}),
    (500,{'message':PRIVATE}), (200,{'piece_text':PRIVATE}), (200,[None])])
def test_untrusted_backend_envelope_is_private_unavailable(harness, status, payload):
    call, state = harness
    state['handler'] = lambda _: httpx.Response(status, json=payload)
    _error(call(), 503, 'PIECE_TEMPORARILY_UNAVAILABLE')
    assert len(state['reads']) == 1


def test_transport_failure_uses_shared_bounded_read_retry_without_public_leak(harness, monkeypatch):
    call, state = harness
    monkeypatch.setenv('SUPABASE_HTTP_RETRY_COUNT', '1')
    monkeypatch.setenv('SUPABASE_HTTP_RETRY_BACKOFF_SECONDS', '0.1')
    def fail(_): raise httpx.ReadTimeout(PRIVATE)
    state['handler'] = fail
    _error(call(), 503, 'PIECE_TEMPORARILY_UNAVAILABLE')
    assert len(state['reads']) == 2


def test_history_rejects_backend_owner_leak_and_bad_order_as_a_whole(harness):
    call, state = harness
    a, b = state['rows'][0], _row(stamp='2026-10-05T00:00:00+00:00')
    state['rows'] = [a, b]
    for failure in ('owner', 'order'):
        def corrupt(params):
            rows = _memory_rows(state['rows'], params)
            if failure == 'owner': rows[1]['owner_user_id'] = VIEWER
            else: rows.reverse()
            return httpx.Response(200, json=rows)
        state['handler'] = corrupt
        _error(call(), 503, 'PIECE_TEMPORARILY_UNAVAILABLE')


def test_cursor_is_owner_bound_and_continuation_reauthenticates(harness):
    call, state = harness; state['rows'].append(_row(stamp='2026-10-05T00:00:00+00:00'))
    first = call(query={'limit':'1'})
    assert first.status_code == 200
    cursor = first.json()['next_cursor']
    assert isinstance(cursor, str) and cursor
    read_count = len(state['reads'])
    _error(call(query={'limit':'1','cursor':cursor}, headers={'Authorization':'Bearer synthetic-viewer'}),
        400, 'PIECE_REQUEST_INVALID')
    assert len(state['reads']) == read_count
    next_page = call(query={'limit':'1','cursor':cursor})
    assert next_page.status_code == 200 and next_page.json()['next_cursor'] is None
    assert len(state['auth']) == 3


@pytest.mark.parametrize('posted_only', [False, True])
def test_oldest_history_paginates_at_the_true_start_and_keeps_cursor_scope(harness, posted_only):
    call, state = harness
    first_date = '2026-10-03T00:00:00+00:00'
    saved = [dict(_row(stamp=first_date), visibility_scope='public') for _ in range(2)]
    saved += [dict(_row(stamp='2026-10-04T00:00:00+00:00'), visibility_scope='public')]
    state['rows'] = [saved[2], _row(stamp='2026-10-02T00:00:00+00:00'), saved[1],
        _row(owner=VIEWER, stamp=first_date), _row(state='preview_draft', stamp=first_date), saved[0]]
    expected = sorted(saved if posted_only else [*saved, state['rows'][1]],
        key=lambda row: (_stamp(row['saved_at']), row['id']))
    visibility = {'posted_only': '1'} if posted_only else {}
    base = {'limit': '2', **visibility}
    latest_default = call(query=base)
    latest_explicit = call(query={**base, 'sort': 'latest'})
    assert latest_default.status_code == 200
    assert latest_explicit.json() == latest_default.json()
    assert [item['piece_id'] for item in latest_default.json()['items']] == [row['id'] for row in expected[-1:-3:-1]]
    assert state['reads'][-1]['order'] == 'saved_at.desc,id.desc'

    oldest = {**base, 'sort': 'oldest'}
    page = call(query=oldest)
    assert page.status_code == 200
    body = page.json()
    assert set(body) == {'api_contract_version', 'items', 'next_cursor'}
    assert [item['piece_id'] for item in body['items']] == [r['id'] for r in expected[:2]]
    assert state['reads'][-1]['order'] == 'saved_at.asc,id.asc'
    assert state['reads'][-1]['limit'] == '3'
    cursor = body['next_cursor']
    latest_cursor = latest_default.json()['next_cursor']
    assert cursor and latest_cursor and cursor != latest_cursor

    read_count = len(state['reads'])
    _error(call(query={**base, 'cursor': cursor}), 400, 'PIECE_REQUEST_INVALID')
    _error(call(query={**oldest, 'cursor': latest_cursor}), 400, 'PIECE_REQUEST_INVALID')
    _error(call(query={**oldest, 'cursor': cursor}, headers={'Authorization':'Bearer synthetic-viewer'}),
        400, 'PIECE_REQUEST_INVALID')
    wrong_mode = {'sort': 'oldest', 'cursor': cursor}
    if not posted_only:
        wrong_mode['posted_only'] = '1'
    _error(call(query=wrong_mode), 400, 'PIECE_REQUEST_INVALID')
    assert len(state['reads']) == read_count

    continuation = call(query={**oldest, 'cursor': cursor})
    assert continuation.status_code == 200
    assert continuation.json()['next_cursor'] is None
    assert [item['piece_id'] for item in continuation.json()['items']] == [r['id'] for r in expected[2:]]
    assert _boundary(state['reads'][-1])[1] == expected[1]['id']

    state['handler'] = lambda params: httpx.Response(200, json=list(reversed(_memory_rows(state['rows'], params))))
    _error(call(query=oldest), 503, 'PIECE_TEMPORARILY_UNAVAILABLE')


def test_posted_history_filters_before_keyset_limit_and_binds_cursor_to_mode(harness):
    call, state = harness
    private = [_row(stamp='2026-10-10T00:00:00+00:00') for _ in range(25)]
    posts = [dict(_row(), visibility_scope='public') for _ in range(3)]
    foreign_post = dict(_row(owner=VIEWER), visibility_scope='public')
    state['rows'] = [*private, *posts, foreign_post]
    expected = sorted(posts, key=lambda row: row['id'], reverse=True)
    query = {'limit': '2', 'posted_only': '1'}

    first = call(query=query)
    assert first.status_code == 200
    assert [item['piece_id'] for item in first.json()['items']] == [row['id'] for row in expected[:2]]
    assert state['reads'][-1]['visibility_scope'] == 'eq.public' and state['reads'][-1]['limit'] == '3'
    cursor = first.json()['next_cursor']
    assert cursor
    all_saved = call(query={'limit': '2'}).json()
    assert all(item['visibility_scope'] == 'private' for item in all_saved['items'])
    assert 'visibility_scope' not in state['reads'][-1]
    read_count = len(state['reads'])

    _error(call(query={'limit': '2', 'cursor': cursor}), 400, 'PIECE_REQUEST_INVALID')
    _error(call(query={**query, 'cursor': all_saved['next_cursor']}), 400, 'PIECE_REQUEST_INVALID')
    _error(call(query={**query, 'cursor': cursor}, headers={'Authorization':'Bearer synthetic-viewer'}),
           400, 'PIECE_REQUEST_INVALID')
    assert len(state['reads']) == read_count

    second = call(query={**query, 'posted_only': 'true', 'cursor': cursor})
    assert second.status_code == 200 and second.json()['next_cursor'] is None
    assert [item['piece_id'] for item in second.json()['items']] == [expected[2]['id']]
    assert _boundary(state['reads'][-1])[1] == expected[1]['id']


def test_posted_history_fails_closed_if_backend_returns_a_private_artifact(harness):
    call, state = harness
    state['handler'] = lambda params: httpx.Response(200, json=_memory_rows(
        state['rows'], {key: value for key, value in params.items() if key != 'visibility_scope'}))
    _error(call(query={'posted_only': '1'}), 503, 'PIECE_TEMPORARILY_UNAVAILABLE')


def _native_connect(state, database):
    conn, _, _ = database
    from psycopg import sql
    def handler(params):
        columns = params['select'].split(',')
        where = ['owner_user_id=%s', 'lifecycle_status=%s']
        values = [params['owner_user_id'][3:], params['lifecycle_status'][3:]]
        oldest = params.get('order') == 'saved_at.asc,id.asc'
        theme_key = 'visual_recipe->theme->>theme_id'
        if theme_key in params:
            assert params[theme_key] == 'in.(soft_paper,quiet_night)'
            where.append("visual_recipe->'theme'->>'theme_id' in (%s,%s)")
            values.extend(['soft_paper', 'quiet_night'])
        if 'not.and' in params:
            assert params['not.and'] == ('(visual_recipe->theme->>theme_id.eq.quiet_night,'
                'visual_recipe->branding->>branding_mode.eq.required_small)')
            where.append("not (visual_recipe->'theme'->>'theme_id'='quiet_night' and "
                "visual_recipe->'branding'->>'branding_mode'='required_small')")
        if 'and' in params:
            assert params['and'] == ('(or(visual_recipe->>aspect_ratio.eq.4:5,'
                                     'visual_recipe->branding->>branding_mode.neq.required_small))')
            where.append("(visual_recipe->>'aspect_ratio'='4:5' OR "
                         "visual_recipe->'branding'->>'branding_mode'<>'required_small')")
        if 'id' in params:
            where.append('id=%s'); values.append(params['id'][3:])
        else:
            boundary = _boundary(params)
            if boundary:
                op = '>' if oldest else '<'
                where.append(f'(saved_at,id){op}(%s::timestamptz,%s::uuid)')
                values.extend(boundary)
        values.append(int(params['limit']))
        direction = sql.SQL('ASC' if oldest else 'DESC')
        query = sql.SQL('SELECT to_jsonb(r) FROM (SELECT {} FROM public.piece_records '
            'WHERE {} ORDER BY saved_at {},id {} LIMIT %s) r').format(
            sql.SQL(',').join(sql.Identifier(k) for k in columns), sql.SQL(' AND '.join(where)), direction, direction)
        with conn.transaction():
            conn.execute('SET LOCAL ROLE service_role')
            rows = [r[0] for r in conn.execute(query, values).fetchall()]
        return httpx.Response(200, json=rows)
    state['handler'] = handler


def _native_save(conn, *, key=None, visibility='private'):
    key = key or str(uuid4())
    record = _B5['_record']()
    preview = _B5['_issue'](conn, record=record, key=key)
    row = dict(record, id=preview['preview_id'])
    _B4['_rpc'](conn, 'piece_save_v2', _B4['_args'](row, key=key, visibility=visibility))
    return conn.execute('SELECT to_jsonb(r) FROM public.piece_records r WHERE id=%s', (preview['preview_id'],)).fetchone()[0]


def _native_state(conn):
    return (conn.execute('SELECT to_jsonb(r) FROM public.piece_records r ORDER BY id').fetchall(),
        _B4['_used'](conn), conn.execute('SELECT count(*) FROM public.piece_quota_month_locks').fetchone(),
        conn.execute('SELECT count(*) FROM public.piece_delete_receipts').fetchone())


def test_native_issue_save_read_persists_after_tier_change_without_source(database, harness):
    conn, _, _ = database; call, state = harness
    row = _native_save(conn)
    # No emotions/Q2 source tables exist in this fixture. A saved owner read
    # remains available after a downgrade and preserves the saved visual recipe.
    conn.execute("UPDATE public.profiles SET subscription_tier='unknown'")
    _native_connect(state, database)
    before = _native_state(conn)
    detail = call(row['id']); history = call()
    assert detail.status_code == history.status_code == 200
    _detail(detail.json(), row); _detail(history.json()['items'][0], row)
    assert _native_state(conn) == before


def test_native_detail_and_history_reflect_visibility_and_physical_deletion(database, harness):
    conn, _, _ = database; call, state = harness
    row = _native_save(conn); _native_connect(state, database)
    changed = _B4['_rpc'](conn, 'piece_set_visibility_v2', {'p_owner_user_id':OWNER,
        'p_piece_id':row['id'], 'p_expected_row_version':row['row_version'], 'p_visibility_scope':'public'})
    detail = call(row['id']); history = call()
    assert detail.status_code == history.status_code == 200
    assert detail.json()['visibility_scope'] == history.json()['items'][0]['visibility_scope'] == 'public'
    assert detail.json()['row_version'] == changed['row_version']
    _B4['_rpc'](conn, 'piece_delete_v2', {'p_owner_user_id':OWNER, 'p_piece_id':row['id'],
        'p_expected_row_version':changed['row_version'], 'p_idempotency_key_hash':hashlib.sha256(b'delete').hexdigest()})
    _error(call(row['id']), 404, 'PIECE_NOT_FOUND')
    assert call().json()['items'] == [] and _B4['_used'](conn) == 1


@pytest.mark.parametrize('oldest', [False, True])
def test_native_history_keyset_handles_ties_deleted_boundary_and_new_head(database, harness, oldest):
    conn, _, _ = database; call, state = harness
    conn.execute("UPDATE public.profiles SET subscription_tier='premium'")
    rows = [_native_save(conn) for _ in range(5)]
    conn.execute("UPDATE public.piece_records SET saved_at='2026-10-05T00:00:00+00:00'")
    ids = sorted((r['id'] for r in rows), reverse=not oldest)
    query = {'limit': '2', **({'sort': 'oldest'} if oldest else {})}
    _native_connect(state, database)
    first = call(query=query)
    assert first.status_code == 200
    assert [r['piece_id'] for r in first.json()['items']] == ids[:2]
    cursor = first.json()['next_cursor']; assert cursor
    boundary = next(r for r in rows if r['id'] == ids[1])
    _B4['_rpc'](conn, 'piece_delete_v2', {'p_owner_user_id':OWNER, 'p_piece_id':boundary['id'],
        'p_expected_row_version':boundary['row_version'], 'p_idempotency_key_hash':hashlib.sha256(b'delete-boundary').hexdigest()})
    added = _native_save(conn)
    added_stamp = '2026-10-04T00:00:00+00:00' if oldest else '2026-10-06T00:00:00+00:00'
    conn.execute('UPDATE public.piece_records SET saved_at=%s WHERE id=%s', (added_stamp, added['id']))
    before = _native_state(conn)
    second = call(query={**query, 'cursor': cursor})
    assert second.status_code == 200
    assert [r['piece_id'] for r in second.json()['items']] == ids[2:4]
    third = call(query={**query, 'cursor': second.json()['next_cursor']})
    assert third.status_code == 200 and third.json()['next_cursor'] is None
    assert [r['piece_id'] for r in third.json()['items']] == ids[4:]
    assert _native_state(conn) == before


def test_native_other_owner_and_unsaved_record_cannot_be_read(database, harness):
    conn, _, _ = database; call, state = harness
    saved = _native_save(conn)
    preview = _B5['_issue'](conn, key='unsaved')
    _native_connect(state, database)
    _error(call(saved['id'], headers={'Authorization':'Bearer synthetic-viewer'}), 404, 'PIECE_NOT_FOUND')
    _error(call(preview['preview_id']), 404, 'PIECE_NOT_FOUND')
    assert call(headers={'Authorization':'Bearer synthetic-viewer'}).json()['items'] == []
    assert [r['piece_id'] for r in call().json()['items']] == [saved['id']]


def test_owner_routes_remain_unregistered_in_production():
    assert 'api_piece_v2' not in (_ROOT/'ai/services/ai_inference/app.py').read_text()


@pytest.mark.parametrize('kind', ['history', 'detail'])
def test_owner_read_default_off_and_auth_before_flags(harness, kind):
    call, s = harness
    s['app'].state.piece_v2_runtime = None
    path = 'history' if kind == 'history' else s['rows'][0]['id']
    _error(call(path, query={'private': PRIVATE}), 503, 'PIECE_FEATURE_DISABLED')
    assert s['reads'] == []
    _error(call(path, headers={}), 401, 'PIECE_AUTH_REQUIRED')


@pytest.mark.parametrize('kind', ['history', 'detail'])
def test_owner_recovery_reads_survive_all_other_flags_off(harness, kind):
    call, s = harness
    requested = s['app'].state.piece_v2_runtime['requested']
    requested.update(dict.fromkeys(requested, False))
    requested['piece_v2_owner_read_enabled'] = True
    path = 'history' if kind == 'history' else s['rows'][0]['id']
    assert call(path).status_code == 200
    assert len(s['reads']) == 1


@pytest.mark.parametrize('kind', ['history', 'detail'])
@pytest.mark.parametrize('upstream_error', [False, True])
def test_owner_read_stop_during_io_does_not_return_body(harness, monkeypatch, kind, upstream_error):
    call, s = harness
    # Preserve and explicitly pin the shared client's bounded GET retry.
    monkeypatch.setenv('SUPABASE_HTTP_RETRY_COUNT', '1')
    def stop(params):
        s['app'].state.piece_v2_runtime['ready']['piece_v2_owner_read_enabled'] = False
        if upstream_error:
            raise httpx.ReadTimeout(PRIVATE)
        return httpx.Response(200, json=s['rows'])
    s['handler'] = stop
    path = 'history' if kind == 'history' else s['rows'][0]['id']
    _error(call(path), 503, 'PIECE_FEATURE_DISABLED')
    reads = 2 if upstream_error else 1
    assert len(s['reads']) == reads
    assert s['rows'][0]['piece_text'] not in call(path).text
    assert len(s['reads']) == reads


def test_legacy_palette_filters_before_history_pagination_and_detail_export(harness):
    from piece_v2_contract import canonical_sha256_hex
    from piece_v2_visual import build_visual_recipe

    call, state = harness
    old_rows = [_row(stamp=f'2026-10-{i:02d}T00:00:00+00:00') for i in range(1, 22)]
    expanded = _row(stamp='2026-10-23T00:00:00+00:00')
    recipe = build_visual_recipe(expanded['format_type'], tier='premium',
        language=expanded['content_payload']['language'], theme='ocean_ice')
    expanded.update(visual_recipe=recipe, visual_recipe_hash=canonical_sha256_hex(recipe))
    state['rows'] = old_rows + [expanded]

    first = call().json()
    assert [item['piece_id'] for item in first['items']] == [row['id'] for row in old_rows[:0:-1]]
    assert first['next_cursor']
    second = call(query={'cursor': first['next_cursor']}).json()
    assert [item['piece_id'] for item in second['items']] == [old_rows[0]['id']]
    assert second['next_cursor'] is None
    assert state['reads'][0]['visual_recipe->theme->>theme_id'] == 'in.(soft_paper,quiet_night)'
    _error(call(expanded['id']), 404, 'PIECE_NOT_FOUND')
    _error(call(expanded['id'] + '/export'), 404, 'PIECE_NOT_FOUND')

    headers = {'Authorization': 'Bearer synthetic-owner', 'X-Piece-Palette': '2'}
    assert call(headers=headers).json()['items'][0]['piece_id'] == expanded['id']
    from piece_v2_visual import THEME_IDS
    assert state['reads'][-1]['visual_recipe->theme->>theme_id'] == 'in.(' + ','.join(THEME_IDS) + ')'
    _detail(call(expanded['id'], headers=headers).json(), expanded)
    _detail(call(expanded['id'] + '/export', headers=headers).json(), expanded)


def test_alignment_client_filters_before_limit_and_retains_v4_work(harness):
    from piece_v2_contract import canonical_sha256_hex
    from piece_v2_visual import build_visual_recipe

    call, state = harness
    old = _row(stamp='2026-10-17T00:00:00+00:00', fmt='quote')
    aligned = _row(stamp='2026-10-18T00:00:00+00:00', fmt='quote')
    for row, alignment in ((old, None), (aligned, 'left')):
        assert row['format_type'] == 'quote'
        recipe = build_visual_recipe('quote', tier='premium', language=row['content_payload']['language'],
            theme='sage_paper', font_style_id='serif_readable', text_alignment=alignment)
        row.update(visual_recipe=recipe, visual_recipe_hash=canonical_sha256_hex(recipe),
                   renderer_version='piece.rn_bitmap_renderer.ios.v2')
    state['rows'] = [old, aligned]
    v4 = {'Authorization': 'Bearer synthetic-owner', 'X-Piece-Palette': '4'}
    v5 = dict(v4, **{'X-Piece-Palette': '5'})
    older = call(query={'limit': '1'}, headers=v4).json()
    assert [r['piece_id'] for r in older['items']] == [old['id']]
    assert older['next_cursor'] is None
    newer = call(query={'limit': '1'}, headers=v5).json()
    assert [r['piece_id'] for r in newer['items']] == [aligned['id']]
    assert [r['piece_id'] for r in call(query={'limit': '1', 'cursor': newer['next_cursor']},
        headers=v5).json()['items']] == [old['id']]
    _detail(call(old['id'] + '/export', headers=v4).json(), old)
    _error(call(aligned['id'] + '/export', headers=v4), 404, 'PIECE_NOT_FOUND')
    _detail(call(aligned['id'] + '/export', headers=v5).json(), aligned)


def test_text_size_client_can_retrieve_only_supported_saved_rows(harness):
    from piece_v2_contract import canonical_sha256_hex
    from piece_v2_visual import build_visual_recipe

    call, state = harness
    standard = _row(stamp='2026-10-17T00:00:00+00:00')
    smaller = _row(stamp='2026-10-18T00:00:00+00:00')
    for row, size in ((standard, 'standard'), (smaller, 'small')):
        recipe = build_visual_recipe('short_essay', tier='plus', language=row['content_payload']['language'],
            text_alignment='center', text_size=size)
        row.update(visual_recipe=recipe, visual_recipe_hash=canonical_sha256_hex(recipe),
                   renderer_version='piece.rn_bitmap_renderer.ios.v2')
    state['rows'] = [standard, smaller]
    v5 = {'Authorization': 'Bearer synthetic-owner', 'X-Piece-Palette': '5'}
    v6 = dict(v5, **{'X-Piece-Palette': '6'})
    older = call(query={'limit': '1'}, headers=v5).json()
    assert [r['piece_id'] for r in older['items']] == [standard['id']]
    assert older['next_cursor'] is None
    newer = call(query={'limit': '1'}, headers=v6).json()
    assert [r['piece_id'] for r in newer['items']] == [smaller['id']]
    assert [r['piece_id'] for r in call(query={'limit': '1', 'cursor': newer['next_cursor']},
        headers=v6).json()['items']] == [standard['id']]
    _detail(call(standard['id'] + '/export', headers=v5).json(), standard)
    _error(call(smaller['id'] + '/export', headers=v5), 404, 'PIECE_NOT_FOUND')
    _detail(call(smaller['id'] + '/export', headers=v6).json(), smaller)


def test_gradient_client_can_retrieve_only_supported_saved_rows(harness):
    from piece_v2_contract import canonical_sha256_hex
    from piece_v2_visual import build_visual_recipe

    call, state = harness
    solid = _row(stamp='2026-10-17T00:00:00+00:00')
    gradient = _row(stamp='2026-10-18T00:00:00+00:00')
    for row, background in ((solid, 'solid'), (gradient, 'gradient')):
        recipe = build_visual_recipe('short_essay', tier='premium', language=row['content_payload']['language'],
            text_alignment='center', text_size='small', background_style=background)
        row.update(visual_recipe=recipe, visual_recipe_hash=canonical_sha256_hex(recipe),
                   renderer_version='piece.rn_bitmap_renderer.ios.v2')
    state['rows'] = [solid, gradient]
    v6 = {'Authorization': 'Bearer synthetic-owner', 'X-Piece-Palette': '6'}
    v7 = dict(v6, **{'X-Piece-Palette': '7'})
    older = call(query={'limit': '1'}, headers=v6).json()
    assert [r['piece_id'] for r in older['items']] == [solid['id']]
    assert older['next_cursor'] is None
    newer = call(query={'limit': '1'}, headers=v7).json()
    assert [r['piece_id'] for r in newer['items']] == [gradient['id']]
    assert [r['piece_id'] for r in call(query={'limit': '1', 'cursor': newer['next_cursor']},
        headers=v7).json()['items']] == [solid['id']]
    _detail(call(solid['id'] + '/export', headers=v6).json(), solid)
    _error(call(gradient['id'] + '/export', headers=v6), 404, 'PIECE_NOT_FOUND')
    _detail(call(gradient['id'] + '/export', headers=v7).json(), gradient)


def test_decorations_client_and_v7_paginate_mixed_saved_recipes(harness):
    from piece_v2_contract import canonical_sha256_hex
    from piece_v2_visual import build_visual_recipe

    call, state = harness
    rows = []
    for date, selection in enumerate(
            ({}, {'frame_style': 'line'}, {'background_style': 'gradient'},
             {'accent_style': 'corner_marks'}, {'background_style': 'stripe_pattern'}), start=17):
        row = _row(stamp=f'2026-10-{date}T00:00:00+00:00')
        recipe = build_visual_recipe(row['format_type'], tier='premium',
            language=row['content_payload']['language'], **selection)
        row.update(visual_recipe=recipe, visual_recipe_hash=canonical_sha256_hex(recipe),
                   renderer_version='piece.rn_bitmap_renderer.ios.v2')
        rows.append(row)
    state['rows'] = rows
    v7 = {'Authorization': 'Bearer synthetic-owner', 'X-Piece-Palette': '7'}
    v8 = dict(v7, **{'X-Piece-Decoration-Palette': '8'})
    first = call(query={'limit': '1'}, headers=v7).json()
    assert [item['piece_id'] for item in first['items']] == [rows[2]['id']]
    second = call(query={'limit': '1', 'cursor': first['next_cursor']}, headers=v7).json()
    assert [item['piece_id'] for item in second['items']] == [rows[0]['id']]
    assert second['next_cursor'] is None
    assert [item['piece_id'] for item in call(headers=v8).json()['items']] == [row['id'] for row in rows[::-1]]
    for row in (rows[1], rows[3], rows[4]):
        _error(call(row['id'] + '/export', headers=v7), 404, 'PIECE_NOT_FOUND')
        _detail(call(row['id'] + '/export', headers=v8).json(), row)
    for base, decorations, expected in (
            ('7', '9', [rows[2], rows[0]]), ('7', '8, 8', [rows[2], rows[0]]),
            ('6', '8', [rows[0]]), ('8', '8', [rows[0]]), (None, '8', [rows[0]])):
        headers = {'Authorization': v7['Authorization'], 'X-Piece-Decoration-Palette': decorations}
        if base:
            headers['X-Piece-Palette'] = base
        response = call(headers=headers)
        assert response.status_code == 200
        assert [item['piece_id'] for item in response.json()['items']] == [row['id'] for row in expected]
    before = len(state['reads'])
    duplicate = list(v8.items()) + [('X-Piece-Decoration-Palette', '8')]
    _error(call(headers=duplicate), 400, 'PIECE_REQUEST_INVALID')
    assert len(state['reads']) == before


@pytest.mark.parametrize('palette', [None, '2', '3'])
def test_free_dark_recipe_compatibility_filters_before_keyset_without_hiding_paid_dark(harness, palette):
    from piece_v2_contract import canonical_sha256_hex
    from piece_v2_visual import build_visual_recipe
    call, state = harness
    old = [_row(stamp=f'2026-10-{i:02d}T00:00:00+00:00') for i in range(1, 4)]
    paid_dark = _row(stamp='2026-10-04T00:00:00+00:00')
    expanded = _row(stamp='2026-10-05T00:00:00+00:00')
    free_dark = _row(stamp='2026-10-06T00:00:00+00:00')
    for row, tier, theme in [(paid_dark, 'plus', 'quiet_night'),
                              (expanded, 'plus', 'ocean_ice'), (free_dark, 'free', 'quiet_night')]:
        recipe = build_visual_recipe(row['format_type'], tier=tier,
            language=row['content_payload']['language'], theme=theme)
        row.update(visual_recipe=recipe, visual_recipe_hash=canonical_sha256_hex(recipe))
    state['rows'] = [free_dark, expanded, paid_dark, *old]
    before = deepcopy(state['rows'])
    headers = {'Authorization': 'Bearer synthetic-owner'}
    if palette is not None:
        headers['X-Piece-Palette'] = palette
    expected = ([free_dark, expanded, paid_dark, *old[::-1]] if palette == '3' else
                [expanded, paid_dark, *old[::-1]] if palette == '2' else [paid_dark, *old[::-1]])
    ids, cursor = [], None
    while True:
        query = {'limit': '1'}
        if cursor:
            query['cursor'] = cursor
        response = call(query=query, headers=headers)
        assert response.status_code == 200
        page = response.json()
        ids.extend(item['piece_id'] for item in page['items'])
        cursor = page['next_cursor']
        assert ('not.and' in state['reads'][-1]) == (palette != '3')
        if cursor is None:
            break
    assert ids == [row['id'] for row in expected]
    _detail(call(paid_dark['id'], headers=headers).json(), paid_dark)
    for suffix in ('', '/export'):
        response = call(free_dark['id'] + suffix, headers=headers)
        if palette == '3':
            _detail(response.json(), free_dark)
        else:
            _error(response, 404, 'PIECE_NOT_FOUND')
    assert state['rows'] == before


def test_tall_free_card_is_readable_only_by_clients_that_support_it(harness):
    from piece_v2_contract import canonical_sha256_hex
    from piece_v2_visual import build_visual_recipe

    call, state = harness
    old = _row(stamp='2026-10-01T00:00:00+00:00')
    tall = _row(stamp='2026-10-02T00:00:00+00:00')
    recipe = build_visual_recipe('short_essay', language=tall['content_payload']['language'],
                                 tier='free', fixed_image_format=True)
    tall.update(visual_recipe=recipe, visual_recipe_hash=canonical_sha256_hex(recipe))
    state['rows'] = [tall, old]
    assert [row['piece_id'] for row in call(query={'limit': '1'}).json()['items']] == [old['id']]
    _error(call(tall['id'] + '/export'), 404, 'PIECE_NOT_FOUND')
    headers = {'Authorization': 'Bearer synthetic-owner', 'X-Piece-Image-Policy': '2'}
    assert [row['piece_id'] for row in call(query={'limit': '1'}, headers=headers).json()['items']] == [tall['id']]
    _detail(call(tall['id'] + '/export', headers=headers).json(), tall)


def test_old_client_never_receives_new_free_dark_recipe_if_backend_ignores_filter(harness):
    from piece_v2_contract import canonical_sha256_hex
    from piece_v2_visual import build_visual_recipe
    call, state = harness
    row = state['rows'][0]
    recipe = build_visual_recipe(row['format_type'], tier='free', theme='quiet_night',
                                 language=row['content_payload']['language'])
    row.update(visual_recipe=recipe, visual_recipe_hash=canonical_sha256_hex(recipe))
    state['handler'] = lambda params: httpx.Response(200,
        json=[{key: row[key] for key in params['select'].split(',')}])
    _error(call(), 503, 'PIECE_TEMPORARILY_UNAVAILABLE')
    _error(call(row['id']), 404, 'PIECE_NOT_FOUND')


def test_saved_custom_colors_remain_readable_to_compatible_owner_and_export_client(harness):
    from piece_v2_contract import canonical_sha256_hex
    from piece_v2_visual import build_visual_recipe

    call, state = harness
    selections = ({}, {'text_color': '#AF8363'}, {'background_color': '#123456'})
    rows = []
    for day, selection in enumerate(selections, start=17):
        row = _row(stamp=f'2026-10-{day}T00:00:00+00:00')
        recipe = build_visual_recipe(row['format_type'], tier='premium',
            language=row['content_payload']['language'], **selection)
        row.update(visual_recipe=recipe, visual_recipe_hash=canonical_sha256_hex(recipe),
                   renderer_version='piece.rn_bitmap_renderer.ios.v2')
        rows.append(row)
    state['rows'] = rows
    v8 = {'Authorization': 'Bearer synthetic-owner', 'X-Piece-Palette': '7',
          'X-Piece-Decoration-Palette': '8'}
    v9 = dict(v8, **{'X-Piece-Color-Palette': '9'})
    legacy = call(query={'limit': '1'}, headers=v8).json()
    assert [item['piece_id'] for item in legacy['items']] == [rows[0]['id']]
    assert legacy['next_cursor'] is None
    assert [item['piece_id'] for item in call(headers=v9).json()['items']] == [row['id'] for row in rows[::-1]]
    for row in rows[1:]:
        _error(call(row['id'], headers=v8), 404, 'PIECE_NOT_FOUND')
        _error(call(row['id'] + '/export', headers=v8), 404, 'PIECE_NOT_FOUND')
        _detail(call(row['id'], headers=v9).json(), row)
        _detail(call(row['id'] + '/export', headers=v9).json(), row)


def test_owner_history_detail_and_export_use_body_layout_compatibility_before_limit(harness):
    from piece_v2_contract import canonical_sha256_hex
    from piece_v2_visual import build_visual_recipe

    call, state = harness
    previous = _row(stamp='2026-10-17T00:00:00+00:00')
    edited = _row(stamp='2026-10-18T00:00:00+00:00')
    recipe = build_visual_recipe(edited['format_type'], tier='premium',
        language=edited['content_payload']['language'], line_spacing='compact',
        paragraph_spacing='relaxed', content_margin='wide', text_position='bottom')
    edited.update(visual_recipe=recipe, visual_recipe_hash=canonical_sha256_hex(recipe),
                  renderer_version='piece.rn_bitmap_renderer.ios.v2')
    state['rows'] = [previous, edited]
    v9 = {'Authorization': 'Bearer synthetic-owner', 'X-Piece-Palette': '7',
          'X-Piece-Decoration-Palette': '8', 'X-Piece-Color-Palette': '9'}
    v10 = dict(v9, **{'X-Piece-Layout-Edit': '10'})
    expect_old = call(query={'limit': '1'}, headers=v9).json()
    assert [item['piece_id'] for item in expect_old['items']] == [previous['id']]
    assert expect_old['next_cursor'] is None
    expect_new = call(query={'limit': '1'}, headers=v10).json()
    assert [item['piece_id'] for item in expect_new['items']] == [edited['id']]
    assert expect_new['next_cursor']
    for suffix in ('', '/export'):
        _error(call(edited['id'] + suffix, headers=v9), 404, 'PIECE_NOT_FOUND')
        _detail(call(edited['id'] + suffix, headers=v10).json(), edited)
