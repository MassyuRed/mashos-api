"""Owner answers enter normal MAP through the actual saved-source boundary."""
from copy import deepcopy
from hashlib import sha256
import json
from uuid import UUID, uuid4
from unittest.mock import AsyncMock

import httpx
import pytest

import analysis_cumulative_service as cumulative
import analysis_model_source as model_sources
import analysis_plan_source_choices as choices
import analysis_semantic_map as semantic
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as admission
from cocolon_meaning_experience_engine.cores.analysis.source_adapter import DEEP_INSIGHT_ANSWER_ROLE
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_cumulative_model_source import sql_source
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_merge_scoped_commitments import choice_sql_source
from test_analysis_node_local_native_profile import accepts, probe
from test_analysis_v24_progress_transport import successful_response
from test_emlis_natural_reply_application import _synthetic_provider_consent, natural_case
from test_emlis_q2_application import answer, run
from test_emlis_q3_application import qdb

QUESTION_ID = str(UUID(int=200))
OTHER = str(UUID(int=777))
QUESTION = '意見が違うとき、どんな反応だと本音を話しやすいですか？'
ANSWER = '最後まで話を聞いてくれるとき、私は本音を話しやすいです。'
NOTE = '私は会議の資料を机に置いた。'
RECEIVED_MAP_MIGRATIONS = (
    '20261003134440_analysis_observed_artifacts.sql',
    '20261004041627_analysis_period_comparison.sql',
    '20261101080144_cumulative_watashi_map.sql',
    '20261107071033_analysis_semantic_map_wire.sql',
    '20261114032520_analysis_interpretation_correction_sources.sql',
    '20261114120000_analysis_if_route_artifacts.sql',
    '20261114123000_analysis_emlis_material_handoff.sql',
    '20261114132000_analysis_map_interpretation_corrections.sql',
    '20261114133000_analysis_map_correction_handoff.sql',
    '20261121132000_deep_insight_questions.sql',
    '20261121133000_analysis_deep_insight_answer_handoff.sql',
)


@pytest.fixture
def consent_for_map_owner(monkeypatch):
    """Bind only the isolated map owner. Natural cases bind their own user."""
    with _synthetic_provider_consent(OWNER, monkeypatch):
        yield


@pytest.fixture(scope='module')
def received_map_db(qdb):
    for name in RECEIVED_MAP_MIGRATIONS:
        sql_script(qdb, name)
    return qdb


def answer_row():
    return dict(original=dict(id=QUESTION_ID, created_at='2026-11-20T15:00:00+00:00',
            memo=ANSWER, memo_action='', category=[], emotions=[], emotion_details=[]),
        thread=None, events=[], deep_insight=dict(user_id=OWNER, lane='records', theme=None,
            question_text=QUESTION, issued_on='2026-11-21'))


