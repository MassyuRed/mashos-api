"""EIUS through authenticated HTTP, isolated Postgres, and the cumulative map."""
import json
from pathlib import Path
from unittest.mock import AsyncMock

import analysis_cumulative_service as maps
import api_deep_insight as api
import health_consent_guard as consent
import health_consent_middleware as middleware
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_interpretation_correction_sources import sql_script, sql_snapshot
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_analysis_v24_direct_capacity_recovery import stage_resume_storage
from test_emlis_q2_application import run

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = '20261228104000_eius_deep_insight_answer_edit.sql'
QID = '00000000-0000-0000-0000-000000000251'
OTHER = '00000000-0000-0000-0000-000000000252'
ORIGINAL = '私は当日の受付を引き受けました。'
REVISED = '私は資料の確認だけを引き受けました。'
ANSWER = '/deep-insight/answers'
HEADERS = {'Authorization': 'Bearer owner'}


def sql(db, statement, *params, role=None):
    result = db.query(statement, params, role=role, error_message=True)
    assert 'code' not in result, result
    return result['rows']


@pytest.fixture
def edb(choice_sql_source, monkeypatch):  # noqa: F811
    db = choice_sql_source
    stage_resume_storage(db)
    sql(db, '''alter table public.astor_jobs add priority integer, add health_consent_version text,
        add health_consent_revision integer''')
    sql(db, 'grant all on public.astor_jobs to service_role')
    sql(db, 'alter table public.profiles add push_enabled boolean, add push_token text')
    for name in (
        '20261121185000_deep_insight_theme_cooldown.sql',
        '20261121185100_deep_insight_theme_ready_notifications.sql',
        '20261121190000_deep_insight_theme_candidate_context.sql',
        '20261121194000_deep_insight_question_by_id.sql',
        '20261128054929_deep_insight_answer_refresh.sql',
        '20261130103000_deep_insight_paid_access.sql',
        '20261201050401_deep_insight_history_pages.sql',
    ):
        sql_script(db, name)
    # Supply only the synthetic grant state and store rows. Use the production
    # consent lock and effective-tier functions themselves for both paths.
    sql(db, 'create schema emlis_health_consent')
    sql(db, 'create table emlis_health_consent.active_document(singleton boolean, revision integer)')
    sql(db, 'insert into emlis_health_consent.active_document values(true,1)')
    sql(db, """create function emlis_health_consent.server_status(uuid) returns jsonb language sql as $$
        select jsonb_build_object('version','test','revision',revision,'granted',true)
        from emlis_health_consent.active_document $$""")
    gate = (ROOT / 'ops/cloud_run/health_consent/revision-gate.sql').read_text()
    sql(db, 'CREATE FUNCTION emlis_health_consent.lock_grant' +
        gate.split('CREATE FUNCTION emlis_health_consent.lock_grant')[1].split('END $fn$;')[0] + 'END $fn$;')
    sql(db, '''create table public.subscription_entitlements(user_id uuid, plan_code text,
        status text, expires_at timestamptz)''')
    tiers = (ROOT / 'supabase/migrations/20261205113000_subscription_effective_tier.sql').read_text()
    for declaration in ('create function public.subscription_effective_tier',
                        'create or replace function public.deep_insight_has_paid_plan',
                        'create or replace function public.deep_insight_lock_paid_plan'):
        sql(db, declaration + tiers.split(declaration)[1].split('$$;')[0] + '$$;')
    sql(db, 'grant select on public.subscription_entitlements to service_role')
    for owner in (OWNER, OTHER):
        sql(db, 'insert into auth.users values($1)', owner)
        sql(db, "insert into public.profiles values($1,'plus')", owner)
    sql(db, """insert into public.deep_insight_questions
        (id,user_id,lane,theme,question_text,issued_on,question_key,text_key)
        values($1,$2,'theme','仕事','引き受けたのはどの仕事でしたか？',
               (now() at time zone 'Asia/Tokyo')::date,'theme-test','theme-test')""", QID, OWNER)
    sql(db, 'select public.deep_insight_answer($1,$2,$3)', OWNER, QID, ORIGINAL, role='service_role')
    sql_script(db, MIGRATION)

    async def post(name, params, **_):
        assert name in {'deep_insight_edit_answer_and_refresh', 'deep_insight_answer_and_refresh',
                        'deep_insight_question_by_id', 'deep_insight_history_page', 'deep_insight_state'}
        args = ','.join(f'{k} => ${i}' for i, k in enumerate(params, 1))
        result = db.query(f'select public.{name}({args}) as v', list(params.values()), 'service_role', error_message=True)
        if 'code' in result:
            return httpx.Response(400, json=result)
        return httpx.Response(200, json=result['rows'][0]['v'])

    monkeypatch.setattr(api, 'sb_post_rpc', post)
    monkeypatch.setenv('ASTOR_WORKER_QUEUE_ENABLED', 'true')
    resolve = AsyncMock(side_effect=lambda token: OWNER if token == 'owner' else OTHER)
    monkeypatch.setattr(api, '_resolve_user_id_from_token', resolve)
    monkeypatch.setattr(middleware, 'resolve_user_id_verified_fresh', resolve)
    monkeypatch.setattr(consent, 'read_current_consent',
                        AsyncMock(return_value={'version': 'test', 'revision': 1, 'granted': True}))
    app = FastAPI()
    app.add_middleware(middleware.HealthConsentMiddleware)
    api.register_deep_insight_routes(app)
    with TestClient(app, headers=HEADERS) as client:
        yield db, client


