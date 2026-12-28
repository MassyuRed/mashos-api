"""A displayed paragraph and its dependencies, in an isolated PostgreSQL database."""
import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock

from fastapi import HTTPException
import httpx
import pytest

import analysis_cumulative_service as maps
import analysis_map_correction_service as updates
import analysis_observed_service as observed
import analysis_semantic_map as semantic
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as admission
from test_analysis_cumulative import OWNER
from test_emlis_two_preparations import consent as consent  # noqa: PLC0414
from test_analysis_cumulative_model_source import sql_source as sql_source  # noqa: PLC0414
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_premium_structure_relations import COEXISTENCE, NOTES, _artifact, saved_map_source as saved_map_source  # noqa: PLC0414

run = asyncio.run
COMMENT = 'そうです。担当を代わってもらえると分かっていたので、私は取引先への連絡を断った。'


def checked(db, query, params=()):
    result = db.query(query, params, error_message=True)
    assert 'code' not in result, result
    return result['rows']


def install(db):
    for migration in ('20261125205000_analysis_premium_structure_relations.sql',
                      '20261127080000_analysis_withhold_unaccepted_map.sql',
                      '20261129123200_analysis_withhold_copied_self_report.sql'):
        sql_script(db, migration)
    # Exercise the normal consent function boundary, including revocation.
    checked(db, 'create schema emlis_health_consent')
    checked(db, 'create table emlis_health_consent.test_grant(owner uuid primary key)')
    checked(db, 'create table emlis_health_consent.active_document(singleton boolean, revision integer)')
    checked(db, 'insert into emlis_health_consent.active_document values(true,1)')
    checked(db, """create function emlis_health_consent.server_status(uuid) returns jsonb language sql as $$
        select jsonb_build_object('version','test-only','revision',revision,'granted',
            exists(select 1 from emlis_health_consent.test_grant where owner=$1))
        from emlis_health_consent.active_document $$""")
    root = Path(__file__).parents[2]
    gate = (root / 'ops/cloud_run/health_consent/revision-gate.sql').read_text()
    checked(db, 'CREATE FUNCTION emlis_health_consent.lock_grant' +
        gate.split('CREATE FUNCTION emlis_health_consent.lock_grant')[1].split('END $fn$;')[0] + 'END $fn$;')
    checked(db, 'create table public.subscription_entitlements(user_id uuid, plan_code text, status text, expires_at timestamptz)')
    tiers = (root / 'supabase/migrations/20261205113000_subscription_effective_tier.sql').read_text()
    declaration = 'create function public.subscription_effective_tier'
    checked(db, declaration + tiers.split(declaration)[1].split('$$;')[0] + '$$;')
    sql_script(db, '20261228132000_eius_map_paragraphs.sql')


def upgrade_legacy_map(db):
    """Exercise a previously saved graph against the current submission RPC."""
    for migration in ('20261121132000_deep_insight_questions.sql',
                      '20261121133000_analysis_deep_insight_answer_handoff.sql',
                      '20261121134000_deep_insight_grounded_questions.sql',
                      '20261122145000_deep_insight_effective_emlis_corrections.sql',
                      '20261125184500_analysis_scoped_map_correction.sql',
                      '20261125191500_analysis_plan_independent_map_identity.sql'):
        sql_script(db, migration)
    install(db)
    checked(db, 'insert into emlis_health_consent.test_grant values ($1)', [OWNER])


def save(rpc, snapshot, *, axes=None, edges=None):
    artifact, coverage, _ = _artifact(COEXISTENCE, snapshot, proposed_axes=axes, proposed_edges=edges)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    private = artifact.private_evidence()
    private.update(coverage=coverage, source_record_refs=[r['original']['id'] for r in snapshot['members']])
    run(rpc('analysis_cumulative_commit', dict(p_user_id=OWNER, p_guard=snapshot['guard'],
        p_artifact_id=artifact.artifact_id, p_private_evidence=private, p_projection=graph,
        p_text=artifact.safe_text_projection(authenticated_owner_scope=OWNER)['text'],
        p_start=snapshot['period_start'], p_end=snapshot['period_end'], p_force=True)))
    return graph


