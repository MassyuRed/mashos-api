"""Paid reads may add only the continuations admitted in that saved artifact."""
import asyncio
from copy import deepcopy
from hashlib import sha256
from itertools import combinations, islice
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import analysis_cumulative_service as service
import supabase_client
from cocolon_meaning_experience_engine.cores.analysis.observed_route_realizer import SEMANTIC_MAP_SCHEMA
from report_artifact_read_service import get_detail


OWNER = str(UUID(int=301))
OTHER = str(UUID(int=302))
REPORT = str(UUID(int=303))
MONTH = '2026-11-01'


@pytest.fixture
def saved_map(monkeypatch):
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    core = ['n1', 'n2', 'n3', 'n4']
    date = '2026-11-01T00:00:00Z'
    graph = dict(schema_version=SEMANTIC_MAP_SCHEMA, wire_kind='watashi.map.v3',
        projection_of='artifact:' + UUID(REPORT).hex + '@1', artifact_version=1, period_label='2026年11月',
        overview=dict(title='わたしマップ', summary='決める条件を見直しました。', primary_structures=[
            dict(scope='across_records', title='依頼を受ける条件', criterion='条件は一定でした。',
                 description='条件は一定でした。対応可能な時に引き受けています。', node_refs=core),
            dict(scope='across_records', title='別の観点', criterion='別の条件があります。',
                 description='別の条件があります。状況に合わせて断りました。', node_refs=['n7', 'n8']),
        ]),
        nodes=[dict(node_ref=f'n{i}', node_kind='CHOICE_OUTPUT', title=f'場面{i}', summary=f'選択{i}',
                    explanation=f'条件{i}を見直しました。', perspective='SELF',
                    context=['考えたこと・感じたこと', f'状況{i}'], unknowns=[], evidence_badge_count=1)
               for i in range(1, 9)],
        edges=[dict(edge_ref=f'e{i}', from_ref=origin, to_ref=destination,
                    relation_kind='CONTEXT_CONTRAST', label=f'選択の条件{i}', explanation=f'条件の違い{i}')
               for i, (origin, destination) in enumerate(
                   [('n1', 'n2'), ('n3', 'n4'), ('n1', 'n5'), ('n1', 'n6'), ('n5', 'n6'), ('n7', 'n8'),
                    ('n7', 'n5'), ('n1', 'n7')], 1)],
        accessibility_linear_order=[f'n{i}' for i in range(1, 9)])
    row = dict(id=REPORT, source_profile=service.PROFILE, report_type='monthly', report_mode='standard',
        snapshot_month=MONTH, captured_at=date, generated_at=date, period_start=date, period_end=date,
        title='わたしマップ', content_text=service._projection_text(graph),
        content_json=dict(report_mode='standard', watashiMap=graph,
            map_context=dict(profile=service.PROFILE, source_count=8, processed_count=8, mapped_count=8,
                unparsed_count=0, excluded_count=0, exclusion_reasons={}, stale_supplement_count=0)))
    proof = dict(id=REPORT, user_id=OWNER, source_profile=service.PROFILE, projection_of=graph['projection_of'],
        branches=[dict(axis_node_refs=core, from_ref='n1', to_ref='n5')])
    return row, proof


def install_saved_read(monkeypatch, row, proof, *, tier='plus', retained=False):
    async def rpc(name, params):
        assert name in ('analysis_cumulative_read', 'analysis_cumulative_retained_read')
        returned = params['p_user_id'] == OWNER and (not retained or name == 'analysis_cumulative_retained_read')
        if params.get('p_metadata_only'):
            items = [{k: val for k, val in row.items() if k not in ('content_json', 'content_text')}]
        else:
            items = [deepcopy(row)]
        return dict(items=items if returned else [], subscription_tier=tier,
                    matched=params['p_user_id'] == OWNER, history_limit=None)

    monkeypatch.setattr(service, '_rpc', AsyncMock(side_effect=rpc))
    select = AsyncMock(return_value=httpx.Response(200, json=[] if proof is None else [proof]))
    monkeypatch.setattr(supabase_client, 'sb_get', select)
    return select