def edit(client, text=REVISED, revision=0, **kwargs):
    return client.post(ANSWER, json={'question_id': QID, 'answer_text': text, 'expected_answer_revision': revision}, **kwargs)


def test_answer_update_replay_aba_and_stale_sources(edb, monkeypatch):
    db, client = edb
    state = client.get('/deep-insight').json()
    original, = state['history']
    assert original['answer_revision'] == 0 and original['answer_text'] == ORIGINAL
    before = sql_snapshot(db, OWNER)
    request = api.sb_post_rpc
    drop_once = [True]

    async def lost_ack(*args, **kwargs):
        response = await request(*args, **kwargs)
        if drop_once:
            drop_once.pop()
            raise httpx.ReadTimeout('synthetic lost response')
        return response

    monkeypatch.setattr(api, 'sb_post_rpc', lost_ack)
    saved = edit(client)
    assert saved.status_code == 200, saved.text
    assert saved.headers['cache-control'] == 'no-store'
    after = dict(original, answer_text=REVISED, answer_revision=1)
    assert saved.json()['question'] == after
    assert client.get('/deep-insight/history').json()['items'] == [after]
    assert client.get('/deep-insight/questions/' + QID).json() == after
    state_after = client.get('/deep-insight').json()
    assert state_after['history'] == [after] and state_after['theme'] == after
    assert state_after['theme_next_available_at'] == state['theme_next_available_at']
    snap = sql_snapshot(db, OWNER)
    assert snap['guard'] != before['guard'] and len(snap['members']) == 1
    assert snap['members'][0]['original']['memo'] == REVISED
    assert not sql(db, 'select public.analysis_if_sources_current($1,$2,$3) as valid',
                   OWNER, before['guard'], json.dumps([QID]), role='service_role')[0]['valid']
    job, = sql(db, 'select * from public.astor_jobs')
    assert job['status'] == 'queued' and job['payload']['force'] is True and job['user_id'] == OWNER
    assert job['health_consent_revision'] == 1 and job['health_consent_version'] == 'test'
    assert REVISED not in json.dumps(job, ensure_ascii=False)
    assert edit(client).json()['question'] == after
    assert edit(client, revision=1).json()['question'] == after
    assert edit(client, ORIGINAL).status_code == 409
    assert client.post(ANSWER, json={'question_id': QID, 'answer_text': ORIGINAL}).status_code == 409
    assert sql(db, 'select * from public.astor_jobs') == [job]
    sql(db, "update public.astor_jobs set status='running', worker_id='w1', started_at=now()")
    assert edit(client, ORIGINAL, 1).json()['question'] == dict(original, answer_revision=2)
    assert edit(client, REVISED, 0).status_code == 409
    running, = sql(db, 'select * from public.astor_jobs')
    assert running['last_error'] == 'map_updated_while_running' and running['worker_id'] == 'w1'
    assert running['updated_at'] != job['updated_at']