def test_v24_reads_answer_as_its_own_record_and_question_as_non_evidence():
    snap = source_snapshot(0)
    snap.update(now='2026-11-21T05:00:00+00:00', period_end='2026-11-21T05:00:00+00:00',
        period_start='2026-11-20T15:00:00+00:00', members=[answer_row()])
    prepared = semantic.prepare_semantic_map(OWNER, snap,
        prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    material = json.loads(prepared.material_json)
    assert material['records'][0]['deep_insight_question'] == QUESTION
    assert material['fields'][0]['source_role'] == DEEP_INSIGHT_ANSWER_ROLE
    assert material['fields'][0]['text'] == ANSWER
    assert '質問の仮説や前提を本人が認めたと決めず' in prepared.messages()[0]['content']
    source, = prepared.frozen.sources
    assert ANSWER.encode() in source.envelope.raw_utf8
    assert QUESTION.encode() not in source.envelope.raw_utf8
    with pytest.raises(ValueError):
        admission._semantic_map_evidence(prepared, dict(field=1, quote='意見が違うとき'))
    changed = deepcopy(snap)
    changed['members'][0]['deep_insight']['user_id'] = OTHER
    with pytest.raises(ValueError, match='analysis_saved_owner_mismatch'):
        semantic.prepare_semantic_map(OWNER, changed)


def _received_answer_plan(prepared, material, fields, selected, value):
    binding, = material['received_answer_thoughts']
    field_text = {field['field']: field['text'] for field in fields}

    def source(number):
        text = field_text[number]
        return dict(quote=selected.get((number, text), text), field=number)

    def node(index, *roots):
        return dict(node_id=f'n{index}', units=[dict(evidence=[root]) for root in roots])

    thought = source(binding['thought_field'])
    action = source(binding['action_field'])
    supplement = source(binding['answer_field'])
    insight = source(next(field['field'] for field in fields if field['source_role'] == DEEP_INSIGHT_ANSWER_ROLE))
    # The model selected the four complete sources and gave action its own
    # unit. Admission separates that unit into a node before NODES authors text.
    authored = dict(node_id='n1', units=[dict(evidence=[thought, supplement]), dict(evidence=[action])])
    value.update(source_choices_sha256=material['source_choices_sha256'],
        nodes=[authored, node(2, insight)])

    # The earlier model output attached the supplement to the action and
    # repeated it beside the thought, even though the original did not link them.
    repeated = [node(1, action, supplement), node(2, insight), node(3, thought, supplement)]
    merged = [dict(node_id='n1', units=[dict(evidence=[thought, supplement, action])]), node(2, insight)]
    for invalid in (repeated, merged):
        with pytest.raises(admission.AnalysisSemanticMapError,
                          match='analysis_semantic_plan_received_answer_scope_invalid'):
            admission.admit_semantic_node_local_v4_plan_response(prepared, dict(value, nodes=invalid))


def v24_provider(calls, *, received_case=False, plan_packet=None, scoped_node_guide=None, meaning_by_source=None):
    received_prepared = None
    received_plan = received_nodes = received_plan_raw = None

    def handler(request):
        nonlocal received_plan, received_nodes, received_plan_raw
        messages = json.loads(request.content)['messages']
        material = json.loads(messages[1]['content'])
        phase = material['author_phase']
        calls.append((phase, material))
        schema = probe.semantic_output_schema(messages)['properties']
        value = dict(schema_version=schema['schema_version']['enum'][0])
        if phase == 'PLAN':
            restored, table, _ = choices.restore_view(material)
            selected = {(field, quote): cue for (field, cue), quote in table.items()}
            if plan_packet is not None:
                value = plan_packet
            elif received_prepared is not None:
                _received_answer_plan(received_prepared, material, restored['fields'], selected, value)
            else:
                nodes, original_heads = [], {}
                for f in restored['fields']:
                    number, text = f['field'], f['text']
                    unit = dict(evidence=[dict(quote=selected.get((number, text), text), field=number)])
                    if f['source_role'] == 'SUPPLEMENTAL_ANSWER':
                        original_heads[f['record']]['units'].append(unit)
                    else:
                        node = dict(units=[unit])
                        nodes.append(node)
                        if f['source_role'] in {'ORIGINAL_INPUT', DEEP_INSIGHT_ANSWER_ROLE}:
                            original_heads.setdefault(f['record'], node)
                first_nodes = list(original_heads.values())
                ordered = first_nodes + [node for node in nodes if node not in first_nodes]
                value.update(source_choices_sha256=material['source_choices_sha256'],
                    nodes=[dict(node_id=f'n{index}', units=node['units']) for index, node in enumerate(ordered, 1)])
        elif phase == 'NODES':
            nodes = {}
            protected = {scope[key] for scope in material.get('received_answer_thoughts', ())
                         for key in ('thought_field', 'action_field')}
            for node in material['plan']['nodes']:
                ref = node['node_id']
                spec = schema['nodes']['properties'][ref]['properties']
                root = node['units'][0]['evidence'][0]
                text = root['quote']
                units = {}
                for index, selected_unit in enumerate(node['units'], 1):
                    unit_id = f'u{index}'
                    unit = spec['units']['properties'][unit_id]['properties']
                    quote = selected_unit['evidence'][0]['quote']
                    facts = {key: shape.get('enum', [quote])[0]
                             for key, shape in unit['fact_parts']['properties'].items()}
                    units[unit_id] = dict(evidence_ref=f'{ref}.{unit_id}',
                        source_mode='PERSON_JUDGMENT' if quote == ANSWER else 'RECORDED',
                        fact_parts=facts, unknowns=[])
                nodes[ref] = dict(units=units,
                    node_kind='SELF_POSITION' if text == ANSWER else 'CHOICE_OUTPUT', perspective='SELF',
                    title=spec['title'].get('enum', [text])[0], meaning=spec['meaning'].get('enum', [text])[0])
                if meaning_by_source and text in meaning_by_source:
                    nodes[ref]['meaning'] = meaning_by_source[text]
                if root['field'] in protected or (received_prepared is not None and text == ANSWER):
                    nodes[ref].update(title=text, meaning='')
            value.update(plan_sha256=schema['plan_sha256']['enum'][0], nodes=nodes)
            if scoped_node_guide is not None:
                prepared, titles = scoped_node_guide
                raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
                facts = probe._semantic_wire_fact_sources(messages)
                dated_records = probe._semantic_wire_dated_records(material)
                assert probe._occurrence_duplicate_prefix(raw, facts)
                assert not probe._occurrence_duplicate_prefix(raw, facts, dated_records=dated_records)
                assert probe._occurrence_duplicate_prefix(raw, facts,
                    dated_records=dict.fromkeys(dated_records, 1))
                assert probe._occurrence_duplicate_prefix(raw, facts,
                    dated_records=dict(list(dated_records.items())[:1]))
                ordinary_material = dict(material)
                del ordinary_material['received_answer_thoughts']
                ordinary_messages = [messages[0], dict(role='user',
                    content=json.dumps(ordinary_material, ensure_ascii=False))]
                ordinary_nodes = probe.semantic_output_schema(ordinary_messages)['properties']['nodes']['properties']
                for node in material['plan']['nodes']:
                    ref = node['node_id']
                    spec = schema['nodes']['properties'][ref]
                    if ref not in titles:
                        assert spec == ordinary_nodes[ref]
                        continue
                    assert spec['properties']['title']['enum'] == titles[ref]
                    assert spec['properties']['meaning']['enum'] == ['']
                    changes = [('meaning', '発表後、褒められたことを重く受け止めた。')]
                    if len(node['units']) == 2:
                        changes.append(('title', node['units'][1]['evidence'][0]['quote']))
                    for field, wrong in changes:
                        changed = deepcopy(value)
                        changed['nodes'][ref][field] = wrong
                        assert accepts(changed, ordinary_messages)
                        assert not accepts(changed, messages)
                        with pytest.raises(admission.AnalysisSemanticMapError,
                                           match='analysis_semantic_node_received_answer_scope_invalid'):
                            admission.admit_semantic_node_local_v4_nodes_response(
                                prepared, material['plan'], changed)
            for node in material['plan']['nodes']:
                if received_prepared is None or node['units'][0]['evidence'][0]['field'] not in protected:
                    continue
                wrong_meaning = deepcopy(value)
                wrong_meaning['nodes'][node['node_id']]['meaning'] = '発表後、褒められたことを重く受け止めた。'
                with pytest.raises(admission.AnalysisSemanticMapError,
                                  match='analysis_semantic_node_received_answer_scope_invalid'):
                    admission.admit_semantic_node_local_v4_nodes_response(
                        received_prepared, material['plan'], wrong_meaning)
            if received_prepared is not None:
                received_plan = material['plan']
                received_nodes = admission.admit_semantic_node_local_v4_nodes_response(
                    received_prepared, received_plan, value)
        else:
            registry = material['candidate_nodes']
            overview = dict(node_refs=[node['node_id'] for node in registry])
            if 'title_proposal' in schema['overview']['properties']:
                overview.update(title_proposal='', title=choices.WholeMapTitle(material, registry).neutral)
            elif received_prepared is not None:
                overview['title'] = '2件の記録を振り返って'
            else:
                overview['title'] = '書き残した判断と行動'
            value.update(nodes_sha256=schema['nodes_sha256']['enum'][0],
                qualification_review={}, edges=[], overview=overview)
            if received_prepared is not None:
                assert overview['title'] == '2件の記録を振り返って'
                wrong_title = '発表後に褒められた経験と本音'
                wrong_overview = dict(overview, title=wrong_title)
                if 'title_proposal' in overview:
                    wrong_overview['title_proposal'] = wrong_title
                with pytest.raises(admission.AnalysisSemanticMapError,
                                  match='analysis_semantic_relation_received_answer_scope_invalid'):
                    admission.semantic_node_local_v4_relations(received_prepared, received_plan, received_nodes,
                        dict(value, overview=wrong_overview))
        assert accepts(value, messages), phase
        raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
        if received_prepared is not None and phase == 'PLAN':
            received_plan_raw = raw
        return successful_response(raw)

    provider = model_sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://synthetic-analysis.invalid/chat/completions',
        model='test-model', api_key='synthetic-test', semantic_prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
        transport=httpx.MockTransport(handler))
    if received_case:
        complete = provider._node_local_v4

        async def capture_prepared(prepared, **kwargs):
            nonlocal received_prepared
            received_prepared = prepared
            try:
                response = await complete(prepared, **kwargs)
            except RuntimeError as error:
                phase = calls[-1][0] if calls else 'request setup'
                pytest.fail(f'V24 admission failed after {phase}: {error.__context__ or error}')
            receipt = json.loads(response.raw)['phases'][0]
            assert receipt['phase'] == 'PLAN' and receipt['raw'] == received_plan_raw
            return response

        provider._node_local_v4 = capture_prepared
    return provider


