"""The author controls only the current use of their own map explanation."""
import json

import analysis_semantic_map as semantic
import pytest
from cocolon_meaning_experience_engine.cores.analysis import (
    semantic_admission as admission,
)
from test_analysis_cumulative_model_source import sql_source as sql_source  # noqa: PLC0414
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_premium_structure_relations import (
    saved_map_source as saved_map_source,  # noqa: PLC0414
)
from test_eius_map_paragraphs import COMMENT, OWNER, checked, install, run, save

MIGRATION = '20261229110100_emlis_manage_map_notes.sql'


@pytest.mark.parametrize('tier,kind', [('plus', 'structure'), ('premium', 'node'), ('premium', 'edge')])
def test_manage_only_live_dependencies_and_preserve_other_history(saved_map_source, tier, kind):
    db, rpc, other, _, _ = saved_map_source
    install(db)
    checked(db, "alter table public.emotions add column if not exists is_secret boolean default false")
    checked(db, 'insert into emlis_health_consent.test_grant values ($1),($2)', [OWNER, other])
    checked(db, 'update public.profiles set subscription_tier=$1', [tier])

    def snapshot():
        return run(rpc('analysis_cumulative_source_snapshot', {'p_user_id': OWNER}))

    original = snapshot()
    graph = save(rpc, original)
    if kind == 'structure':
        target, ref, field = graph['overview']['primary_structures'][0], 's1', 'description'
    else:
        target = graph[kind+'s'][0]
        ref, field = target[kind+'_ref'], 'title' if kind == 'node' else 'label'
    submit = 'select public.analysis_map_correction_submit($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) as result'
    values = [OWNER, graph['projection_of'], kind, ref, field, target[field], COMMENT, 'key-1', tier, 'test-only', 1]
    entry = checked(db, submit, values)[0]['result']['correction_id']
    submitted = snapshot()
    sql_script(db, MIGRATION)
    after_install = snapshot()
    assert after_install['guard'] == submitted['guard']
    assert after_install['map_corrections'] == submitted['map_corrections']
    sql_script(db, '../rollback/' + MIGRATION)
    sql_script(db, MIGRATION)

    def change(action='list', expected=1, user=OWNER, version=1, role='service_role', **kw):
        body = {} if action == 'list' else {'id': entry, 'expected_revision': expected}
        result = db.query('select public.emlis_map_update($1,$2,$3,$4,$5) as result',
                          [user, action, json.dumps(dict(body, **kw)), 'test-only', version], role, error_message=True)
        return result if 'code' in result else result['rows'][0]['result']

    for role in ('anon', 'authenticated'):
        assert change(role=role)['code'] == '42501'
        assert db.query('select * from public.emlis_map_update_controls', [], role)['code'] == '42501'
        assert db.query('select * from public.emlis_removed_map_keys', [], role)['code'] == '42501'
    assert change(version=2)['code'] == '42501'
    assert change(user=other) == {'items': []}
    assert change('delete', user=other) == {'error': 'changed'}
    item, = change()['items']
    assert item['target_text'] == target[field] and item['explanation'] == COMMENT
    assert item['kind'] == kind and item['reuse'] and item['revision'] == 1
    assert change(cursor=entry) == {'items': []}
    assert change('pause') == {'ok': True}
    assert change('resume') == {'error': 'changed'}
    assert change('edit', 2, explanation='あ'*2001) == {'error': 'changed'}
    text = '当日までに準備できるかが気になっていました。'
    assert change('edit', 2, explanation=text) == {'ok': True}
    assert snapshot()['guard'] == original['guard'] and not snapshot().get('map_corrections')
    assert change()['items'] == [dict(item, revision=3, reuse=False, explanation=text)]
    assert change('resume', 3) == {'ok': True}
    updated = snapshot()
    assert updated['guard'] not in (submitted['guard'], original['guard'])
    assert len(updated['members']) == len(original['members'])
    prepared = semantic.prepare_semantic_map(OWNER, updated,
        prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    assert text in prepared.material_json and COMMENT not in prepared.material_json
    assert change('edit', 4, explanation='違う') == {'ok': True}
    assert snapshot()['map_corrections'][0]['explanation']['text'] == '違う'
    checked(db, "update public.profiles set subscription_tier='free' where id=$1", [OWNER])
    assert change() == change('delete', 5) == {'error': 'paid'}
    checked(db, 'update public.profiles set subscription_tier=$1 where id=$2', [tier, OWNER])
    checked(db, 'delete from emlis_health_consent.test_grant where owner=$1', [OWNER])
    assert change()['code'] == change('delete', 5)['code'] == '42501'
    checked(db, 'insert into emlis_health_consent.test_grant values ($1)', [OWNER])
    dependency = updated['map_corrections'][0]['target_context']['cohort'][0]['record_ref']
    checked(db, 'update public.emotions set is_secret=true where id=$1', [dependency])
    assert change() == {'items': []}
    assert not snapshot().get('map_corrections')
    assert change('pause', 5) == {'error': 'changed'}
    checked(db, 'update public.emotions set is_secret=false where id=$1', [dependency])
    assert change('delete', 4) == {'error': 'changed'}
    assert change('delete', 5) == {'ok': True}
    assert change() == {'items': []} and snapshot()['guard'] == original['guard']
    assert checked(db, 'select * from public.emlis_map_update_controls') == []
    assert db.query(submit, values, 'service_role', error_message=True)['code'] == '23505'
    assert change() == {'items': []}


def test_settings_uses_the_map_endpoint_and_refreshes_only_confirmed_writes(saved_map_source, monkeypatch):
    from unittest.mock import AsyncMock

    import analysis_cumulative_service as maps
    import api_emlis_thread as api
    import emlis_interpretation_updates as updates
    import httpx
    from fastapi import FastAPI

    db, rpc, _, _, _ = saved_map_source
    install(db)
    checked(db, 'alter table public.emotions add column if not exists is_secret boolean default false')
    sql_script(db, MIGRATION)
    checked(db, 'insert into emlis_health_consent.test_grant values ($1)', [OWNER])
    checked(db, "update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    graph = save(rpc, run(rpc('analysis_cumulative_source_snapshot', {'p_user_id': OWNER})))
    paragraph = graph['overview']['primary_structures'][0]['description']
    entry_id = checked(db, 'select public.analysis_map_correction_submit($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) as v',
                       [OWNER, graph['projection_of'], 'structure', 's1', 'description', paragraph, COMMENT, 'map-a',
                        'plus', 'test-only', 1])[0]['v']['correction_id']

    async def sql(name, data, **kwargs):
        assert name == 'emlis_map_update' and data['p_user_id'] == OWNER
        params = [OWNER, data['p_action'], json.dumps(data['p_body']), data['p_version'], data['p_revision']]
        result = db.query('select public.emlis_map_update($1,$2,$3,$4,$5) as v', params, 'service_role', error_message=True)
        if result.get('code') == '42501':
            return httpx.Response(403, json={'code': '42501'})
        assert 'code' not in result, result
        return httpx.Response(200, json=result['rows'][0]['v'])

    monkeypatch.setattr(updates, 'sb_post_rpc', sql)
    monkeypatch.setattr(updates, 'require_bound_consent', AsyncMock(return_value={'version': 'test-only', 'revision': 1}))
    monkeypatch.setattr(api, '_require_user_id', AsyncMock(return_value=OWNER))
    monkeypatch.setattr(api, 'read_enabled', lambda: True)
    monkeypatch.setattr(api, 'writes_enabled', lambda: True)
    queue = AsyncMock(return_value='queued')
    monkeypatch.setattr(maps, 'request_map_refresh', queue)
    app = FastAPI()
    api.register_emlis_thread_routes(app)
    path = '/emlis/map-updates'

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='https://fixture.invalid') as client:
            page = await client.get(path)
            assert 'no-store' in page.headers['cache-control']
            item, = page.json()['items']
            assert item['target_text'] == paragraph and item['id'] == entry_id
            assert not {'thread_id', 'target_context', 'record_refs', 'request_body'} & set(item)
            url = path + '/' + entry_id
            body = {'action': 'pause', 'expected_revision': 1}
            assert (await client.post(url, json={**body, 'user_id': OWNER})).status_code == 422
            assert (await client.post(url, json={**body, 'explanation': '違う'})).status_code == 422
            assert (await client.post(url, json=body)).json() == {'ok': True}
            assert (await client.post(url, json=body)).status_code == 409
            assert (await client.post(url, json={'action': 'edit', 'explanation': '違う', 'expected_revision': 2})).is_success
            edited, = (await client.get(path)).json()['items']
            assert edited['revision'] == 3 and not edited['reuse'] and edited['explanation'] == '違う'
            assert (await client.post(url, json={'action': 'resume', 'expected_revision': 3})).is_success
            assert (await client.post(url, json={'action': 'delete', 'expected_revision': 4})).is_success
            assert not (await client.get(path)).json()['items']
            assert queue.await_count == 4
            checked(db, 'delete from emlis_health_consent.test_grant where owner=$1', [OWNER])
            assert (await client.get(path)).status_code == 403

    run(exercise())


def test_paused_and_active_notes_on_a_reflection_honor_the_linked_private_record(saved_map_source):
    db, rpc, _, originals, _ = saved_map_source
    install(db)
    checked(db, 'alter table public.emotions add column if not exists is_secret boolean default false')
    checked(db, 'insert into emlis_health_consent.test_grant values ($1)', [OWNER])
    checked(db, "update public.profiles set subscription_tier='premium' where id=$1", [OWNER])
    sql_script(db, MIGRATION)
    parent = originals[0]['id']
    question = checked(db, """insert into public.deep_insight_questions
        (user_id,lane,question_text,issued_on,issued_at,question_key,text_key,answer_text,answered_at,grounding_receipt)
        values ($1,'records','引き受けたのはなぜですか？',current_date,now()-interval '2 minutes',
          'test','test','時間がありました。',now()-interval '1 minute',jsonb_build_object('source_id',$2::text))
        returning id""", [OWNER, parent])[0]['id']

    def snapshot():
        return run(rpc('analysis_cumulative_source_snapshot', {'p_user_id': OWNER}))

    member, = [x for x in snapshot()['members'] if x['original']['id'] == question]
    checked(db, """insert into public.analysis_map_interpretation_corrections
        (user_id,idempotency_key,request_body,target_context,explanation)
        values($1,'reflection','{}',jsonb_build_object('kind','node','target_text','頼まれたこと',
          'cohort',jsonb_build_array(jsonb_build_object('record_ref',$2::text,
          'source_guard',public.analysis_cumulative_member_guard($3::jsonb)))),'その日だけです。')""",
            [OWNER, question, json.dumps(member)])

    def items():
        return checked(db, """select public.emlis_map_update($1,'list','{}','test-only',1) as v""",
                       [OWNER])[0]['v']['items']

    assert len(items()) == len(snapshot()['map_corrections']) == 1
    checked(db, 'update public.emotions set is_secret=true where id=$1', [parent])
    assert items() == [] and not snapshot().get('map_corrections')
    assert any(x['original']['id'] == question for x in snapshot()['members'])