def test_reject_invalid_or_unavailable_edits_and_rollback_job_failure(edb, monkeypatch):
    db, client = edb
    for role in ('anon', 'authenticated'):
        denied = db.query("select public.deep_insight_edit_answer_and_refresh($1,$2,$3,0,'test',1)",
                          [OWNER, QID, REVISED], role)
        assert denied['code'] == '42501'
    assert edit(client, headers={'Authorization': 'Bearer other'}).status_code == 404
    for revision in (-1, True, '0', None):
        assert edit(client, revision=revision).status_code == 422
    for value in ('　 ', 'x' * 2001, 'x\0'):
        assert edit(client, text=value).status_code == 422
    sql(db, "insert into public.subscription_entitlements values($1,'plus','active',now()-interval '1 second')", OWNER)
    assert edit(client).status_code == 403
    sql(db, 'delete from public.subscription_entitlements')
    sql(db, 'update emlis_health_consent.active_document set revision=3')
    assert edit(client).json()['detail'] == 'health_consent_required'
    sql(db, 'update emlis_health_consent.active_document set revision=1')
    monkeypatch.setenv('ASTOR_WORKER_QUEUE_ENABLED', 'false')
    assert edit(client).status_code == 503
    monkeypatch.setenv('ASTOR_WORKER_QUEUE_ENABLED', 'true')
    sql(db, """insert into public.astor_jobs(job_key,user_id,status,job_type)
        values ('myprofile_latest_refresh:' || $1,$2,'queued','unrelated')""", OWNER, OTHER)
    assert edit(client).status_code == 503
    assert client.get('/deep-insight/questions/' + QID).json()['answer_text'] == ORIGINAL
    sql(db, 'update public.deep_insight_questions set answer_text=null,answered_at=null')
    assert edit(client).status_code == 404
    assert 'answer_revision' not in client.get('/deep-insight/questions/' + QID).json()


def test_reflection_requires_current_premium(edb):
    db, client = edb
    sql(db, "update public.deep_insight_questions set lane='records', theme=null")
    assert edit(client).json()['detail'] == 'deep_insight_records_locked'
    sql(db, "update public.profiles set subscription_tier='premium' where id=$1", OWNER)
    sql(db, 'alter table public.emotions add is_secret boolean default false')
    sql_script(db, '20261128060550_piece_deep_insight_source_binding.sql')
    source_id = '00000000-0000-0000-0000-000000000253'
    sql(db, """insert into public.emotions (id,user_id,created_at,memo,memo_action,category,emotions,emotion_details)
        values ($1,$2,(now()-interval '1 day') at time zone 'UTC','仕事で役割を頼まれました。','',
            array['仕事'],array['平穏'],'[]')""", source_id, OWNER)
    sql(db, """update public.deep_insight_questions q set question_key='deep-insight-target-sample',
        grounding_receipt=jsonb_build_object('policy_version','deep-insight.v2','lane','records',
            'source_id',e.id,'field','thought','target_key','sample','start',0,'end',char_length(e.memo),
            'source_version',encode(sha256(convert_to(public.emlis_parent_source(e)::text,'UTF8')),'hex'),
            'literal_sha256',encode(sha256(convert_to(e.memo,'UTF8')),'hex'))
        from public.emotions e where e.id=$1 and e.user_id=q.user_id and q.id=$2""", source_id, QID)

    def piece_source(proof=None):
        return sql(db, 'select public.piece_deep_insight_source_binding($1,$2,$3,$4) as binding',
                   OWNER, source_id, QID, proof, role='service_role')[0]['binding']

    previous = piece_source()
    assert previous['answer_text'] == ORIGINAL
    assert edit(client).json()['question']['answer_revision'] == 1
    assert not piece_source(previous['commitment'])
    assert piece_source()['answer_text'] == REVISED
    members = sql_snapshot(db, OWNER)['members']
    assert [(m['original']['id'], m['original']['memo']) for m in members] == [
        (source_id, '仕事で役割を頼まれました。'), (QID, REVISED)]
    sql(db, "update public.profiles set subscription_tier='free' where id=$1", OWNER)
    assert edit(client).status_code == 403