@pytest.mark.parametrize('prior_map', [False, True])
@pytest.mark.usefixtures('consent_for_map_owner')
def test_plus_theme_answer_updates_v24_map_through_provider_and_database(sql_source, monkeypatch, prior_map):
    pytest.importorskip('lmformatenforcer')
    db, rpc = sql_source
    for name in ('20261107071033_analysis_semantic_map_wire.sql',
                 '20261114032520_analysis_interpretation_correction_sources.sql',
                 '20261114120000_analysis_if_route_artifacts.sql',
                 '20261114123000_analysis_emlis_material_handoff.sql',
                 '20261114132000_analysis_map_interpretation_corrections.sql',
                 '20261114133000_analysis_map_correction_handoff.sql'):
        sql_script(db, name)
    for user in (OWNER, OTHER):
        assert 'code' not in db.query('insert into auth.users values ($1)', [user])
        assert 'code' not in db.query("insert into public.profiles values ($1,'plus')", [user])

    if prior_map:
        original = source_snapshot(1)['members'][0]['original']
        assert 'code' not in db.query('insert into public.emotions values ($1,$2,$3,$4,$5,$6,$7,$8)',
            [original['id'], OWNER, original['created_at'], NOTE, '', original['category'],
             original['emotions'], json.dumps(original['emotion_details'])])

    def snapshot(owner=OWNER):
        return run(rpc('analysis_cumulative_source_snapshot', {'p_user_id':owner}))

    before = snapshot()['guard']
    for name in ('20261121132000_deep_insight_questions.sql',
                 '20261121133000_analysis_deep_insight_answer_handoff.sql',
                 '20261121134000_deep_insight_grounded_questions.sql'):
        sql_script(db, name)
    assert snapshot()['guard'] == before
    calls = []
    provider = v24_provider(calls)
    old = run(cumulative.ensure_map(OWNER, model_source=provider)) if prior_map else None
    assert 'code' not in db.query('''insert into public.deep_insight_questions
        (id,user_id,lane,theme,question_text,issued_on,question_key,text_key)
        values ($1,$2,'theme','人間関係',$3,(now() at time zone 'Asia/Tokyo')::date,'question-key','text-key')''',
        [QUESTION_ID, OWNER, QUESTION])
    assert snapshot()['guard'] == before
    assert len(snapshot()['members']) == int(prior_map)
    if old:
        assert run(cumulative.read_maps(OWNER, limit=1))['items'][0]['id'] == old['report_id']
    answered = run(rpc('deep_insight_answer', dict(p_user_id=OWNER,
        p_question_id=QUESTION_ID, p_answer_text=ANSWER)))
    assert answered['inserted'] and answered['question']['answer_text'] == ANSWER
    snap = snapshot()
    assert snap['guard'] != before and not snapshot(OTHER)['members']
    assert snap['members'][-1]['original']['memo'] == ANSWER
    assert not run(cumulative.read_maps(OWNER, limit=1))['items']
    if old:
        assert run(cumulative.read_maps(OWNER, history=True))['items'][0]['id'] == old['report_id']
        assert run(rpc('analysis_if_sources_current', dict(p_user_id=OWNER, p_guard=before,
            p_refs=[original['id']])))

    import astor_job_queue as queue
    monkeypatch.setenv('ASTOR_WORKER_QUEUE_ENABLED', 'true')
    monkeypatch.setattr(cumulative, 'map_refresh_status', AsyncMock(side_effect=[None, 'queued']))
    enqueued = AsyncMock()
    monkeypatch.setattr(queue, 'enqueue_job', enqueued)
    assert run(cumulative.request_map_refresh(OWNER, trigger='deep_insight_answer')) == 'queued'
    assert run(cumulative.request_map_refresh(OWNER)) == 'queued'
    assert enqueued.await_count == 1
    assert enqueued.await_args.kwargs['payload']['force'] is False

    current = run(cumulative.ensure_map(OWNER, model_source=provider))
    report = current['report_id']
    assert [phase for phase, _ in calls] == ['PLAN', 'NODES', 'RELATIONS'] * (1 + int(prior_map))
    assert all(any(record.get('deep_insight_question') == QUESTION for record in material['records'])
        for _, material in calls[-3:])
    assert report is not None and current['refreshed']
    saved = run(cumulative.read_maps(OWNER, report_id=report))['items'][0]
    assert saved['content_text'] == current['content_text'] and ANSWER in saved['content_text']
    assert len(calls) == 3 * (1 + int(prior_map))
    evidence = run(cumulative.map_evidence(OWNER, report, f'n{1 + int(prior_map)}'))['items']
    assert evidence[0]['deep_insight'] == dict(question_text=QUESTION, answer_text=ANSWER)
    assert evidence[0]['id'] == QUESTION_ID and evidence[0]['version_state'] == 'CURRENT'
    assert not run(cumulative.read_maps(OTHER, report_id=report))['items']
    assert 'code' not in db.query('delete from public.deep_insight_questions where id=$1', [QUESTION_ID])
    assert not run(cumulative.read_maps(OWNER, report_id=report, history=True))['items']