@pytest.mark.parametrize('mode', ['current', 'month', 'retained_current', 'retained_detail'])
def test_saved_branch_is_visible_in_v3_reads_from_the_same_report(monkeypatch, saved_map, mode):
    row, proof = saved_map
    select = install_saved_read(monkeypatch, row, proof, retained=mode.startswith('retained'))
    if mode in ('month', 'retained_detail'):
        read = asyncio.run(get_detail(user_id=OWNER, family='self_structure', report_id=REPORT,
            month=MONTH if mode == 'month' else None, include_branches=True))
        raw = read['item']
        assert raw['id'] == REPORT and raw['snapshot_month'] == MONTH
        graph = raw['content_json']['watashiMap']
    else:
        read = asyncio.run(service.ensure_map(OWNER, ensure=False, retained_read=True,
                                              paid_only=True, include_branches=True))
        assert read['report_id'] == REPORT
        graph = read['meta']
    saved = row['content_json']['watashiMap']
    assert graph['projection_of'] == saved['projection_of']
    assert graph['overview']['primary_structures'][0]['node_refs'] == ['n1', 'n2', 'n3', 'n4']
    assert graph['accessibility_linear_order'] == ['n1', 'n2', 'n3', 'n4', 'n5', 'n7', 'n8']
    assert [edge['edge_ref'] for edge in graph['edges']] == ['e1', 'e2', 'e3', 'e6']
    assert graph['edges'][2] == saved['edges'][2]
    assert graph['nodes'][4]['context'] == ['状況5']
    assert '_map_saved_branch_edges' not in str(read) and 'scoped_choice_branches' not in str(read)
    params = select.await_args.kwargs['params']
    assert select.await_args.args == ('/rest/v1/analysis_observed_artifacts',)
    assert params['id'] == 'eq.' + REPORT and params['user_id'] == 'eq.' + OWNER
    assert params['source_profile'] == 'eq.' + service.PROFILE
    assert params['select'].endswith('branches:private_evidence->graph->meaning_review->scoped_choice_branches')
    assert graph['accessibility_linear_order'] != saved['accessibility_linear_order']
    select.assert_awaited_once()


@pytest.fixture
def overflow_map(saved_map):
    row, proof = saved_map
    graph = row['content_json']['watashiMap']
    graph['nodes'] += [dict(graph['nodes'][0], node_ref=f'n{i}', title=f'追加場面{i}')
                       for i in range(9, 19)]
    graph['accessibility_linear_order'] = [node['node_ref'] for node in graph['nodes']]
    graph['edges'] += [dict(graph['edges'][0], edge_ref=f'e{i}', from_ref=f'n{origin}', to_ref=f'n{target}')
                       for i, (origin, target) in enumerate(islice(combinations(range(9, 19), 2), 40), 9)]
    row['content_text'] = service._projection_text(graph)
    items = [dict(axis_node_refs=['n1', 'n2', 'n3', 'n4'], from_ref='n1', to_ref=f'n{i}',
                  title=f'追加場面{i}', label=f'別の条件{i}', description=f'こういう条件では対応を見直しました{i}。')
             for i in range(9, 19)]
    return row, proof, items


def install_overflow_read(monkeypatch, row, proof, items, **kwargs):
    private_key = 'private_evidence->graph->meaning_review->scoped_choice_overflow'
    select = install_saved_read(monkeypatch, row, proof, **kwargs)

    async def read_private(path, *, params, timeout, read_retry_count):
        assert path == '/rest/v1/analysis_observed_artifacts'
        assert params['id'] == 'eq.' + REPORT and params['user_id'] == 'eq.' + OWNER
        assert params['source_profile'] == 'eq.' + service.PROFILE
        selected = dict(proof, private_evidence='cannot be returned')
        for field in params['select'].split(','):
            if private_key in field:
                alias, value = field.split(':')
                key, index = value.rsplit('->', 1)
                assert key == private_key
                selected[alias] = items[int(index)] if int(index) < len(items) else None
        return httpx.Response(200, json=[selected])

    select.side_effect = read_private
    return select


