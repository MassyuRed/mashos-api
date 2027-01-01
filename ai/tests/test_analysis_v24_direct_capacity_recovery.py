"""Use bound synthetic responses to exercise direct-PLAN growth and recovery."""
import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

import analysis_cumulative_service as cumulative
import analysis_merge_wire as wire
import analysis_model_source as sources
import analysis_semantic_map as maps
from analysis_job_progress import map_job_progress
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_node_local_native_profile import probe
from test_analysis_occurrence_v17_record_owners import packet as plan_packet


@pytest.fixture(autouse=True)
def _test_owner(monkeypatch):
    # These direct calls run outside the queue's owner and consent binding.
    from test_emlis_natural_reply_application import _synthetic_provider_consent
    with _synthetic_provider_consent(OWNER, monkeypatch):
        yield


def stage_resume_storage(db, *, merge_phases=True):
    result = db.query('''create table public.astor_jobs (
        job_key text primary key, user_id uuid, job_type text, payload jsonb default '{}',
        status text, attempts integer, worker_id text, started_at timestamptz,
        updated_at timestamptz, run_after timestamptz, last_error text, finished_at timestamptz,
        max_attempts integer default 8)''')
    assert 'code' not in result, result
    sql_script(db, '20261128215500_analysis_map_stage_resume.sql')
    if merge_phases:
        sql_script(db, '20261129004111_analysis_map_merge_phase_resume.sql')


def bind_reply(messages):
    if wire.is_compact(messages):
        messages_for_model = wire.legacy_messages(messages)
        codec = wire.response_codec(messages)
    else:
        messages_for_model = messages
        codec = None
    material = json.loads(messages_for_model[1]['content'])
    phase = material['author_phase']
    props = probe.semantic_output_schema(messages)['properties']
    packet = dict(schema_version=props['schema_version']['enum'][0])
    if phase == 'PLAN':
        from analysis_plan_source_choices import restore_view

        restored, choices, _ = restore_view(material)
        selected = {(field, quote): cue for (field, cue), quote in choices.items()}
        packet.update(source_choices_sha256=material['source_choices_sha256'], nodes=[
            dict(node_id=f'n{i}', units=[dict(evidence=[dict(field=f['field'],
                quote=selected.get((f['field'], f['text']), f['text']))])])
            for i, f in enumerate(restored['fields'], 1)])
    elif phase == 'NODES':
        nodes = {}
        for node in material['plan']['nodes']:
            ref = node['node_id']
            spec = props['nodes']['properties'][ref]['properties']
            root = node['units'][0]['evidence'][0]
            units = {}
            for unit_id, unit_shape in spec['units']['properties'].items():
                facts = {key: value.get('enum', [root['quote']])[0] for key, value in
                    unit_shape['properties']['fact_parts']['properties'].items()}
                units[unit_id] = dict(evidence_ref=f'{ref}.{unit_id}', source_mode='RECORDED',
                    fact_parts=facts, unknowns=[])
            nodes[ref] = dict(units=units, node_kind='CHOICE_OUTPUT', perspective='SELF',
                title=spec['title'].get('enum', [root['quote']])[0], meaning=spec['meaning'].get('enum', [''])[0])
        packet.update(plan_sha256=props['plan_sha256']['enum'][0], nodes=nodes)
    else:
        from analysis_plan_source_choices import WholeMapTitle

        registry = material['candidate_nodes']
        overview = dict(node_refs=[node['node_id'] for node in registry],
            title=WholeMapTitle(material, registry).neutral)
        if 'title_proposal' in props['overview']['properties']:
            overview['title_proposal'] = ''
        packet.update(nodes_sha256=props['nodes_sha256']['enum'][0],
            qualification_review={}, edges=[], overview=overview)
    return material.get('history_stage', {}).get('kind', 'DIRECT'), phase, codec.encode(packet) if codec else packet