def test_plus_map_keeps_historical_emlis_and_current_theme_answers_separate(natural_case, received_map_db, monkeypatch):
    qdb = received_map_db
    thought, action, supplement = '褒められたのに、嬉しくなかった。', '会議で発表した。', 'その時は重かった。'
    user, parent, emlis, _ = natural_case
    assert 'code' not in qdb.query("update public.emotions set memo=$2,memo_action=$3 where id=$1",
        [parent, thought, action])
    initial = run(emlis.start(user, parent))
    assert initial['pending_question']['text'] == '「褒められた」は、あなたにはどんな意味として届きましたか。'
    refined = run(answer(emlis, user, initial, supplement))
    assert refined['body_state'] == 'REFINED' and refined['answer_assessment'] == 'RESOLVED'
    assert 'code' not in qdb.query("update public.profiles set subscription_tier='plus' where id=$1", [user])
    assert 'code' not in qdb.query("""insert into public.deep_insight_questions
        (id,user_id,lane,theme,question_text,issued_on,question_key,text_key)
        values ($1,$2,'theme','人間関係',$3,(now() at time zone 'Asia/Tokyo')::date,'question-key','text-key')""",
        [QUESTION_ID, user, QUESTION])

    async def rpc(name, payload):
        args = ','.join(f'{key} => ${i}' for i, key in enumerate(payload, 1))
        values = [json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
                  for value in payload.values()]
        result = qdb.query(f'select public.{name}({args}) as value', values, 'service_role')
        assert 'code' not in result, result
        return result['rows'][0]['value']

    issued_answer = run(rpc('deep_insight_answer', dict(p_user_id=user, p_question_id=QUESTION_ID, p_answer_text=ANSWER)))
    assert issued_answer['inserted'] and issued_answer['question']['id'] == QUESTION_ID
    snap = run(rpc('analysis_cumulative_source_snapshot', {'p_user_id': user}))
    assert snap['tier'] == 'plus' and [row['original']['id'] for row in snap['members']] == [parent, QUESTION_ID]
    prepared = semantic.prepare_semantic_map(user, snap, prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    material = json.loads(prepared.material_json)
    assert not material.get('answered_feeling_circumstances')
    fields = material['fields']
    expected = [(1, 'ORIGINAL_INPUT', 'memo', thought), (1, 'ORIGINAL_INPUT', 'memo_action', action),
                (1, 'SUPPLEMENTAL_ANSWER', 'memo', supplement), (2, DEEP_INSIGHT_ANSWER_ROLE, 'memo', ANSWER)]
    assert [(field['record'], field['source_role'], field['field_path'], field['text']) for field in fields] == expected
    binding, = material['received_answer_thoughts']
    assert {key: binding[key] for key in ('record', 'thought_field', 'action_field', 'answer_field')} == dict(
        record=1, thought_field=1, action_field=2, answer_field=3)
    assert [thought[start:end].rstrip('。') for start, end in binding['thought_ranges']] == [
        '褒められた', '嬉しくなかった']
    assert [(row.saved_record_ref, len(row.child_source_envelope_refs)) for row in prepared.frozen.members] == [
        (parent, 2), (QUESTION_ID, 1)]

    pytest.importorskip('lmformatenforcer')
    calls = []
    provider = v24_provider(calls, received_case=True)
    monkeypatch.setattr(cumulative, '_rpc', rpc)
    monkeypatch.setattr(cumulative, 'observed_mode', lambda: 'development')
    monkeypatch.setattr(cumulative, '_queue_map_update_notification', AsyncMock())
    current = run(cumulative.ensure_map(user, model_source=provider))
    report = current['report_id']
    assert report and current['refreshed']
    assert current['map_context']['processed_count'] == current['map_context']['mapped_count'] == 2
    assert current['map_context']['excluded_count'] == 0
    assert [phase for phase, _ in calls] == ['PLAN', 'NODES', 'RELATIONS']
    plan = calls[1][1]['plan']
    assert [[[root['field'] for root in unit['evidence']] for unit in node['units']] for node in plan['nodes']] == [
        [[binding['thought_field']], [binding['answer_field']]], [[fields[-1]['field']]], [[binding['action_field']]]]
    assert current['meta']['edges'] == []
    assert current['meta']['overview']['title'] == '2件の記録を振り返って'
    assert [node['title'] for node in current['meta']['nodes']] == [thought, ANSWER, action]
    assert '発表後' not in current['content_text']
    reread = run(cumulative.ensure_map(user, ensure=False, model_source=provider))
    detail, = run(cumulative.read_maps(user, report_id=report, limit=1))['items']
    assert reread['report_id'] == detail['id'] == report
    assert current['meta'] == reread['meta'] == detail['content_json']['watashiMap']
    assert current['content_text'] == reread['content_text'] == detail['content_text']
    for text in (thought, action, supplement, ANSWER):
        assert text in detail['content_text']
    evidence_by_node = {node['node_ref']: run(cumulative.map_evidence(user, report, node['node_ref']))['items']
                        for node in current['meta']['nodes']}
    assert {ref: [item['id'] for item in evidence] for ref, evidence in evidence_by_node.items()} == {
        'n1': [parent], 'n2': [QUESTION_ID], 'n3': [parent]}
    assert all(item['version_state'] == 'CURRENT' for evidence in evidence_by_node.values() for item in evidence)
    thought_evidence, = evidence_by_node['n1']
    assert (thought_evidence['memo'], thought_evidence['memo_action'], thought_evidence['answers']) == (
        thought, action, [supplement])
    insight_evidence, = evidence_by_node['n2']
    assert insight_evidence['deep_insight'] == dict(question_text=QUESTION, answer_text=ANSWER)
    assert len(calls) == 3


@pytest.mark.parametrize('correction_count', [0, 1, 2])
def test_v24_whole_plan_keeps_two_answered_thoughts_and_actions_separate(natural_case, received_map_db, correction_count):
    qdb = received_map_db
    user, original, emlis, _ = natural_case
    thought, action = '褒められたのに、嬉しくなかった。', '会議で発表した。'
    short_text, replacement = 'つらかったんです', '私は不安だった'
    assert 'code' not in qdb.query('update public.emotions set memo=$2,memo_action=$3 where id=$1',
        [original, thought, action])
    second = str(uuid4())
    corrected_records = [str(uuid4()) for _ in range(correction_count)]
    short_records = [(short, short_text + '。', '') for short in corrected_records] or [(str(uuid4()), short_text + '。', '')]
    for identifier, memo, memo_action in [(second, thought, action), *short_records]:
        assert 'code' not in qdb.query('''insert into public.emotions
            values ($1,$2,(now()-interval '5 seconds') at time zone 'UTC',$3,$4,
                array['仕事'],array['不安'],$5)''',
            [identifier, user, memo, memo_action, json.dumps([dict(type='不安', strength='medium')])])
    for identifier, supplement in ((original, 'その時は重かった。'), (second, 'その時は怖かった。')):
        initial = run(emlis.start(user, identifier))
        refined = run(answer(emlis, user, initial, supplement))
        assert refined['body_state'] == 'REFINED'

    if correction_count:
        from cocolon_meaning_experience_engine.natural_reply import NaturalReply
        from test_emlis_interpretation_correction import correct

        async def reply(material):
            corrections = json.loads(material.material_json).get('interpretation_corrections')
            body = (replacement if corrections else short_text) + '、と書いてくださったんですね。'
            return NaturalReply(body, 'isolated-direct-feeling', material.source_prefix_ref)

        # Exercise the historical direct-correction flow on a saved reply.
        # Theme-answer handoff uses the separate paid path above.
        emlis.natural_questions_enabled = False
        emlis.natural_context_update_enabled = False
        emlis.natural_reply_source = reply
        for short in corrected_records:
            original_short = run(emlis.start(user, short))
            assert (original_short['body_state'], original_short['issued_count']) == ('FINAL', 0)
            correction = run(correct(emlis, user, original_short, text=short_text,
                explanation=f'「{short_text}」ではなく「{replacement}」です。'))
            assert correction['body_state'] == 'FINAL'

    result = qdb.query('select public.analysis_cumulative_source_snapshot($1) as value', [user], 'service_role')
    assert 'code' not in result
    snapshot = result['rows'][0]['value']
    prepared = semantic.prepare_semantic_map(user, snapshot, prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    material = json.loads(prepared.material_json)
    received_scopes = sorted(material['received_answer_thoughts'], key=lambda scope: scope['record'])
    assert len(received_scopes) == 2
    messages = admission.semantic_node_local_v4_wire_messages(prepared, 'PLAN')
    prompt, inputs = messages
    shown = json.loads(inputs['content'])
    packet = dict(schema_version=admission._semantic_v4_schema('PLAN'),
                  source_choices_sha256=shown['source_choices_sha256'],
                  nodes=shown['received_answer_plan'])
    plan = admission.admit_semantic_node_local_v4_plan_response(prepared, packet)
    nodes = [[[part['field'] for part in unit['evidence']] for unit in node['units']] for node in plan['nodes']]
    for scope in received_scopes:
        assert [[scope['thought_field']], [scope['answer_field']]] in nodes
        assert [[scope['action_field']]] in nodes[len(material['records']):]
    if correction_count:
        fields = [field for field in material['fields'] if field['source_role'] == 'USER_INTERPRETATION_CORRECTION']
        assert len(fields) == correction_count
        assert all(field['text'] == replacement and [[field['field']]] in nodes for field in fields)
        assert short_text not in prompt['content']
        assert not admission._semantic_received_answer_plan(material, allow_multiple=True)
    crossed = deepcopy(packet)
    answers = [node['units'][1]['evidence'][0] for node in crossed['nodes'] if len(node['units']) == 2]
    answers[0]['field'], answers[1]['field'] = answers[1]['field'], answers[0]['field']
    with pytest.raises(admission.AnalysisSemanticMapError):
        admission.admit_semantic_node_local_v4_plan_response(prepared, crossed)

    node_prompt, _ = admission.semantic_node_local_v4_wire_messages(prepared, 'NODES', plan=plan)
    protected_titles = {scope[field]: text for scope in received_scopes
                        for field, text in (('thought_field', thought), ('action_field', action))}
    titles = {}
    for node in plan['nodes']:
        field = node['units'][0]['evidence'][0]['field']
        if field in protected_titles:
            titles[node['node_id']] = [protected_titles[field]]
    assert 'meaningは必ず空文字 ""' in node_prompt['content']
    assert json.dumps(titles, ensure_ascii=False, separators=(',', ':')) in node_prompt['content']

    pytest.importorskip('lmformatenforcer')
    assert accepts(packet, messages)
    coalesced = deepcopy(packet)
    answering_node = next(node for node in coalesced['nodes'] if len(node['units']) == 2)
    answering_node['units'][0]['evidence'].extend(answering_node['units'].pop()['evidence'])
    assert not accepts(coalesced, messages) and not accepts(crossed, messages)
    ordinary = deepcopy(messages)
    ordinary[1]['content'] = json.dumps({key: value for key, value in shown.items()
                                        if key != 'received_answer_plan'}, ensure_ascii=False)
    assert accepts(coalesced, ordinary)
    with pytest.raises(admission.AnalysisSemanticMapError, match='analysis_semantic_plan_received_answer_scope_invalid'):
        admission.admit_semantic_node_local_v4_plan_response(prepared, coalesced)

    calls = []
    # Standalone v24 can receive a bare unit reference in prose even when its
    # facts and correction range are already bound to the exact source.
    meaning_by_source = {replacement: 'n7.u1'} if correction_count == 1 else None
    response = run(v24_provider(calls, plan_packet=packet, scoped_node_guide=(prepared, titles),
                               meaning_by_source=meaning_by_source)(prepared))
    artifact, coverage = semantic.build_semantic_map(prepared, response)
    assert [phase for phase, _ in calls] == ['PLAN', 'NODES', 'RELATIONS']
    assert coverage['mapped_count'] == 2 + len(short_records)
    projection = artifact.safe_projection(authenticated_owner_scope=user)
    assert not projection['edges']
    actions = [node for node in projection['nodes'] if node['title'] == action]
    assert len(actions) == 2
    assert len({node['summary'] for node in actions}) == 2
    assert all(node['summary'].endswith(f'の記録：\n{action}') or
               node['summary'].endswith(f'）：\n{action}') for node in actions)
    private_nodes = {node['node_ref']: node for node in artifact.private_evidence()['graph']['nodes']}
    assert {tuple(private_nodes[node['node_ref']]['record_refs']) for node in actions} == {(original,), (second,)}
    for short in corrected_records:
        corrected, = (node for node in private_nodes.values() if node['record_refs'] == [short])
        assert replacement in corrected['explanation'] and short_text not in corrected['explanation']
    if correction_count == 1:
        corrected, = (node for node in projection['nodes'] if node['title'] == replacement)
        assert corrected['summary'] == replacement
        assert 'n7.u1' in response.raw
        assert 'n7.u1' not in artifact.safe_text_projection(authenticated_owner_scope=user)['text'].splitlines()
    if correction_count == 2:
        owners = {(short,) for short in corrected_records}
        corrected = [node for node in projection['nodes']
                     if tuple(private_nodes[node['node_ref']]['record_refs']) in owners]
        assert len(corrected) == 2 and len({node['summary'] for node in corrected}) == 2
        assert all(node['summary'].endswith(f'への訂正：\n{replacement}') for node in corrected)
        text_lines = artifact.safe_text_projection(authenticated_owner_scope=user)['text'].splitlines()
        assert all(node['summary'].splitlines()[0] in text_lines for node in corrected)
        expected = {source.record_ref: source.envelope.envelope_id for source in prepared.frozen.sources
                    if source.direct_feeling_target is not None}
        assert set(expected) == set(corrected_records) and len(set(expected.values())) == 2
        for node in corrected:
            private = private_nodes[node['node_ref']]
            short, = private['record_refs']
            root, = private['evidence_refs']
            assert root['source_envelope_id'] == expected[short]


@pytest.mark.parametrize(('reply', 'reflects_choices'), [
    ('自分でできる範囲を決めてから返事ができると、手伝いたいと思うことがある。', True),
    ('次は自分で範囲を決めてから返事をしたいです。', False),
], ids=['stated-reflection', 'future-wish'])
@pytest.mark.usefixtures('consent_for_map_owner')
def test_plus_theme_answer_deepens_saved_assignment_comparison(choice_sql_source, monkeypatch, reply, reflects_choices):
    """A saved answer adds the missing first-person basis to the original choices."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import api_deep_insight
    import astor_job_queue as queue
    import astor_worker as worker
    from astor_self_structure_report import refresh_myprofile_latest_report
    from report_artifact_read_service import get_detail
    from test_analysis_v24_direct_capacity_recovery import bind_reply, stage_resume_storage

    db = choice_sql_source
    stage_resume_storage(db)
    for setup in (
        'alter table public.astor_jobs add priority integer',
        'grant all on public.astor_jobs to service_role',
        'alter table public.profiles add push_enabled boolean, add push_token text',
    ):
        assert 'code' not in db.query(setup)
    for migration in (
        '20261121185000_deep_insight_theme_cooldown.sql',
        '20261121185100_deep_insight_theme_ready_notifications.sql',
        '20261121190000_deep_insight_theme_candidate_context.sql',
        '20261121194000_deep_insight_question_by_id.sql',
        '20261128054929_deep_insight_answer_refresh.sql',
        '20261129123200_analysis_withhold_copied_self_report.sql',
        '20261130103000_deep_insight_paid_access.sql',
        '20261201050947_analysis_unlimited_map_history.sql',
        '20261201061302_analysis_capture_saved_map_month.sql',
        '20261201233408_analysis_disproven_retained_map.sql',
    ):
        sql_script(db, migration)

    question = '共同作業で役割を分けるとき、まず何から話し合いますか？'
    declined = '時間はあったけれど、展示係は引き受けていないと伝え、当番表の名前を外してもらいました。'
    accepted = '準備に使える時間は少なかったが、最初の二枚だけを確認すると伝えて引き受けました。'
    for user in (OWNER, OTHER):
        assert 'code' not in db.query('insert into auth.users values ($1)', [user])
        assert 'code' not in db.query("insert into public.profiles values ($1,'plus')", [user])
    for index, (thought, action) in enumerate((
        ('返事をする前に、展示係として私の名前が載っていた。', declined),
        ('写真の確認を頼まれました。自分で担当する範囲を決められるように先に聞かれた。', accepted),
    ), 1):
        result = db.query("insert into public.emotions values ($1,$2,(now()-$3::int*interval '1 day')"
            " at time zone 'UTC',$4,$5,array['生活'],array['平穏'],'[]')",
            [str(UUID(int=481 + index)), OWNER, 3 - index, thought, action])
        assert 'code' not in result, result
    assert 'code' not in db.query('''insert into public.deep_insight_questions
        (id,user_id,lane,theme,question_text,issued_on,question_key,text_key)
        values($1,$2,'theme','人間関係',$3,(now() at time zone 'Asia/Tokyo')::date,'queue-test','queue-test')''',
        [QUESTION_ID, OWNER, question])

    phases = []

    def author(request):
        body = json.loads(request.content)
        stage, phase, packet = bind_reply(body['messages'])
        assert stage == 'DIRECT'
        phases.append(phase)
        if phase == 'PLAN':
            fields = choices.restore_view(json.loads(body['messages'][1]['content']))[0]['fields']
            units = {}
            for field, node in zip(fields, packet['nodes'], strict=True):
                units.setdefault(field['record'], []).extend(node['units'])
            packet['nodes'] = [dict(node_id=f'n{i}', units=roots)
                               for i, roots in enumerate(units.values(), 1)]
        elif phase == 'RELATIONS':
            packet['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant',
                content=json.dumps(packet, ensure_ascii=False)))]))

    model = model_sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://isolated.invalid/chat/completions',
        model=model_sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        transport=httpx.MockTransport(author), semantic_prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    monkeypatch.setattr(model_sources, 'application_analysis_model_source', lambda: model)
    for key, value in (('COCOLON_ANALYSIS_OBSERVED_MODE', 'development'),
                        ('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1'),
                        ('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1'),
                        ('ASTOR_WORKER_QUEUE_ENABLED', 'true')):
        monkeypatch.setenv(key, value)
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())

    async def read_row(path, *, params, **_):
        assert params['user_id'] == 'eq.' + OWNER
        if path == '/rest/v1/astor_jobs':
            result = db.query('select status, job_type, last_error from public.astor_jobs where user_id=$1',
                              [OWNER], 'service_role')
        else:
            assert path == '/rest/v1/analysis_observed_artifacts'
            result = db.query("select private_evidence->'graph'->'meaning_review'->$1 as proof "
                              'from public.analysis_observed_artifacts where id=$2 and user_id=$3',
                              [REVIEW_KEY, params['id'].removeprefix('eq.'), OWNER], 'service_role')
        assert 'code' not in result, result
        return httpx.Response(200, json=result['rows'])

    monkeypatch.setattr('supabase_client.sb_get', read_row)

    def view(report):
        return cumulative.map_response_for_renderer(report, 'semantic.v3')

    old = view(run(cumulative.ensure_map(OWNER)))
    assert [axis['title'] for axis in old['meta']['overview']['primary_structures']] == ['時間の余裕と引き受けた範囲']

    async def post_rpc(name, payload, **_):
        assert name in {'deep_insight_answer_and_refresh', 'deep_insight_question_by_id'}
        bindings = ','.join(f'{key} => ${i}' for i, key in enumerate(payload, 1))
        result = db.query(f'select public.{name}({bindings}) as value', list(payload.values()), 'service_role')
        return httpx.Response(400 if 'code' in result else 200, json=result if 'code' in result else result['rows'][0]['value'])

    monkeypatch.setattr(api_deep_insight, 'sb_post_rpc', post_rpc)
    monkeypatch.setattr(api_deep_insight, '_resolve_user_id_from_token',
                        AsyncMock(side_effect=lambda token: OWNER if token == 'owner' else OTHER))
    app = FastAPI()
    api_deep_insight.register_deep_insight_routes(app)
    command = dict(question_id=QUESTION_ID, answer_text=reply)
    with TestClient(app) as client:
        assert client.post('/deep-insight/answers', json=command, headers={'Authorization': 'Bearer other'}).status_code == 404
        for _ in range(2):
            answer_result = client.post('/deep-insight/answers', json=command, headers={'Authorization': 'Bearer owner'})
            assert answer_result.status_code == 200, answer_result.text
            assert answer_result.json()['question']['answer_text'] == reply

    pending, = db.query('select * from public.astor_jobs')['rows']
    assert pending['status'] == 'queued' and pending['user_id'] == OWNER
    assert pending['payload']['trigger'] == 'deep_insight_answer'
    assert reply not in json.dumps(pending['payload'])
    claimed, = db.query("update public.astor_jobs set status='running', attempts=1, worker_id='isolated-worker',"
                         " started_at=now() where job_key=$1 returning *", [pending['job_key']])['rows']
    claim = queue._row_to_job(claimed)
    monkeypatch.setattr(worker, 'renew_map_job_progress', AsyncMock())
    monkeypatch.setattr(worker, 'check_map_job_owner', AsyncMock())
    assert run(worker._run_map_job(claim, refresh_myprofile_latest_report, trigger=claim.payload['trigger']))['status'] == 'ok'
    assert phases == ['PLAN', 'NODES', 'RELATIONS'] * 2

    current = view(run(cumulative.ensure_map(OWNER, ensure=False, paid_only=True)))
    assert current['report_id'] != old['report_id']
    axis, = current['meta']['overview']['primary_structures']
    assert all(text in axis['description'] for text in (declined, accepted))
    assert question not in current['content_text']
    artifact = view(run(get_detail(user_id=OWNER, family='self_structure', report_id=current['report_id'])))['item']
    assert artifact['content_text'] == current['content_text']
    assert artifact['content_json']['watashiMap'] == current['meta']
    assert len(phases) == 6
    if not reflects_choices:
        assert axis['title'] == '時間の余裕と引き受けた範囲'
        assert reply[:-1] not in axis['description']
        assert [edge['relation_kind'] for edge in current['meta']['edges']] == ['CONTEXT_CONTRAST']
        return

    assert axis['title'] == '引き受ける範囲と返事の余地'
    assert reply[:-1] in axis['description'] and '「わたしを知る問い」への回答' in axis['description']
    assert [(edge['from_ref'], edge['to_ref'], edge['relation_kind'])
            for edge in current['meta']['edges']] == [
                ('n1', 'n2', 'CONTEXT_CONTRAST'), ('n2', 'n3', 'SHARED_MEANING')]
    saved = db.query('select private_evidence from public.analysis_observed_artifacts where id=$1',
                     [current['report_id']], 'service_role')['rows'][0]['private_evidence']['graph']
    insight = saved['nodes'][2]
    assert insight['node_kind'] == 'SELF_POSITION' and insight['record_refs'] == [QUESTION_ID]
    assert insight['explanation'] == reply
    evidence, = insight['evidence_refs']
    assert evidence['literal_sha256'] == sha256(reply.encode()).hexdigest()
    assert evidence['evidence_id'] == saved['meaning_review']['original_assignment_self_report_root']


@pytest.mark.parametrize('split', [False, True], ids=['direct', 'split'])
@pytest.mark.parametrize(('reply', 'has_comparison'), [
    ('作業を分担できなかったので、私は受付を引き受けませんでした。', True),
    ('私は受付を引き受けませんでした。作業を分担できなかったからです。', True),
    ('姉は受付を引き受けませんでした。作業を分担できなかったからです。', False),
    ('私は受付を引き受けませんでした。仮に作業を分担できなかったからです。', False),
    ('作業を分担できなかったので、次は受付を引き受けたくないです。', False),
    ('作業を分担できなかったので、受付を引き受けるかはまだ決めていません。', False),
    ('仮に作業を分担できなかったので、私は受付を引き受けませんでした。', False),
    ('「作業を分担できなかったので、私は受付を引き受けませんでした。」', False),
], ids=['completed', 'reason-after-choice', 'later-reason-other-actor', 'later-reason-hypothetical',
        'wish', 'undecided', 'hypothetical', 'quotation'])
@pytest.mark.usefixtures('consent_for_map_owner')
def test_plus_theme_answer_gives_a_second_completed_choice(choice_sql_source, monkeypatch, reply, has_comparison, split):
    from test_analysis_v24_direct_capacity_recovery import bind_reply
    from report_artifact_read_service import get_detail

    db = choice_sql_source
    accepted = '作業を分担できたので、私は受付を引き受けました。'
    question = '受付を引き受けるか判断したとき、何を確かめましたか？'
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1,'plus')", [OWNER])
    original = source_snapshot(1)['members'][0]['original']
    assert 'code' not in db.query('''insert into public.emotions values
        ($1,$2,(now()-interval '1 day') at time zone 'UTC',$3,'',array['生活'],array['平穏'],'[]')''',
        [original['id'], OWNER, accepted])
    assert 'code' not in db.query('''insert into public.deep_insight_questions
        (id,user_id,lane,theme,question_text,issued_on,question_key,text_key)
        values($1,$2,'theme','仕事・学び',$3,(now() at time zone 'Asia/Tokyo')::date,'direct-key','direct-text')''',
        [QUESTION_ID, OWNER, question])
    saved_answer = run(cumulative._rpc('deep_insight_answer',
        dict(p_user_id=OWNER,p_question_id=QUESTION_ID,p_answer_text=reply)))
    assert saved_answer['question']['answer_text'] == reply

    if split:
        prepare_history = cumulative.prepare_semantic_history_batches

        def split_history(parent, **kwargs):
            return prepare_history(parent, split_fitting_parent=True)

        monkeypatch.setattr(cumulative, 'prepare_semantic_history_batches', split_history)

    phases = []
    expected = [(stage, phase) for stage in (('LEAF', 'LEAF', 'MERGE') if split else ('DIRECT',))
                for phase in ('PLAN', 'NODES', 'RELATIONS')]

    def author(request):
        body = json.loads(request.content)
        stage, phase, packet = bind_reply(body['messages'])
        phases.append((stage, phase))
        if stage != 'LEAF' and phase == 'RELATIONS':
            packet['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant',
                content=json.dumps(packet, ensure_ascii=False)))]))

    model = model_sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://isolated.invalid/chat/completions',
        model=model_sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        transport=httpx.MockTransport(author), semantic_prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    for key, value in (('COCOLON_ANALYSIS_OBSERVED_MODE', 'development'),
                        ('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1'),
                        ('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')):
        monkeypatch.setenv(key, value)
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())

    generated = cumulative.map_response_for_renderer(run(cumulative.ensure_map(OWNER, model_source=model)), 'semantic.v3')
    assert phases == expected
    if not has_comparison:
        assert not generated['report_id'] and not generated['has_visible_content']
        assert not run(cumulative.read_maps(OWNER, limit=1))['items']
        return

    report = generated['report_id']
    axis, = generated['meta']['overview']['primary_structures']
    edge, = generated['meta']['edges']
    assert axis['scope'] == 'across_records'
    assert '作業を分担できなかったので、受付を引き受けませんでした。' in axis['description']
    assert edge['relation_kind'] == 'CONTEXT_CONTRAST'
    assert {edge['from_ref'], edge['to_ref']} == set(axis['node_refs'])
    assert '引き受けませんでした' in edge['label']
    assert question not in generated['content_text']
    current = cumulative.map_response_for_renderer(run(cumulative.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    detail = cumulative.map_response_for_renderer(run(get_detail(user_id=OWNER,
        family='self_structure', report_id=report)), 'semantic.v3')['item']
    assert current['report_id'] == detail['id'] == report
    assert current['content_text'] == detail['content_text'] == generated['content_text']
    assert current['meta'] == detail['content_json']['watashiMap'] == generated['meta']
    saved, = db.query("select private_evidence->'graph' as graph from public.analysis_observed_artifacts "
                      'where id=$1 and user_id=$2', [report, OWNER])['rows']
    recorded, = [node for node in saved['graph']['nodes'] if node['node_ref'] == edge['to_ref']]
    assert recorded['record_refs'] == [QUESTION_ID]
    evidence, = recorded['evidence_refs']
    assert evidence['field_path'] == 'memo'
    assert evidence['literal_sha256'] == sha256(reply.encode()).hexdigest()
    proof, = saved['graph']['meaning_review'][REVIEW_KEY]
    comparison, = proof['contrasts']
    assert comparison['different_choices'] is True
    assert set(comparison['records']) == {original['id'], QUESTION_ID}
    assert comparison['roots'] == proof['roots'] and evidence['evidence_id'] in comparison['roots']
    assert phases == expected


@pytest.mark.parametrize("lane", ["theme", "records"])
@pytest.mark.parametrize('case', ['forecast', 'same-action', 'implicit-actor', 'shared-action'])
@pytest.mark.usefixtures('consent_for_map_owner')
def test_written_decision_in_an_answer_uses_its_own_id_and_full_words(
        choice_sql_source, monkeypatch, lane, case):
    from test_analysis_v24_direct_capacity_recovery import bind_reply
    from report_artifact_read_service import get_detail

    db = choice_sql_source
    theme = '仕事・学び' if lane == 'theme' else None
    question = ('出勤を頼まれたとき、何を基準に決めますか？' if theme
                else '「休日出勤を引き受けた」と書いていましたが、そのとき、何が決め手になりましたか？')
    if case == 'shared-action':
        theme = '日々の過ごし方' if lane == 'theme' else None
        question = ('最近、勉強する場所をどう選びましたか？' if theme
                    else '「図書館に行った」と書いていましたが、そのとき、何が決め手になりましたか？')
        accepted = '本を借りたかったから、図書館に行った。'
        reply = '静かな場所で勉強したかったから、図書館に行った。'
        parts = ('本を借りたかった', '静かな場所で勉強したかった')
        reasons = ['本を借りたかったから', '静かな場所で勉強したかったから']
    elif case == 'forecast':
        accepted = '後輩が断りづらくなるかもしれないと思ったので、返事を保留した。'
        reply = '後輩が休みやすくなると思ったので、休日出勤を引き受けた。'
        parts = ('休みやすくなると思った', '返事を保留しました')
        reasons = ['後輩が断りづらくなるかもしれないと思った', '後輩が休みやすくなると思った']
    else:
        accepted = '部下として上司の力になりたくて、私は休日出勤を引き受けました。'
        reply = '仕事そのものに興味があったので、私は休日出勤を引き受けました。'
        if case == 'implicit-actor':
            reply = reply.replace('私は', '')
        parts = ('仕事そのものに興味があった', '部下として上司の力になりたかった')
        reasons = ['部下として上司の力になりたくて', '仕事そのものに興味があったため']
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1,'plus')", [OWNER])
    original = source_snapshot(1)['members'][0]['original']
    assert 'code' not in db.query('''insert into public.emotions values
        ($1,$2,(now()-interval '1 day') at time zone 'UTC',$3,'',array['生活'],array['平穏'],'[]')''',
        [original['id'], OWNER, accepted])
    assert 'code' not in db.query('''insert into public.deep_insight_questions
        (id,user_id,lane,theme,question_text,issued_on,question_key,text_key)
        values($1,$2,$4,$5,$3,(now() at time zone 'Asia/Tokyo')::date,'direct-key','direct-text')''',
        [QUESTION_ID, OWNER, question, lane, theme])
    saved_answer = run(cumulative._rpc('deep_insight_answer',
        dict(p_user_id=OWNER,p_question_id=QUESTION_ID,p_answer_text=reply)))
    assert saved_answer['question']['answer_text'] == reply

    phases = []
    expected = [('DIRECT', phase) for phase in ('PLAN', 'NODES', 'RELATIONS')]
    def author(request):
        body = json.loads(request.content)
        stage, phase, packet = bind_reply(body['messages'])
        phases.append((stage, phase))
        if phase == 'NODES' and case in ('forecast', 'implicit-actor', 'shared-action'):
            packet['nodes']['n2']['units']['u1']['source_mode'] = 'PERSON_WISH'
            if case == 'shared-action':
                packet['nodes']['n2']['node_kind'] = 'SELF_POSITION'
        if stage != 'LEAF' and phase == 'RELATIONS':
            packet['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant',
                content=json.dumps(packet, ensure_ascii=False)))]))

    model = model_sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://isolated.invalid/chat/completions',
        model=model_sources.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        transport=httpx.MockTransport(author), semantic_prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    for key, value in (('COCOLON_ANALYSIS_OBSERVED_MODE', 'development'),
                        ('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1'),
                        ('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')):
        monkeypatch.setenv(key, value)
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())

    generated = cumulative.map_response_for_renderer(run(cumulative.ensure_map(OWNER, model_source=model)), 'semantic.v3')
    assert phases == expected
    report = generated['report_id']
    axis, = generated['meta']['overview']['primary_structures']
    edge, = generated['meta']['edges']
    assert axis['scope'] == 'across_records'
    assert all(part in axis['description'] for part in parts)
    stored, _, _ = run(cumulative.read_watashi_map_report(OWNER, report))
    premium, _ = cumulative.map_report_for_plan(stored, 'premium')
    assert question not in premium['content_text']
    contexts = [n['context'] for n in premium['content_json']['watashiMap']['nodes']]
    assert contexts == [['選んだ理由', reason] for reason in reasons]
    if case == 'shared-action':
        assert all(part in premium['content_text'] for part in parts)
        assert all(n['title'] == '図書館に行った' for n in premium['content_json']['watashiMap']['nodes'])
    assert question not in generated['content_text']
    current = cumulative.map_response_for_renderer(run(cumulative.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    detail = cumulative.map_response_for_renderer(run(get_detail(user_id=OWNER,
        family='self_structure', report_id=report)), 'semantic.v3')['item']
    assert current['report_id'] == detail['id'] == report
    assert current['content_text'] == detail['content_text'] == generated['content_text']
    assert current['meta'] == detail['content_json']['watashiMap'] == generated['meta']
    saved, = db.query("select private_evidence->'graph' as graph from public.analysis_observed_artifacts "
                      'where id=$1 and user_id=$2', [report, OWNER])['rows']
    recorded, = [node for node in saved['graph']['nodes'] if node['record_refs'] == [QUESTION_ID]]
    assert recorded['record_refs'] == [QUESTION_ID]
    evidence, = recorded['evidence_refs']
    assert evidence['field_path'] == 'memo'
    assert evidence['literal_sha256'] == sha256(reply.encode()).hexdigest()


@pytest.mark.parametrize('question', [
    'もし休日出勤を頼まれたら、どんなときに引き受けますか？',
    '仮に明日頼まれたら、どうしますか？',
    '架空の場面で何を選びましたか？',
])
def test_an_imagined_choice_does_not_relabel_a_wish_as_recorded(question):
    reply = '後輩が休みやすくなると思ったので、休日出勤を引き受けた。'
    material = dict(records=[dict(record=1, deep_insight_question=question)],
                    fields=[dict(field=1, record=1, field_path='memo', text=reply,
                                 source_role=DEEP_INSIGHT_ANSWER_ROLE)])
    node = dict(perspective='SELF', title='予想', meaning='',
                units=[dict(source_mode='PERSON_WISH', unknowns=[], evidence=[dict(field=1, quote=reply)])])
    original = deepcopy(node)
    admission._ground_written_answer_choices(material, [node])
    assert node == original


@pytest.mark.parametrize('variant', ['whole', 'expanded', 'split', 'quoted', 'unknown', 'missing',
                                     'other', 'wish', 'unbound', 'proposed', 'tentative'])
def test_reason_in_full_answer_cannot_turn_plans_or_incomplete_spans_into_acts(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import _answered_reason_passages

    reason = '仕事そのものに興味があったので'
    decision = {'other': '上司が休日出勤を引き受けました', 'wish': '私は休日出勤を引き受けたかった',
                'proposed': '私は休日出勤を引き受ける予定でした'}.get(variant, '私は休日出勤を引き受けました')
    text = reason + '、' + decision + '。'
    if variant == 'quoted':
        text = '「' + text + '」'
    if variant == 'tentative':
        text = 'おそらく' + text
    question = None if variant == 'unbound' else '何が決め手でしたか？'
    material = dict(records=[dict(record=1, deep_insight_question=question)], fields=[dict(
        field=1, record=1, field_path='memo', source_role=DEEP_INSIGHT_ANSWER_ROLE, text=text)])
    pieces = {'expanded': [text, text], 'split': [reason, decision], 'missing': [decision]}.get(variant, [text])
    units = [dict(evidence=[dict(field=1, quote=part)], unknowns=['確認中'] if variant == 'unknown' else [],
                  source_mode='PERSON_WISH') for part in pieces]
    result = _answered_reason_passages(material, [dict(perspective='SELF', units=units)])
    assert bool(result) == (variant in ('whole', 'expanded', 'split'))


@pytest.mark.parametrize('reason,act,eligible', [
    ('今回の企画に興味があったので', '受付を引き受けました', True),
    ('時間に余裕がなかったので', '資料の確認を断った', True),
    ('友達の力になりたくて', '受付を引き受けた', True),
    ('妹が今回の企画に興味があったので', '受付を引き受けました', False),
    ('今回の企画に興味があったので', '妹が受付を引き受けました', False),
    ('今回の企画に興味があったので', '受付を引き受けるつもりでした', False),
    ('今回の企画に興味があったので', '受付を引き受けたと聞きました', False),
    ('今回の企画に興味があったので', '受付を引き受けたかった', False),
    ('今回の企画に興味があったので', '受付を引き受けたかもしれません', False),
    ('今回の企画に興味があったので', '引き受けました', False),
])
def test_answer_with_omitted_subject_still_requires_the_writers_completed_reply(reason, act, eligible):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import _answered_reason_passages

    question = '何が決め手になりましたか？'
    text = f'{reason}、{act}。'
    record = dict(record=1, deep_insight_question=question)
    field = dict(field=1, record=1, field_path='memo', source_role=DEEP_INSIGHT_ANSWER_ROLE, text=text)
    material = dict(records=[record], fields=[field])
    for parts in ([text], [reason, act], [reason], [act]):
        units = [dict(evidence=[dict(field=1, quote=part)], unknowns=[], source_mode='PERSON_WISH') for part in parts]
        node = dict(perspective='SELF', units=units)
        result = _answered_reason_passages(material, [node])
        assert bool(result) == (eligible and parts not in ([reason], [act]))
        assert not _answered_reason_passages(material, [dict(node, perspective='OBSERVED_INTERACTION')])
    record['deep_insight_question'] = 'もし受付を頼まれたら、どうしますか？'
    whole = dict(evidence=[dict(field=1, quote=text)], unknowns=[], source_mode='RECORDED')
    assert not _answered_reason_passages(material, [dict(node, units=[whole])])


@pytest.mark.parametrize('variant', ['recorded', 'whole', 'unresolved', 'observed', 'mixed', 'judgment', 'plan',
                                     'future', 'other', 'wish', 'hypothetical', 'part', 'fragment'])
def test_shared_action_resolves_only_a_whole_answer_with_an_explicit_past_act(variant):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_structure_evidence import ordinary_structure_candidates

    snapshot = source_snapshot(2, tier='plus')
    first, second = snapshot['members']
    first['original'].update(memo='本を借りたかったから、図書館に行った。', memo_action='', category=['生活'])
    answer = snapshot['members'][1] = answer_row()
    date = second['original']['created_at']
    act = {'future': '図書館に行くつもりだ。', 'wish': '図書館に行きたかった。',
           'other': '妹が図書館に行った。'}.get(variant, '図書館に行った。')
    reply = '静かな場所で勉強したかったから、' + act
    question = '架空の場面で何を選びましたか？' if variant == 'hypothetical' else '何が決め手になりましたか？'
    answer['original'].update(created_at=date, memo=reply)
    answer['deep_insight'].update(question_text=question, issued_on=date[:10])
    prepared = semantic.prepare_semantic_map(OWNER, snapshot,
        prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    material = json.loads(prepared.material_json)
    nodes = [dict(node_id=f"n{f['field']}", perspective='SELF', units=[dict(source_mode='RECORDED', unknowns=[],
                 evidence=[dict(field=f['field'], quote=f['text'])])]) for f in material['fields']]
    unit, = nodes[-1]['units']
    unit['source_mode'] = {'recorded': 'RECORDED', 'judgment': 'PERSON_JUDGMENT',
                           'plan': 'DECIDED_PLAN'}.get(variant, 'PERSON_WISH')
    if variant == 'unresolved':
        unit['unknowns'] = ['未確認']
    if variant == 'observed':
        nodes[-1]['perspective'] = 'OBSERVED_INTERACTION'
    if variant == 'mixed':
        nodes[-1]['units'].append(dict(unit, source_mode='DECIDED_PLAN'))
    if variant == 'part':
        unit['evidence'][0]['quote'] = act
    if variant == 'fragment':
        material['fields'][-1]['fragment_is_complete_field'] = False
    original = deepcopy(nodes)
    entries = ordinary_structure_candidates(prepared, material, nodes, **admission._ordinary_reading_options('shared_action'))
    assert any(e.get('shared_action') for e in entries) == (variant in ('recorded', 'whole'))
    assert nodes == original