def test_overflow_opt_in_and_same_saved_report_pages(monkeypatch, overflow_map):
    import api_account_visibility
    import api_self_structure
    from api_self_structure_reports import register_self_structure_report_routes

    row, proof, entries = overflow_map
    select = install_overflow_read(monkeypatch, row, proof, entries)
    user = AsyncMock(return_value=OWNER)
    monkeypatch.setattr(api_account_visibility, '_resolve_user_id_from_token', user)
    monkeypatch.setattr(api_self_structure, '_resolve_user_id_from_token', user)
    app = FastAPI()
    api_self_structure.register_self_structure_routes(app)
    register_self_structure_report_routes(app)
    headers = {'Authorization': 'Bearer isolated-token', 'X-Watashi-Map-Renderer': 'semantic.v3'}
    detail = f'/self-structure/reports/{REPORT}'
    with TestClient(app) as client:
        old = client.get(detail, headers=headers, params={'month': '2026-11'})
        assert old.status_code == 200 and 'map_has_overflow' not in old.json()
        assert 'scoped_choice_overflow' not in select.await_args.kwargs['params']['select']
        headers['X-Watashi-Map-Continuation'] = 'v1'
        current = client.get(detail, headers=headers, params={'month': '2026-11'})
        latest = client.get('/self-structure/latest?ensure=false', headers=headers)
        monthly = client.post('/self-structure/monthly/ensure', headers=headers, json={'include_secret': True})
        assert current.status_code == latest.status_code == monthly.status_code == 200
        assert all(response.json()['map_has_overflow'] is True for response in (current, latest, monthly))
        assert all('first_overflow:' in call.kwargs['params']['select'] for call in select.await_args_list[1:])
        assert current.json()['item'] == old.json()['item']
        assert current.json()['item']['content_json']['watashiMap'] == latest.json()['meta'] == monthly.json()['meta']
        assert 'n9' not in latest.json()['meta']['accessibility_linear_order']

        for offset, end, next_offset in ((0, 8, 8), (8, 10, None), (10, 10, None)):
            page = client.get(f'{detail}/branches', headers=headers, params={'offset': offset, 'month': '2026-11'})
            assert page.status_code == 200
            assert page.headers['Cache-Control'] == 'private, no-store'
            assert page.json() == dict(status='ok', report_id=REPORT, projection_of=proof['projection_of'],
                                       items=entries[offset:end], offset=offset, next_offset=next_offset)
            fields = select.await_args.kwargs['params']['select'].split(',')
            assert [field.split(':')[0] for field in fields if field.startswith('overflow')] == [
                f'overflow{index}' for index in range(offset, offset + 9)]
        assert client.get(f'{detail}/branches?offset=-1', headers=headers).status_code == 422
        assert client.get(f'{detail}/branches?offset=25', headers=headers).status_code == 422



@pytest.mark.parametrize('has_continuation', [False, True])
def test_initial_overflow_lookup_failure_keeps_base_but_cannot_look_complete(monkeypatch, overflow_map, has_continuation):
    import api_account_visibility
    import api_self_structure
    from api_self_structure_reports import register_self_structure_report_routes

    row, proof, entries = overflow_map
    select = install_overflow_read(monkeypatch, row, proof, entries if has_continuation else [])
    healthy_read = select.side_effect
    select.side_effect = httpx.ReadTimeout('isolated lookup timeout')
    user = AsyncMock(return_value=OWNER)
    monkeypatch.setattr(api_account_visibility, '_resolve_user_id_from_token', user)
    monkeypatch.setattr(api_self_structure, '_resolve_user_id_from_token', user)
    app = FastAPI()
    api_self_structure.register_self_structure_routes(app)
    register_self_structure_report_routes(app)
    detail = f'/self-structure/reports/{REPORT}'
    headers = {'Authorization': 'Bearer isolated-token', 'X-Watashi-Map-Renderer': 'semantic.v3',
               'X-Watashi-Map-Continuation': 'v1', 'X-Watashi-Map-Continuation-Items': 'v1'}
    status_headers = {**headers, 'X-Watashi-Map-Continuation-Status': 'v1'}
    with TestClient(app) as client:
        assert client.get(detail, headers=headers).status_code == 503
        assert client.get('/self-structure/latest?ensure=false', headers=headers).status_code == 503
        assert client.get(f'{detail}/branches', headers=status_headers).status_code == 503

        responses = (client.get(detail, params={'month': '2026-11'}, headers=status_headers),
                     client.get('/self-structure/latest?ensure=false', headers=status_headers),
                     client.post('/self-structure/monthly/ensure', headers=status_headers, json={'include_secret': True}))
        for response in responses:
            assert response.status_code == 200
            assert response.json()['map_continuation_unconfirmed'] is True
            assert 'map_has_overflow' not in response.json()
        map_from_detail = responses[0].json()['item']['content_json']['watashiMap']
        assert map_from_detail == responses[1].json()['meta'] == responses[2].json()['meta']
        assert map_from_detail['projection_of'] == proof['projection_of']
        assert 'n5' not in map_from_detail['accessibility_linear_order']

        select.side_effect = healthy_read
        # The restored saved graph contains the original in-graph branch as well.
        for caller in (headers, status_headers):
            response = client.get(detail, params={'month': '2026-11'}, headers=caller)
            assert response.status_code == 200
            saved = response.json()
            assert 'map_continuation_unconfirmed' not in saved
            assert saved.get('map_has_overflow', False) is has_continuation
            assert 'n5' in saved['item']['content_json']['watashiMap']['accessibility_linear_order']