@pytest.mark.parametrize('tier,lane', [('plus', 'theme'), ('premium', 'records')])
def test_map_body_graph_and_prior_month_on_answer_replacement(edb, monkeypatch, tier, lane):
    """Synthetic generation transport, real plan admission and map storage."""
    import analysis_model_source as sources
    import analysis_plan_source_choices as choices
    from cocolon_meaning_experience_engine.cores.analysis import (
        semantic_admission as admission,
    )
    from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import (
        REVIEW_KEY,
    )
    from test_analysis_v24_direct_capacity_recovery import bind_reply

    db, client = edb
    for name in (
        '20261129123200_analysis_withhold_copied_self_report.sql',
        '20261201050947_analysis_unlimited_map_history.sql',
        '20261201061302_analysis_capture_saved_map_month.sql',
        '20261201233408_analysis_disproven_retained_map.sql',
    ):
        sql_script(db, name)
    for day, thought, action in (
        (2, '返事をする前に、展示係として私の名前が載っていた。',
         '時間はあったけれど、展示係は引き受けていないと伝え、当番表の名前を外してもらいました。'),
        (1, '写真の確認を頼まれました。自分で担当する範囲を決められるように先に聞かれた。',
         '準備に使える時間は少なかったが、最初の二枚だけを確認すると伝えて引き受けました。'),
    ):
        sql(db, """insert into public.emotions values(gen_random_uuid(), $1,
            (now()-$2::int*interval '1 day') at time zone 'UTC',$3,$4,array['生活'],array['平穏'],'[]')""",
            OWNER, day, thought, action)
    sql(db, 'update public.profiles set subscription_tier=$1 where id=$2', tier, OWNER)
    if lane == 'records':
        sql(db, "update public.deep_insight_questions set lane='records', theme=null")
    old = '次は自分で範囲を決めてから返事をしたいです。'
    new = '自分でできる範囲を決めてから返事ができると、手伝いたいと思うことがある。'
    sql(db, "update public.deep_insight_questions set question_text='共同作業で役割を分けるとき、まず何から話し合いますか？',"
        " answer_text=$1 where id=$2", old, QID)
    seen = []

    def author(request):
        body = json.loads(request.content)
        stage, phase, packet = bind_reply(body['messages'])
        assert stage == 'DIRECT'
        if phase == 'PLAN':
            fields = choices.restore_view(json.loads(body['messages'][1]['content']))[0]['fields']
            seen.append([field['text'] for field in fields])
            units = {}
            for field, node in zip(fields, packet['nodes'], strict=True):
                units.setdefault(field['record'], []).extend(node['units'])
            packet['nodes'] = [{'node_id': f'n{i}', 'units': roots}
                               for i, roots in enumerate(units.values(), 1)]
        elif phase == 'RELATIONS':
            packet['primary_structures'] = []
        return httpx.Response(200, json={'model': body['model'], 'usage': {'completion_tokens': 100},
            'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant',
                'content': json.dumps(packet, ensure_ascii=False)}}]})

    async def read_row(path, *, params, **_):
        assert params['user_id'] == 'eq.' + OWNER
        if path == '/rest/v1/astor_jobs':
            result = sql(db, 'select status, job_type, last_error from public.astor_jobs where user_id=$1', OWNER)
        else:
            assert path == '/rest/v1/analysis_observed_artifacts'
            result = sql(db, "select private_evidence->'graph'->'meaning_review'->$1 as proof "
                         'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
                         REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER, role='service_role')
        return httpx.Response(200, json=result)

    model = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://isolated.invalid/chat/completions',
        model=sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        transport=httpx.MockTransport(author), semantic_prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    monkeypatch.setattr('supabase_client.sb_get', read_row)
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')

    def render(**kwargs):
        token = consent.bind_owner(OWNER, 'test', 1)
        try:
            report = run(maps.ensure_map(OWNER, model_source=model, **kwargs))
            return maps.map_response_for_renderer(report, 'semantic.v3')
        finally:
            consent.reset_owner(token)

    before = render()
    assert before['meta']['overview']['primary_structures'][0]['title'] == '時間の余裕と引き受けた範囲'
    sql(db, """insert into public.analysis_cumulative_months(user_id,snapshot_month,artifact_id)
        values ($1,date_trunc('month',now() at time zone 'Asia/Tokyo')::date,$2)""", OWNER, before['report_id'])
    assert edit(client, new).status_code == 200
    assert not run(maps.read_maps(OWNER, limit=1))['items']
    after = render(force=True)
    assert seen[0][-1] == old and seen[1][-1] == new and old not in seen[1]
    assert after['report_id'] != before['report_id']
    assert old[:-1] not in after['content_text'] and new[:-1] in after['content_text']
    assert new[:-1] in after['meta']['overview']['primary_structures'][0]['description']
    assert [e['relation_kind'] for e in after['meta']['edges']] == ['CONTEXT_CONTRAST', 'SHARED_MEANING']
    assert render(ensure=False)['content_text'] == after['content_text']
    month = render(monthly=True)
    assert month['content_text'] == before['content_text'] and month['meta'] == before['meta']
    assert len(seen) == 2