@pytest.mark.parametrize('tier, comment', [('plus', COMMENT), ('premium', '違う'),
                                          ('plus', 'ここの決めつけやめてほしい'), ('premium', COMMENT)])
def test_eius_current_paragraph_has_only_its_real_records(saved_map_source, monkeypatch, tier, comment, consent):
    consent(OWNER)
    db, rpc, other, originals, _ = saved_map_source
    install(db)
    monkeypatch.setattr(observed, '_rpc', rpc)
    monkeypatch.setattr(observed, 'observed_mode', lambda: 'development')
    queue = AsyncMock(return_value='queued')
    monkeypatch.setattr(maps, 'request_map_refresh', queue)
    def snapshot():
        return run(rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER)))
    def plan(plan):
        checked(db, 'update public.profiles set subscription_tier=$1', [plan])
    plan(tier)
    graph = save(rpc, snapshot())
    current = run(maps.ensure_map(OWNER, ensure=False))
    paragraph = current['meta']['overview']['primary_structures'][0]['description']
    assert paragraph == graph['overview']['primary_structures'][0]['description']
    command = dict(artifact_ref=graph['projection_of'], kind='structure', ref='s1', field='description',
                   target_text=paragraph, explanation=comment, idempotency_key='this-paragraph')
    def sql(user=OWNER, role='service_role', revision=1, **changes):
        values = dict(command, **changes)
        return db.query('select public.analysis_map_correction_submit($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) as result',
            [user, *values.values(), tier, 'test-only', revision], role, error_message=True)
    assert sql()['code'] == '42501'
    for owner in (OWNER, other):
        checked(db, 'insert into emlis_health_consent.test_grant values ($1)', [owner])
    for role in ('anon', 'authenticated'):
        assert sql(role=role)['code'] == '42501'
    assert sql(user=other)['code'] == 'P0002'
    assert sql(revision=3)['code'] == '42501'
    checked(db, "insert into public.subscription_entitlements values($1,$2,'active',now()-interval '1 hour')", [OWNER, tier])
    assert sql()['code'] == '42501'
    checked(db, 'delete from public.subscription_entitlements')
    assert sql(ref='s2')['code'] == '22023'
    assert sql(target_text=paragraph[:-1])['code'] == '22023'
    assert sql(explanation='あ' * 2001)['code'] == '22023'
    plan('free')
    assert sql()['code'] == '42501'
    with pytest.raises(HTTPException) as exc:
        run(updates.submit_map_correction(OWNER, command))
    assert exc.value.status_code == 403
    plan(tier)
    if tier == 'premium' and comment == COMMENT:
        # Exercise a server-rendered Premium detail which differs from the
        # stored base paragraph. A client cannot supply its own source field.
        project = maps.map_projection_for_plan
        detail = '提出の予定を考えて、二つの頼みに違う返事をしたのですね。'
        def projected(graph, plan, **kwargs):
            view, body = project(graph, plan, **kwargs)
            view['overview']['primary_structures'][0]['description'] = detail
            return view, body.replace(paragraph, detail)
        with monkeypatch.context() as change:
            change.setattr(maps, 'map_projection_for_plan', projected)
            with pytest.raises(HTTPException):
                run(updates.submit_map_correction(OWNER, command))
            command.update(target_text=detail)
            receipt = run(updates.submit_map_correction(OWNER, command))
    else:
        receipt = run(updates.submit_map_correction(OWNER, command))
    assert receipt['source_state'] == 'ACTIVE' and receipt['refresh_status'] == 'queued'
    queue.assert_awaited_once_with(OWNER, force=True, trigger='manual',
                                   requested_at=receipt['recorded_at'], debounce_seconds=0)
    assert sql()['rows'][0]['result']['correction_id'] == receipt['correction_id']
    assert sql(explanation='違う説明です')['code'] == '23505'
    assert sql(idempotency_key='stale')['code'] == 'P0002'
    assert len(checked(db, 'select id from public.analysis_map_interpretation_corrections')) == 1
    latest = snapshot()
    correction, = latest['map_corrections']
    target = correction['target_context']
    assert {ref['record_ref'] for ref in target['cohort']} == {original['id'] for original in originals[:2]}
    assert target['field_text'] == command['target_text']
    assert len(latest['members']) == len(originals)
    prepared = semantic.prepare_semantic_map(OWNER, latest,
        prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    messages = admission.semantic_node_local_v4_messages(prepared)
    assert '違うとだけ' in messages[0]['content']
    material = json.loads(prepared.material_json)
    field, = [f for f in material['fields'] if f['source_role'] == 'USER_ANALYSIS_MAP_CORRECTION']
    assert field['text'] == comment and field['record'] is None and field['record_refs'] == [1, 2]
    assert all(paragraph not in f['text'] for f in material['fields'])
    assert not run(maps.read_maps(OWNER, limit=1))['items']
    history, = run(maps.read_maps(OWNER, history=True))['items']
    assert history['content_json']['watashiMap'] == graph
    # Re-run all three author phases with a synthetic model receipt. Preserve
    # the unrelated section even when the first proposal is too speculative.
    original_axes = graph['overview']['primary_structures']
    axes = [dict(scope='across_records', heading=axis['title'],
                 anchors=[f'n{2*i+1}.u1.e1', f'n{2*i+2}.u1.e1'],
                 decision_factor=['提出期限', '手伝いの時間'][i], criterion=axis['criterion'],
                 case_reading=axis['description'][len(axis['criterion']):])
            for i, axis in enumerate(original_axes)]
    axes[0]['anchors'].append('n6.u1.e1')
    axes[0]['criterion'] = '取引先への連絡を断ったときは、提出期限のほかに、担当を代わってもらえることも判断の理由でした。'
    if comment == COMMENT:
        # A genuine supplement to the first section cannot substantiate the
        # independent second section, or count as a third independent event.
        axes[1]['anchors'].append('n6.u1.e1')
        graph_wrong, _, _ = _artifact(COEXISTENCE, latest, proposed_axes=axes)
        assert len(graph_wrong.safe_projection(authenticated_owner_scope=OWNER)['overview']['primary_structures']) == 1
        axes[1]['anchors'].pop()
    edges = [{'from': 'n6', 'from_unit': 'n6.u1', 'from_source': COMMENT[:16],
              'to': 'n2', 'to_unit': 'n2.u1', 'to_source': NOTES[1][:16],
              'label': '担当を代わってもらえると分かり、取引先への連絡を断った',
              'relation_kind': 'CRITERION_EXPRESSION'}] if comment == COMMENT else []
    revised = save(rpc, latest, axes=axes, edges=edges)
    revised_current = run(maps.ensure_map(OWNER, ensure=False))
    assert revised_current['meta']['projection_of'] == revised['projection_of'] != graph['projection_of']
    assert original_axes[1]['description'] in revised_current['content_text']
    shown = revised_current['meta']
    def connections(view):
        return {(e['from_ref'], e['to_ref']): e['label'] for e in view['edges']}
    before, after = connections(current['meta']), connections(shown)
    assert after['n3', 'n4'] == before['n3', 'n4']
    if comment == COMMENT:
        assert after['n6', 'n2'] == '担当を代わってもらえると分かっていたので'
        assert {'n2', 'n6'} <= {n['node_ref'] for n in shown['nodes']}
    else:
        assert set(after) == {('n3', 'n4')}
        assert {n['node_ref'] for n in shown['nodes']} == {'n3', 'n4'}
    assert paragraph not in revised_current['content_text']
    assert (axes[0]['criterion'] in revised_current['content_text']) == (comment == COMMENT)
    assert revised_current['map_context']['source_count'] == len(originals)
    history, = run(maps.read_maps(OWNER, history=True))['items']
    assert history['content_json']['watashiMap'] == graph
    checked(db, "update public.emotions set memo=memo || '補足' where id=$1", [originals[2]['id']])
    assert snapshot()['map_corrections'][0]['source_state'] == 'ACTIVE'
    checked(db, "update public.emotions set memo=memo || '補足' where id=$1", [originals[0]['id']])
    assert snapshot()['map_corrections'][0]['source_state'] == 'STALE'


@pytest.mark.parametrize('tier,kind,ref,field,records', [
    ('plus', 'node', 'n5', 'title', (4,)),
    ('plus', 'edge', 'e3', 'label', (0, 4)),
    ('premium', 'node', 'n1', 'title', (0,)),
    ('premium', 'edge', 'e1', 'label', (0, 1)),
])
def test_eius_accepts_only_the_saved_web_figure(saved_map_source, monkeypatch, consent,
                                                tier, kind, ref, field, records):
    consent(OWNER)
    db, rpc, _, originals, snapshot = saved_map_source
    install(db)
    checked(db, 'insert into emlis_health_consent.test_grant values ($1)', [OWNER])
    checked(db, 'update public.profiles set subscription_tier=$1 where id=$2', [tier, OWNER])
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr(observed, '_rpc', rpc)
    monkeypatch.setattr(observed, 'observed_mode', lambda: 'development')
    queue = AsyncMock(return_value='queued')
    monkeypatch.setattr(maps, 'request_map_refresh', queue)
    artifact, coverage, _ = _artifact(COEXISTENCE, snapshot, authored_axes=False, recover_witnessed_structures=True)
    graph = artifact.safe_projection(authenticated_owner_scope=OWNER)
    private = artifact.private_evidence()
    private.update(coverage=coverage, source_record_refs=[r['original']['id'] for r in snapshot['members']])
    if tier == 'plus':
        # A saved additional choice is not in either paragraph's own node list.
        graph['edges'].append(dict(edge_ref='e3', from_ref='n1', to_ref='n5', relation_kind='CONTEXT_CONTRAST',
                                   label='両立できると考えたとき', explanation=COEXISTENCE))
        private['graph']['meaning_review']['scoped_choice_branches'] = [
            dict(axis_node_refs=['n1', 'n2'], from_ref='n1', to_ref='n5')]
    run(rpc('analysis_cumulative_commit', dict(p_user_id=OWNER, p_guard=snapshot['guard'],
        p_artifact_id=artifact.artifact_id, p_private_evidence=private, p_projection=graph,
        p_text=maps._projection_text(graph), p_start=snapshot['period_start'], p_end=snapshot['period_end'])))

    async def read_proof(path, *, params, **kwargs):
        assert path == '/rest/v1/analysis_observed_artifacts' and params['user_id'] == 'eq.' + OWNER
        rows = checked(db, """select id, user_id, source_profile, private_evidence->>'projection_of' as projection_of,
            private_evidence#>'{graph,meaning_review,scoped_choice_branches}' as branches
            from public.analysis_observed_artifacts where id=$1 and user_id=$2""",
            [params['id'].removeprefix('eq.'), OWNER])
        return httpx.Response(200, json=rows)

    monkeypatch.setattr('supabase_client.sb_get', read_proof)
    displayed = maps.map_response_for_renderer(run(maps.ensure_map(OWNER, ensure=False, paid_only=True,
        include_branches=True, include_overflow='items.v1')), 'semantic.v3', 'v1', 'v1')['meta']
    def label(view):
        return next((item[field] for item in view[kind + 's'] if item[kind + '_ref'] == ref), None)
    shown = label(displayed)
    assert shown and shown != label(maps.map_projection_for_plan(graph, tier)[0])
    command = dict(artifact_ref=graph['projection_of'], kind=kind, ref=ref, field=field,
                   target_text=shown, explanation=COMMENT, idempotency_key='web-figure')
    if tier == 'plus':
        with monkeypatch.context() as missing:
            missing.setattr('supabase_client.sb_get', AsyncMock(return_value=httpx.Response(200, json=[])))
            with pytest.raises(HTTPException):
                run(updates.submit_map_correction(OWNER, command))
    else:
        with pytest.raises(HTTPException):
            run(updates.submit_map_correction(OWNER, dict(command, target_text=label(graph))))
    queue.assert_not_awaited()
    result = run(updates.submit_map_correction(OWNER, command))
    assert result['target_text'] == shown and result['ref'] == ref and result['refresh_status'] == 'queued'
    queue.assert_awaited_once()
    saved, = run(rpc('analysis_cumulative_source_snapshot', dict(p_user_id=OWNER)))['map_corrections']
    assert {item['record_ref'] for item in saved['target_context']['cohort']} == {originals[i]['id'] for i in records}
    assert run(updates.submit_map_correction(OWNER, command))['correction_id'] == result['correction_id']