def test_overflow_respects_paid_retained_and_owner_guards(monkeypatch, overflow_map):
    row, proof, entries = overflow_map
    select = install_overflow_read(monkeypatch, row, proof, entries, tier='free')
    with pytest.raises(HTTPException) as denied:
        asyncio.run(service.map_overflow_branches(OWNER, REPORT))
    assert denied.value.status_code == 403
    select.assert_not_awaited()

    select = install_overflow_read(monkeypatch, row, proof, entries, retained=True)
    for other_owner, report, month in ((OTHER, REPORT, None), (OWNER, OTHER, None), (OWNER, REPORT, '2026-10')):
        with pytest.raises(HTTPException) as missing:
            asyncio.run(service.map_overflow_branches(other_owner, report, month=month))
        assert missing.value.status_code == 404
    select.assert_not_awaited()
    response = asyncio.run(service.map_overflow_branches(OWNER, REPORT))
    assert response['items'] == entries[:8] and response['next_offset'] == 8


@pytest.mark.parametrize('missing', [None, 'page_items', 'page_choices', 'branches', 'overflow1'])
def test_combined_continuations_keep_all_saved_scenes_or_fail_closed(monkeypatch, saved_map, missing):
    from api_self_structure_reports import register_self_structure_report_routes

    row, proof = saved_map
    graph = row['content_json']['watashiMap']
    graph['nodes'].extend(dict(graph['nodes'][0], node_ref=f'n{i}', title=f'場面{i}') for i in range(9, 13))
    graph['accessibility_linear_order'] = [node['node_ref'] for node in graph['nodes']]
    used = {frozenset((edge['from_ref'], edge['to_ref'])) for edge in graph['edges']}
    used.add(frozenset(('n1', 'n9')))
    pairs = ((left, right) for left, right in combinations(graph['accessibility_linear_order'], 2)
             if frozenset((left, right)) not in used)
    graph['edges'].extend(dict(graph['edges'][0], edge_ref=f'e{i}', from_ref=left, to_ref=right,
                               relation_kind='SHARED_MEANING')
                          for i, (left, right) in enumerate(islice(pairs, 40), 9))
    row['content_text'] = service._projection_text(graph)
    choice = dict(axis_node_refs=['n1', 'n2', 'n3', 'n4'], from_ref='n1', to_ref='n9',
                  title='場面9', label='別の日の対比', description='場面9では別の選択をしました。')
    additional = []
    for i in range(1, 25):
        title = f'続きの場面{i}'
        description = f'{title}では別の日と比べて選び方を変えました。'
        additional.append(dict(choice, to_ref=f'b{i}', title=title, description=description, record_ref=str(UUID(int=i)),
            evidence=dict(evidence_id=f'analysis-evidence:{i}', field_path='memo_action',
                          literal_sha256=sha256(description.encode()).hexdigest())))
    select = install_saved_read(monkeypatch, row, proof)

    async def read_private(path, *, params, **kwargs):
        selected = dict(proof, first_overflow=choice, first_item=additional[0], page_choices=[choice], page_items=additional)
        selected.update({f'overflow{i}': choice if i == 0 else None for i in range(9)})
        if missing:
            selected.pop(missing)
        return httpx.Response(200, json=[selected])

    select.side_effect = read_private
    monkeypatch.setattr('api_self_structure_reports._require_user_id', AsyncMock(return_value=OWNER))
    app = FastAPI()
    register_self_structure_report_routes(app)
    headers = {'X-Watashi-Map-Renderer': 'semantic.v3', 'X-Watashi-Map-Continuation': 'v1',
               'X-Watashi-Map-Continuation-Status': 'v1'}
    if missing != 'overflow1':
        headers['X-Watashi-Map-Continuation-Items'] = 'v1'
    detail = f'/self-structure/reports/{REPORT}'
    with TestClient(app) as client:
        initial = client.get(detail, headers=headers).json()
        if missing == 'branches':
            assert initial['map_continuation_unconfirmed'] is True
        else:
            assert initial['map_has_overflow'] is True
        if missing:
            assert client.get(f'{detail}/branches', headers=headers).status_code == 503
            return
        retrieved = []
        for offset, expected_next in ((0, 8), (8, 16), (16, 24), (24, None)):
            response = client.get(f'{detail}/branches', headers=headers, params={'offset': offset})
            assert response.status_code == 200
            page = response.json()
            assert page['projection_of'] == proof['projection_of']
            assert page['next_offset'] == expected_next
            retrieved.extend(item['to_ref'] for item in page['items'])
        assert retrieved == ['n9', *(f'b{i}' for i in range(1, 25))]