@pytest.mark.parametrize(('rejected_phase', 'retry_merge'), [
    ('NODES', False), ('RELATIONS', False), ('PROVIDER', False), ('TOKEN_BUDGET', False),
    ('PROMPT_BUILD', False), ('NODES', 'same-process'), ('NODES', 'restart'),
    ('NODES', 'restart-invalid'), ('NODES', 'storage-unavailable'),
    ('NODES', 'merge-nodes'), ('NODES', 'merge-relations'), ('NODES', 'restart-relations'),
    ('NODES', 'restart-relations-invalid-cache'), ('NODES', 'restart-relations-legacy-db'),
    ('NODES', 'merge-relations-invalid-cache'), ('NODES', 'merge-relations-rate-limited'),
    ('NODES', 'leaf-plan-rate-limited'),
    ('NODES', 'leaf-relations-rate-limited'),
    ('NODES', 'configured-leaf-relations-rate-limited'),
])
def test_later_direct_capacity_uses_same_guard_and_saves_once(monkeypatch, sql_source, rejected_phase, retry_merge):
    db, db_rpc = sql_source
    configured = retry_merge == 'configured-leaf-relations-rate-limited'
    if configured:
        retry_merge = 'leaf-relations-rate-limited'
    if rejected_phase == 'PROVIDER':
        # A 503 on PLAN first checks the last retained map against current
        # records. Exercise the real read with the same schema as map creation.
        from test_analysis_merge_scoped_commitments import install_choice_schema
        install_choice_schema(db)
    else:
        sql_script(db, '20261107071033_analysis_semantic_map_wire.sql')
    snapshot = source_snapshot(2, tier='premium')
    for index, note in enumerate(['私は朝に庭の土を見た。', '私は夕方に植木鉢へ水を足した。']):
        snapshot['members'][index]['original']['memo'] = note
    initial = maps.prepare_semantic_map(OWNER, snapshot, prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    leaf_refs = tuple(member.saved_record_ref for member in initial.frozen.members)
    assert cumulative.prepare_semantic_history_batches(initial) == ()
    assert [leaf.record_refs for leaf in cumulative.prepare_semantic_history_batches(initial,
        split_fitting_parent=True)] == [(ref,) for ref in leaf_refs]

    original_wire = core.semantic_node_local_v4_wire_messages

    def grow_direct_prompt(prepared, phase='PLAN', **kwargs):
        messages = original_wire(prepared, phase, **kwargs)
        if (type(prepared) is core.AnalysisSemanticMapInput
                and not prepared.request_ref.startswith('analysis-semantic-stage:')):
            if phase == rejected_phase:
                messages = [*messages, dict(role='user', content='x' * sources.SEMANTIC_MAX_PROMPT_BYTES)]
            elif phase == 'RELATIONS' and rejected_phase == 'PROMPT_BUILD':
                raise ValueError('invalid test prompt')
        return messages

    monkeypatch.setattr(core, 'semantic_node_local_v4_wire_messages', grow_direct_prompt)
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1, 'premium')", [OWNER])
    for member in snapshot['members']:
        original = member['original']
        params = [original['id'], OWNER, original['created_at'], original['memo'], '',
            original['category'], original['emotions'], '[]']
        assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)', params)
    seen, commits, ownership_checks, snapshots = [], [], [], []
    merge_hashes = {}
    new_worker = retry_merge and retry_merge.startswith('restart')
    interrupted_phase = 'NODES' if retry_merge == 'merge-nodes' else (
        'RELATIONS' if retry_merge and 'relations' in retry_merge else 'PLAN')
    interrupted_stage = 'LEAF' if retry_merge and retry_merge.startswith('leaf-') else 'MERGE'
    rate_limited = isinstance(retry_merge, str) and retry_merge.endswith('rate-limited')
    interrupted_call = 2 if retry_merge == 'leaf-relations-rate-limited' else 1

    async def tracked_rpc(name, payload):
        if name == 'analysis_cumulative_commit':
            commits.append(payload)
        value = await db_rpc(name, payload)
        if name == 'analysis_cumulative_source_snapshot':
            snapshots.append((value['guard'], value['period_end']))
        return value

    async def check():
        ownership_checks.append(list(seen))

    def handler(request):
        body = json.loads(request.content)
        kind, phase, packet = bind_reply(body['messages'])
        seen.append((kind, phase))
        if rejected_phase == 'PROVIDER':
            return httpx.Response(503)
        if (retry_merge and (kind, phase) == (interrupted_stage, interrupted_phase)
                and seen.count((kind, phase)) == interrupted_call):
            if new_worker:
                raise asyncio.CancelledError()
            if rate_limited:
                return httpx.Response(429, headers={'Retry-After': '180'})
            return httpx.Response(503)
        completion = body['max_tokens'] if rejected_phase == 'TOKEN_BUDGET' and phase == 'NODES' else 20
        raw = json.dumps(packet, ensure_ascii=False, separators=(',', ':'))
        if kind == 'MERGE':
            merge_hashes[phase] = sha256(raw.encode()).hexdigest()
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=completion),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=raw))]))

    def new_source():
        return sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://synthetic.invalid/chat/completions',
            model='synthetic-v24', api_key='synthetic-only', transport=httpx.MockTransport(handler),
            semantic_prompt_version=initial.prompt_version)

    if configured:
        def client(**kwargs):
            assert kwargs.pop('transport') is None
            return httpx.AsyncClient(transport=httpx.MockTransport(handler), **kwargs)

        monkeypatch.setattr(sources, 'httpx', SimpleNamespace(**dict(vars(httpx), AsyncClient=client)))
        monkeypatch.setenv('COCOLON_ANALYSIS_MODEL_SOURCE', sources.SEMANTIC_SELECTOR)
        monkeypatch.setenv('COCOLON_ANALYSIS_MODEL', sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL)
        monkeypatch.setenv('COCOLON_ANALYSIS_MODEL_ENDPOINT', 'https://synthetic.invalid/chat/completions')
        monkeypatch.setenv('COCOLON_ANALYSIS_MODEL_API_KEY', 'synthetic-only')
    source = sources.application_analysis_model_source() if configured else new_source()
    monkeypatch.setattr(cumulative, '_rpc', tracked_rpc)
    monkeypatch.setenv('COCOLON_ANALYSIS_OBSERVED_MODE', 'development')
    if rejected_phase in {'PROVIDER', 'TOKEN_BUDGET', 'PROMPT_BUILD'}:
        with map_job_progress(check, check), pytest.raises(HTTPException) as error:
            asyncio.run(cumulative.ensure_map(OWNER, model_source=source))
        assert error.value.status_code == 503
        assert seen == ([('DIRECT', 'PLAN')] if rejected_phase == 'PROVIDER'
                        else [('DIRECT', 'PLAN'), ('DIRECT', 'NODES')])
        assert ownership_checks == ([seen] if rejected_phase == 'PROVIDER' else [])
        assert not commits
        return
    if retry_merge:
        import astor_job_queue as queue
        import astor_worker as worker

        first = queue._row_to_job(dict(job_key='myprofile_latest_refresh:' + OWNER,
            job_type='myprofile_latest_refresh_v1', user_id=OWNER, attempts=1, max_attempts=8))
        claims, storage_calls = [], []
        if new_worker or retry_merge == 'storage-unavailable':
            first = replace(first, status='running', worker_id='worker-one',
                started_at='2026-11-28T21:00:00+00:00', updated_at='2026-11-28T21:00:00+00:00',
                run_after='2026-11-28T21:00:00+00:00')
        if new_worker:
            stage_resume_storage(db, merge_phases=retry_merge != 'restart-relations-legacy-db')
            result = db.query('''insert into public.astor_jobs
                (job_key,user_id,job_type,status,attempts,worker_id,started_at,updated_at,run_after)
                values ($1,$2,$3,$4,$5,$6,$7,$8,$9)''',
                [first.job_key, OWNER, first.job_type, first.status, first.attempts, first.worker_id,
                 first.started_at, first.updated_at, first.run_after])
            assert 'code' not in result, result

            async def checkpoint_rpc(name, payload, **kwargs):
                if (retry_merge == 'restart-relations-legacy-db'
                        and name == 'analysis_map_merge_phase_resume_v1'):
                    return httpx.Response(404)
                value = await db_rpc(name, payload)
                return httpx.Response(200, content=json.dumps(value, ensure_ascii=False))

            class WatchdogClock(datetime):
                instant = datetime.fromisoformat(first.started_at)

                @classmethod
                def now(cls, tz=None):
                    return cls.instant.astimezone(tz or timezone.utc)

            async def queue_get(path, **kwargs):
                assert path == '/rest/v1/astor_jobs'
                return httpx.Response(200, json=db.query(
                    'select * from public.astor_jobs where status=\'running\'')['rows'])

            async def queue_patch(path, json, params, **kwargs):
                assert path == '/rest/v1/astor_jobs'
                changes, conditions = [], []
                args = []
                for key, value in json.items():
                    args.append(value)
                    changes.append(f'{key} = ${len(args)}')
                for key, value in params.items():
                    if key == 'select':
                        continue
                    if value == 'is.null':
                        conditions.append(f'{key} is null')
                        continue
                    assert value.startswith('eq.')
                    args.append(value[3:])
                    conditions.append(f'{key} = ${len(args)}')
                sql = 'update public.astor_jobs set ' + ', '.join(changes) + ' where ' + ' and '.join(
                    conditions) + ' returning *'
                result = db.query(sql, args, error_message=True)
                assert 'code' not in result, result
                return httpx.Response(200, json=result['rows'])

            monkeypatch.setattr(queue, 'sb_post_rpc', checkpoint_rpc)
            monkeypatch.setattr(queue, 'sb_get', queue_get)
            monkeypatch.setattr(queue, 'sb_patch', queue_patch)
            monkeypatch.setattr(queue, 'ensure_supabase_config', lambda: None)
            monkeypatch.setattr(queue, 'datetime', WatchdogClock)
        elif retry_merge == 'storage-unavailable':
            async def checkpoint_rpc(name, payload, **kwargs):
                if name == 'analysis_map_merge_phase_resume_v1':
                    storage_calls.append('merge')
                else:
                    assert name == 'analysis_map_stage_resume_v1'
                    storage_calls.append('refresh' if payload.get('p_refresh') else 'write')
                return httpx.Response(503)

            monkeypatch.setattr(queue, 'sb_post_rpc', checkpoint_rpc)

        async def verify_claim(claim):
            if new_worker:
                await queue.renew_map_job_progress(claim)
            claims.append(claim.attempts)
            await check()

        async def generate(user_id):
            return await cumulative.ensure_map(user_id, model_source=source)

        async def worker_retry():
            nonlocal source
            if new_worker:
                with pytest.raises(asyncio.CancelledError):
                    await worker._run_map_job(first, generate)
            elif rate_limited:
                with pytest.raises(HTTPException, match='analysis_model_rate_limited') as error:
                    await worker._run_map_job(first, generate)
                assert error.value.status_code == 429 and error.value.headers == {'Retry-After': '180'}
            else:
                with pytest.raises(HTTPException, match='analysis_model_source_unavailable'):
                    await worker._run_map_job(first, generate)
            assert not commits
            assert set(claims) == {1}
            claims.clear()
            if retry_merge == 'merge-relations-invalid-cache':
                _, _, history, _ = next(iter(worker._map_history_retries.values()))
                history.merge_phases['NODES'][1]['raw'] += ' '
            second = replace(first, attempts=2)
            if new_worker:
                assert not worker._map_history_retries
                source = new_source()
                saved = db.query('select leaves from analysis_history_internal.map_stage_resume')['rows'][0]['leaves']
                assert len(saved) == 2
                if retry_merge == 'restart-invalid':
                    ref = next(iter(saved))
                    result = db.query('''update analysis_history_internal.map_stage_resume
                        set leaves=jsonb_set(leaves, array[$1,'messages_sha256'], to_jsonb(repeat('f',64)))''', [ref])
                    assert 'code' not in result, result
                if retry_merge in {'restart-relations', 'restart-relations-invalid-cache'}:
                    checkpoint = db.query('select merge_checkpoint from analysis_history_internal.map_stage_resume')[
                        'rows'][0]['merge_checkpoint']
                    assert set(checkpoint['phases']) == {'PLAN', 'NODES'}
                    assert checkpoint['phases']['NODES']['receipt']['raw_sha256'] == merge_hashes['NODES']
                if retry_merge == 'restart-relations-invalid-cache':
                    result = db.query("""update analysis_history_internal.map_stage_resume
                        set merge_checkpoint=jsonb_set(merge_checkpoint, '{phases,NODES,receipt,raw_sha256}',
                        to_jsonb(repeat('f',64)))""")
                    assert 'code' not in result, result
                for role in ('anon', 'authenticated', 'service_role'):
                    denied = db.query('select leaves from analysis_history_internal.map_stage_resume', role=role)
                    assert denied['code'] == '42501'
                # Advance the actual watchdog's clock past the live 30-minute
                # threshold. Age the SQL row by the same time in this fixture.
                WatchdogClock.instant += timedelta(seconds=1799)
                assert await queue.requeue_stale_running_jobs(stale_running_seconds=1800) == 0
                WatchdogClock.instant += timedelta(seconds=61)
                aged = db.query("""update analysis_history_internal.map_stage_resume
                    set expires_at=expires_at-interval '31 minutes'
                    returning extract(epoch from expires_at-clock_timestamp()) as tolerance""")
                assert 500 < float(aged['rows'][0]['tolerance']) <= 540
                assert await queue.requeue_stale_running_jobs(stale_running_seconds=1800) == 1
                queued = queue._row_to_job(db.query('select * from public.astor_jobs')['rows'][0])
                assert queued.status == 'queued' and queued.attempts == 1
                second = await queue.claim_job(job_key=queued.job_key, worker_id='worker-two',
                    attempts=queued.attempts, candidate=queued)
                assert second and second.worker_id == 'worker-two' and second.attempts == 2
            result = await worker._run_map_job(second, generate)
            assert set(claims) == {2} and not worker._map_history_retries
            if retry_merge == 'storage-unavailable':
                assert storage_calls == ['write', *['refresh'] * 3, 'write', 'write', 'write',
                    *['merge', 'refresh'] * 3]
            if new_worker:
                persisted = commits[0]['p_private_evidence']['graph']['meaning_review']['history_synthesis']
                assert {item['leaf_request_ref']: item['raw'] for item in persisted['leaf_candidates']} == {
                    key: payload['raw'] for key, payload in saved.items()}
                assert 'code' not in db.query("update public.astor_jobs set status='done'")
                assert db.query('select leaves from analysis_history_internal.map_stage_resume')['rows'] == []
            return result

        monkeypatch.setattr(worker, '_map_history_retries', {})
        monkeypatch.setattr(worker, 'check_map_job_owner', verify_claim)
        monkeypatch.setattr(worker, 'renew_map_job_progress', verify_claim)
        result = asyncio.run(worker_retry())
    else:
        with map_job_progress(check, check):
            result = asyncio.run(cumulative.ensure_map(OWNER, model_source=source))
    readback = asyncio.run(cumulative.read_maps(OWNER, limit=1))

    phases = core.SEMANTIC_MAP_NODE_LOCAL_V4_PHASES
    direct_phases = phases[:phases.index(rejected_phase)]
    interrupted_index = phases.index(interrupted_phase)
    resumed_index = (interrupted_index if retry_merge and interrupted_stage == 'MERGE'
        and (not new_worker or retry_merge == 'restart-relations') else 0)
    if retry_merge in {'merge-relations-invalid-cache', 'restart-relations-invalid-cache'}:
        resumed_index = phases.index('NODES')
    assert seen == ([('DIRECT', phase) for phase in direct_phases]
        + ([('LEAF', 'PLAN')] if retry_merge == 'leaf-plan-rate-limited' else [])
        + [('LEAF', phase) for _ in range(2) for phase in phases]
        + ([('LEAF', 'RELATIONS')] if retry_merge == 'leaf-relations-rate-limited' else [])
        + ([('MERGE', phase) for phase in phases[:interrupted_index + 1]]
            if retry_merge and interrupted_stage == 'MERGE' else [])
        + ([('LEAF', phase) for phase in phases] if retry_merge == 'restart-invalid' else [])
        + [('MERGE', phase) for phase in phases[resumed_index:]])
    assert ownership_checks[0] == seen[:len(direct_phases)]
    assert ownership_checks[-1] == seen
    assert len(commits) == 1
    if retry_merge:
        assert len(snapshots) == 2
        assert snapshots[0][0] == snapshots[1][0] and snapshots[0][1] != snapshots[1][1]
        assert commits[0]['p_end'] == snapshots[0][1]
    assert commits[0]['p_private_evidence']['coverage']['source_count'] == 2
    assert set(commits[0]['p_private_evidence']['source_record_refs']) == set(leaf_refs)
    assert commits[0]['p_private_evidence']['graph']['meaning_review']['node_local_plan']['phase_raw_hashes'] == [
        merge_hashes[phase] for phase in phases]
    assert result['refreshed'] and readback['items'][0]['id'] == result['report_id']


def test_storage_rejects_revised_claim_and_material_and_deletes_expired_leaves(sql_source):
    db, rpc = sql_source
    stage_resume_storage(db)
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    at = '2026-11-28T21:00:00+00:00'
    job = 'myprofile_latest_refresh:' + OWNER
    job_type = 'myprofile_latest_refresh_v1'
    assert 'code' not in db.query('''insert into public.astor_jobs
        (job_key,user_id,job_type,status,attempts,worker_id,started_at,updated_at,run_after)
        values ($1,$2,$3,'running',1,'current',$4,$4,$4)''', [job, OWNER, job_type, at])
    read = dict(p_job_key=job, p_user_id=OWNER, p_job_type=job_type, p_worker_id='current',
        p_attempt=1, p_started_at=at, p_updated_at=at, p_run_after=at,
        p_source_guard='analysis-db-cumulative-v1:' + 'a' * 64, p_tier='premium',
        p_period_start='2026-11-28T20:00:00+00:00', p_model_binding='b' * 64)
    body = '入力とは別に生成された受理済み応答'
    leaf = 'analysis-semantic-stage:' + 'c' * 64
    write = dict(p_period_end=at, p_parent_ref='analysis-semantic-request:' + 'd' * 64,
        p_leaf_ref=leaf, p_receipt=dict(raw=body, raw_sha256=sha256(body.encode()).hexdigest(),
            messages_sha256='e' * 64))
    merge = dict(p_period_end=at, p_parent_ref=write['p_parent_ref'], p_merge_ref='analysis-semantic-stage:' + '1' * 64)
    phase = dict(p_phase='PLAN', p_receipt=dict(tokens=100, receipt={**write['p_receipt'],
        'phase': 'PLAN', 'finish_reason': 'stop', 'completion_tokens': 20, 'logical_messages_sha256': '2' * 64}))
    async def check_storage():
        async def checkpoint(**changes):
            return await rpc('analysis_map_stage_resume_v1', {**read, **changes})

        def expires_at():
            return db.query('select expires_at from analysis_history_internal.map_stage_resume')['rows'][0]['expires_at']

        async def merge_checkpoint(**changes):
            return await rpc('analysis_map_merge_phase_resume_v1', {**read, **merge, **changes})

        assert await merge_checkpoint(**phase) is None
        assert await checkpoint(**write) == {}
        expires = expires_at()
        assert await checkpoint(**write) == {}
        assert (await checkpoint())['leaves'][leaf]['raw'] == body
        assert expires_at() == expires
        assert await checkpoint(p_parent_ref='analysis-semantic-request:' + 'a' * 64, p_refresh=True) is None
        assert expires_at() == expires
        assert await checkpoint(p_parent_ref=write['p_parent_ref'], p_refresh=True) == {}
        assert expires_at() > expires
        assert await merge_checkpoint(**phase) == {}
        expires = expires_at()
        assert await merge_checkpoint(**phase) == {}
        assert await merge_checkpoint() == {'PLAN': phase['p_receipt']}
        assert expires_at() == expires
        assert await merge_checkpoint(p_merge_ref='analysis-semantic-stage:' + '3' * 64) == {}
        assert await merge_checkpoint(p_period_end='2026-11-28T21:00:01+00:00') is None
        assert await merge_checkpoint(p_worker_id='old') is None
        assert await checkpoint(p_worker_id='old') is None
        assert await checkpoint(p_user_id='eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee') is None
        assert (await checkpoint())['leaves'][leaf]['raw'] == body
        assert await checkpoint(p_model_binding='f' * 64) is None
        assert await checkpoint() is None
        assert await checkpoint(**write) == {}
        assert await checkpoint(p_source_guard='analysis-db-cumulative-v1:' + 'f' * 64) is None
        assert await checkpoint() is None
        assert await checkpoint(**write) == {}
        rs = db.query("update analysis_history_internal.map_stage_resume set expires_at=now()-interval '1 second'")
        assert 'code' not in rs, rs
        await rpc('purge_analysis_map_stage_resume_v1', {})
        assert db.query('select job_key from analysis_history_internal.map_stage_resume')['rows'] == []
        assert await checkpoint(**write) == {}

        # Capacity deferral retains this attempt number, so the real storage
        # trigger retains admitted leaves. A new lease is still mandatory.
        for attempt_at in ('2026-11-28T21:00:05+00:00', '2026-11-28T21:00:10+00:00'):
            assert 'code' not in db.query('''update public.astor_jobs set status='queued', run_after=$1,
                last_error='analysis_model_provider_busy' ''', [attempt_at])
            assert await checkpoint() is None
            assert 'code' not in db.query('''update public.astor_jobs set status='running', worker_id='next',
                started_at=$1, updated_at=$1, run_after=$1''', [attempt_at])
            assert await checkpoint() is None
            read.update(p_worker_id='next', p_started_at=attempt_at, p_updated_at=attempt_at, p_run_after=attempt_at)
            assert (await checkpoint())['leaves'][leaf]['raw'] == body

        assert 'code' not in db.query(
            "update public.astor_jobs set last_error='map_updated_while_running'")
        assert await checkpoint(**write) is None
        assert db.query('select job_key from analysis_history_internal.map_stage_resume')['rows'] == []

    asyncio.run(check_storage())