@pytest.mark.parametrize('wrong_entry', ['axis', 'title', 'unattested_node', 'existing_edge', 'private_data', 'gap'])
def test_malformed_overflow_page_fails_closed(monkeypatch, overflow_map, wrong_entry):
    row, proof, entries = overflow_map
    entry = entries[1]
    if wrong_entry == 'axis':
        entry['axis_node_refs'].reverse()
    elif wrong_entry == 'title':
        entry['title'] = '未保存の見出し'
    elif wrong_entry == 'unattested_node':
        entry['to_ref'] = 'b1'
    elif wrong_entry == 'existing_edge':
        entry.update(to_ref='n6', title='場面6')
    elif wrong_entry == 'private_data':
        entry['source_id'] = 'private data'
    elif wrong_entry == 'gap':
        entries[1] = None
    install_overflow_read(monkeypatch, row, proof, entries)
    with pytest.raises(HTTPException) as invalid:
        asyncio.run(service.map_overflow_branches(OWNER, REPORT))
    assert invalid.value.status_code == 503


@pytest.mark.parametrize('bad_proof', ['no_manifest', 'old_month', 'other_profile', 'other_owner',
    'different_row', 'wrong_axis', 'reversed_endpoints', 'axis_to_axis', 'overlaps', 'two_axes', 'offline'])
def test_branch_lookup_degrades_to_exact_core_when_private_binding_is_absent_or_wrong(monkeypatch, saved_map, bad_proof):
    row, proof = saved_map
    branch, = proof['branches']
    if bad_proof == 'no_manifest':
        proof.pop('branches')
    elif bad_proof == 'old_month':
        proof['projection_of'] = 'artifact:' + UUID(int=998).hex + '@1'
    elif bad_proof == 'other_profile':
        proof['source_profile'] = 'legacy'
    elif bad_proof == 'other_owner':
        proof['user_id'] = OTHER
    elif bad_proof == 'different_row':
        proof['id'] = str(UUID(int=998))
    elif bad_proof == 'wrong_axis':
        branch['axis_node_refs'] = ['n7', 'n8', 'n1']
    elif bad_proof == 'reversed_endpoints':
        branch.update(from_ref='n5', to_ref='n1')
    elif bad_proof == 'axis_to_axis':
        branch['to_ref'] = 'n7'
    elif bad_proof == 'overlaps':
        branch['axis_node_refs'] = ['n1', 'n1', 'n3', 'n4']
    elif bad_proof == 'two_axes':
        proof['branches'].append(dict(axis_node_refs=['n7', 'n8'], from_ref='n7', to_ref='n5'))
    select = install_saved_read(monkeypatch, row, proof)
    if bad_proof == 'offline':
        select.side_effect = httpx.ReadTimeout('isolated lookup timed out')
    plain = asyncio.run(service.ensure_map(OWNER, ensure=False, paid_only=True))
    select.assert_not_awaited()
    added = asyncio.run(service.ensure_map(OWNER, ensure=False, paid_only=True, include_branches=True))
    assert plain == added
    select.assert_awaited_once()


def test_branch_lookup_is_not_used_for_another_owner_free_or_metadata(monkeypatch, saved_map):
    row, proof = saved_map
    select = install_saved_read(monkeypatch, row, proof, tier='free')
    with pytest.raises(HTTPException) as denied:
        asyncio.run(get_detail(user_id=OWNER, family='self_structure', report_id=REPORT, include_branches=True))
    assert denied.value.status_code == 403
    select.assert_not_awaited()
    select = install_saved_read(monkeypatch, row, proof)
    data = asyncio.run(service.read_maps(OTHER, report_id=REPORT, include_branches=True))
    assert data['items'] == []
    data = asyncio.run(service.read_maps(OWNER, history=True, metadata_only=True, include_branches=True))
    assert 'content_json' not in data['items'][0]
    select.assert_not_awaited()


def test_old_map_with_no_extra_saved_line_never_looks_up_branch_manifest(monkeypatch, saved_map):
    row, proof = saved_map
    graph = row['content_json']['watashiMap']
    graph['edges'] = [dict(edge, edge_ref=f'e{i}') for i, edge in enumerate(
        [graph['edges'][j] for j in (0, 1, 5, 7)], 1)]
    row['content_text'] = service._projection_text(graph)
    select = install_saved_read(monkeypatch, row, proof)
    response = asyncio.run(service.ensure_map(OWNER, ensure=False, paid_only=True, include_branches=True))
    assert response['meta']['accessibility_linear_order'] == ['n1', 'n2', 'n3', 'n4', 'n7', 'n8']
    select.assert_not_awaited()


def test_saved_branch_is_enabled_only_for_existing_v3_http_renderer(monkeypatch, saved_map):
    import api_account_visibility
    import api_self_structure
    from api_self_structure_reports import register_self_structure_report_routes

    row, proof = saved_map
    select = install_saved_read(monkeypatch, row, proof)
    user = AsyncMock(return_value=OWNER)
    monkeypatch.setattr(api_account_visibility, '_resolve_user_id_from_token', user)
    monkeypatch.setattr(api_self_structure, '_resolve_user_id_from_token', user)
    app = FastAPI()
    api_self_structure.register_self_structure_routes(app)
    register_self_structure_report_routes(app)
    headers = {'Authorization': 'Bearer isolated-token'}
    detail = f'/self-structure/reports/{REPORT}?month=2026-11'
    with TestClient(app) as client:
        for renderer in (None, 'semantic.v2'):
            request_headers = dict(headers, **({'X-Watashi-Map-Renderer': renderer} if renderer else {}))
            assert client.get(detail, headers=request_headers).status_code == 200
        select.assert_not_awaited()
        headers['X-Watashi-Map-Renderer'] = 'semantic.v3'
        latest = client.get('/self-structure/latest?ensure=false', headers=headers)
        monthly = client.post('/self-structure/monthly/ensure', headers=headers, json={'include_secret': True})
        saved = client.get(detail, headers=headers)
    assert latest.status_code == monthly.status_code == saved.status_code == 200
    graphs = [latest.json()['meta'], monthly.json()['meta'], saved.json()['item']['content_json']['watashiMap']]
    assert graphs[0] == graphs[1] == graphs[2]
    assert all([n['node_ref'] for n in graph['nodes']] == ['n1', 'n2', 'n3', 'n4', 'n5', 'n7', 'n8']
               for graph in graphs)
    assert select.await_count == 3


def test_renderer_choice_does_not_duplicate_the_same_overlapping_generation(monkeypatch, saved_map):
    row, proof = saved_map
    select = install_saved_read(monkeypatch, row, proof)
    model = object()

    async def scenario():
        entered, release = asyncio.Event(), asyncio.Event()

        async def generation(owner, **kwargs):
            assert owner == OWNER and kwargs['model_source'] is model
            assert not kwargs.get('include_branches')
            entered.set()
            await release.wait()
            return service._response(row, refreshed=True, monthly=True, tier='plus')

        generate = AsyncMock(side_effect=generation)
        monkeypatch.setattr(service, '_ensure_map', generate)
        monkeypatch.setattr(service, 'observed_mode', lambda: 'development')
        base = asyncio.create_task(service.ensure_map(OWNER, model_source=model, monthly=True, paid_only=True))
        await entered.wait()
        opted = asyncio.create_task(service.ensure_map(OWNER, model_source=model, monthly=True, paid_only=True,
                                                        include_branches=True))
        await asyncio.sleep(0)
        release.set()
        old, new = await asyncio.gather(base, opted)
        generate.assert_awaited_once()
        return old, new

    old, new = asyncio.run(scenario())
    assert old['report_id'] == new['report_id'] == REPORT
    assert old['snapshot_month'] == new['snapshot_month'] == MONTH
    assert old['content_text'] == new['content_text'] and old['refreshed'] and new['refreshed']
    assert old['meta']['accessibility_linear_order'] == ['n1', 'n2', 'n3', 'n4', 'n7', 'n8']
    assert new['meta']['accessibility_linear_order'] == ['n1', 'n2', 'n3', 'n4', 'n5', 'n7', 'n8']
    select.assert_awaited_once()