def test_later_prompt_can_exceed_limit_when_plan_fits_without_exhausting_output_tokens(caplog):
    snapshot = source_snapshot(91, tier='premium')
    for i, row in enumerate(snapshot['members']):
        row['original']['memo'] = (f'予算の条件{i}と納期を考え、締め切りを担当課へ確認し、会議に参加するか確かめた。'
            if i < 38 else '')
        row['original']['memo_action'] = (f'資料の手順{i}を確かめて、担当者へ聞いた条件を照合してから、担当者へ確認した。'
            if i % 5 == 0 else '')
    profile = core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE
    prepared = maps.prepare_semantic_map(OWNER, snapshot, prompt_version=profile,
        primary_structures='karen.v3', recover_witnessed_structures=True)
    fields = json.loads(prepared.material_json)['fields'][:48]
    units = [[(f['field'], f['text']) for f in fields[i:i + 4]] for i in range(0, len(fields), 4)]
    raw = plan_packet(prepared, [[roots[:3], roots[3:]] for roots in units])
    admitted = core.admit_semantic_node_local_v4_plan_response(prepared, raw)
    nodes_prompt = core.semantic_node_local_v4_wire_messages(prepared, 'NODES', plan=admitted)
    assert cumulative.prepare_semantic_history_batches(prepared) == ()
    assert len(core.semantic_map_canonical(nodes_prompt).encode()) > sources.SEMANTIC_MAX_PROMPT_BYTES
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(json.loads(body['messages'][1]['content'])['author_phase'])
        return httpx.Response(200, json=dict(model='synthetic-v24', usage=dict(completion_tokens=1000),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=json.dumps(raw)))]))

    source = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://synthetic.invalid/chat/completions',
        model='synthetic-v24', api_key='synthetic-only', transport=httpx.MockTransport(handler),
        semantic_prompt_version=profile)
    with pytest.raises(sources.AnalysisDirectHistoryPromptTooLarge):
        asyncio.run(source(prepared))
    assert seen == ['PLAN']
    assert 'phase=NODES stage=prompt_bytes http_status=None' in caplog.text
