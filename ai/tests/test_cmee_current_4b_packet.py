"""Fictional CPU packet and fake HTTP only; no live endpoint or model call."""
import copy
import json
from pathlib import Path

import httpx
import pytest

from ai.tools import cmee_current_4b_packet as tool


@pytest.fixture
def packet():
    return tool.build_packet(natural_model='FICTIONAL_EXISTING_NATURAL',
        analysis_model='FICTIONAL_EXISTING_ANALYSIS', include_map=True)


@pytest.fixture
def frozen_packet():
    path = Path(__file__).parent / 'fixtures/cmee_current_4b_packet_20261114.json'
    text = path.read_text()
    assert 'Bearer ' not in text and 'API_KEY' not in text
    return tool.validate_packet(json.loads(text))


def test_frozen_fictional_packet_is_bound_to_current_builders(frozen_packet):
    frozen = frozen_packet
    rebuilt = tool.build_packet(natural_model=frozen['natural_model'],
        analysis_model=frozen['analysis_model'], include_map=True)
    assert len(frozen['cases']) == len(rebuilt['cases']) == 6
    for saved, fresh in zip(frozen['cases'], rebuilt['cases'], strict=True):
        assert saved['case_id'] == fresh['case_id']
        assert saved['originals'] == fresh['originals']
        if saved['case_id'] != 'ANALYSIS-IF-TWO-CANDIDATES':
            assert saved['wire_json'] == fresh['wire_json']
            continue
        # The only change since Nov 14 is the concrete-action instruction.
        # Compare the entire request, including the person's words and constraints.
        expected = json.loads(saved['wire_json'])
        prefix = (
            'AIが考える案では、本人が取れる具体的な最初の行動とその手段をSIMULATED_EXTENSIONに書きます。'
            '「届けたい」を「届ける」のように言い直すだけでは、手段になりません。'
            '期限が書かれていれば、中心の行動をその期限の前に実行する手順にします。'
            '相手の都合や、間に合うかどうかはUNKNOWNに残します。\n'
            '見出しは提案した手順に沿って付けます。元のマップで実行済みの行動を、今回の手順や見出しに付け足しません。'
            '本人が書いた案の全文と、本人が示した条件は保ちます。\n\n')
        expected['messages'][0]['content'] = prefix + expected['messages'][0]['content']
        assert fresh['wire_json'] == tool.canonical(expected)


def test_frozen_if_receipt_reopens_only_with_its_original_instructions(frozen_packet):
    from analysis_if_route_service import _restore_prepared
    from cocolon_meaning_experience_engine.contracts import EngineStatus
    from cocolon_meaning_experience_engine.cores.analysis import if_route_realizer as route
    from test_analysis_if_routes import response

    saved, = [c for c in frozen_packet['cases'] if c['case_id'] == 'ANALYSIS-IF-TWO-CANDIDATES']
    old = _restore_prepared(saved['prepared'])
    assert old.request_ref == saved['request_ref']
    assert old.messages() == json.loads(saved['wire_json'])['messages']
    receipt = response(old, _if_slot_packet(old))
    current = route.prepare_if_model_request(old.request)
    assert current.request_ref != old.request_ref
    assert route.prepare_if_model_request(old.request, response=receipt) == old
    assert route.admit_if_model_response(current, receipt).status is EngineStatus.REJECTED
    restored = route.admit_if_model_response(old, receipt)
    assert restored.status is EngineStatus.GENERATED
    stored = restored.artifact.to_storage()
    assert stored['model_receipt']['raw'] == receipt.raw
    assert route.from_storage(stored, authenticated_owner_scope=tool.OWNER).to_storage() == stored


def test_current_builders_preserve_source_roles_updates_and_exact_wire(packet):
    assert len(packet['cases']) == 6
    for case in packet['cases']:
        assert case['request_ref']
        for original in case['originals']:
            assert set(original) == {'id', 'created_at', 'category', 'emotions',
                'emotion_details', 'memo', 'memo_action'}
        assert tool.sha(case['wire_json']) == case['wire_sha256']
        assert len(case['wire_json'].encode()) == case['wire_bytes']
        wire = json.loads(case['wire_json'])
        assert wire['stream'] is False and wire['temperature'] == 0
        assert wire['chat_template_kwargs'] == {'enable_thinking': False}
        assert wire['max_tokens'] == (2048 if case['auth_scope'] == 'natural' else 4096)
    correction, rejected = packet['cases'][:2]
    writer = json.loads(json.loads(correction['wire_json'])['messages'][1]['content'])
    record, = writer['records']
    active = '\n'.join(field['text'] for field in record['active_fields'])
    assert '私は仕事を続けたい' not in active
    assert all(text in active for text in ('私は家族を守りたい', '私は費用を記録した', '私は資料を調べた'))
    writer = json.loads(json.loads(rejected['wire_json'])['messages'][1]['content'])
    feedback, = writer['user_frame_feedback']
    assert feedback['status'] == 'REJECTED' and feedback['target_binding'] == 'BOUND'
    assert feedback['target_ai_interpretation']['received_meaning'] == '重かった'
    if_case = packet['cases'][-1]
    assert if_case['prepared']['request']['requested_candidate_count'] == 2
    assert json.loads(if_case['wire_json'])['messages'] == json.loads(if_case['prepared']['messages_json'])


@pytest.mark.asyncio
async def test_packet_serialized_payload_matches_all_current_production_transports(packet):
    from analysis_if_model_source import SelfHostedAnalysisIfModelSource
    from analysis_if_route_service import _restore_prepared
    from analysis_model_source import SelfHostedSemanticAnalysisModelSource
    from analysis_semantic_map import prepare_semantic_map
    from piece_model_source import Shared4BPieceModelSource
    from piece_v2_contract import canonical_json_bytes
    from piece_v2_generation import PieceSourceSnapshot
    from cocolon_meaning_experience_engine.natural_reply import NaturalReplyInput, SelfHostedNaturalReplySource
    from cocolon_meaning_experience_engine.preparation import PreparedRequest
    from cocolon_meaning_experience_engine.piece_v1c import MODEL_REALIZATION_PROFILE, PieceGenerationRequest

    calls = []
    for case in packet['cases']:
        expected = json.loads(case['wire_json'])

        def handler(request):
            calls.append(request)
            assert json.loads(request.content) == expected
            return httpx.Response(503, json={'synthetic': 'capture only, no model'})

        kwargs = dict(endpoint='https://fictional.invalid/v1/chat/completions',
            model=expected['model'], api_key='fictional-private-key-only-0001',
            transport=httpx.MockTransport(handler))
        if case['owner'] == 'emlis':
            source = SelfHostedNaturalReplySource(**kwargs)
            prepared = NaturalReplyInput(**case['prepared'])
        elif case['owner'] == 'piece':
            source = Shared4BPieceModelSource(**kwargs, use_editorial_choices=True,
                realization_profile=MODEL_REALIZATION_PROFILE)
            prepared = PreparedRequest(**case['prepared'])
        elif case['owner'] == 'map':
            source = SelfHostedSemanticAnalysisModelSource(**kwargs,
                semantic_prompt_version=case['prepared']['prompt_version'])
            prepared = prepare_semantic_map(tool.OWNER, case['source_snapshot'],
                prompt_version=case['prepared']['prompt_version'])
        else:
            source = SelfHostedAnalysisIfModelSource(**kwargs, max_tokens=4096)
            prepared = _restore_prepared(case['prepared'])
        try:
            if case['owner'] == 'piece':
                record, = case['originals']
                saved = PieceSourceSnapshot(tool.OWNER, record['id'], 'emlis.current_input_bundle.v1',
                    '\n\n'.join(record[k] for k in ('memo', 'memo_action') if record[k]),
                    saved_original_json=canonical_json_bytes(record))
                request = PieceGenerationRequest('fictional-current-4b-' +
                    case['case_id'].removeprefix('PIECE-'), saved, tool.OWNER,
                    saved.saved_input_id, saved.source_version)
                await source(prepared, source_request=request)
            else:
                await source(prepared)
        except (ValueError, RuntimeError):
            pass  # The 503 is deliberate. The assertion inside capture is not.
    assert len(calls) == 6


@pytest.mark.asyncio
async def test_one_batch_is_six_posts_two_health_and_output_cannot_be_reused(packet, monkeypatch, tmp_path):
    monkeypatch.setenv('FICTIONAL_NATURAL_KEY', 'natural-secret-not-output')
    monkeypatch.setenv('FICTIONAL_ANALYSIS_KEY', 'analysis-secret-not-output')
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == 'GET':
            assert request.url.path == '/healthz'
            assert 'authorization' not in request.headers
            return httpx.Response(200, json={'status': 'ok'})
        case = packet['cases'][len([r for r in calls if r.method == 'POST']) - 1]
        assert request.content == case['wire_json'].encode()
        expected = 'natural' if case['auth_scope'] == 'natural' else 'analysis'
        assert request.headers['Authorization'] == 'Bearer ' + expected + '-secret-not-output'
        return httpx.Response(200, json={'model': 'synthetic-only'})

    output = tmp_path / 'responses.json'
    kwargs = dict(endpoint='https://fictional.invalid/v1/chat/completions',
        health_endpoint='https://fictional.invalid/healthz', output=output,
        auth_envs=dict(natural='FICTIONAL_NATURAL_KEY', analysis='FICTIONAL_ANALYSIS_KEY'),
        transport=httpx.MockTransport(handler))
    result = await tool.execute_packet(packet, **kwargs)
    assert [r.method for r in calls] == ['GET'] + ['POST'] * 6 + ['GET']
    assert len(result['responses']) == 6 and result['attempt_consumed'] is True
    assert '-secret-not-output' not in output.read_text()
    assert output.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        await tool.execute_packet(packet, **kwargs)
    assert len(calls) == 8


@pytest.mark.asyncio
async def test_timeout_or_unknown_ack_never_retries_or_advances(packet, monkeypatch, tmp_path):
    monkeypatch.setenv('FICTIONAL_NATURAL_KEY', 'fictional-key')
    monkeypatch.setenv('FICTIONAL_ANALYSIS_KEY', 'fictional-key')
    calls = []

    def handler(request):
        calls.append(request.method)
        if request.method == 'POST':
            raise httpx.ReadTimeout('synthetic ACK loss')
        return httpx.Response(200, json={'status': 'ok'})

    result = await tool.execute_packet(packet,
        endpoint='https://fictional.invalid/v1/chat/completions',
        health_endpoint='https://fictional.invalid/healthz',
        auth_envs=dict(natural='FICTIONAL_NATURAL_KEY', analysis='FICTIONAL_ANALYSIS_KEY'),
        output=tmp_path / 'unknown.json', transport=httpx.MockTransport(handler))
    assert calls == ['GET', 'POST', 'GET']
    assert result['responses'][0]['state'] == 'FAILED_OR_ACK_UNKNOWN'


@pytest.mark.asyncio
async def test_batch_deadline_stops_new_posts_and_health(packet, monkeypatch, tmp_path):
    monkeypatch.setenv('FICTIONAL_NATURAL_KEY', 'fictional-key')
    monkeypatch.setenv('FICTIONAL_ANALYSIS_KEY', 'fictional-key')
    elapsed = [0.0]
    calls = []

    def handler(request):
        calls.append(request.method)
        if request.method == 'POST':
            elapsed[0] = 300.0
        return httpx.Response(200, json={'status': 'synthetic-only'})

    result = await tool.execute_packet(packet,
        endpoint='https://fictional.invalid/v1/chat/completions',
        health_endpoint='https://fictional.invalid/healthz',
        auth_envs=dict(natural='FICTIONAL_NATURAL_KEY', analysis='FICTIONAL_ANALYSIS_KEY'),
        output=tmp_path / 'deadline.json', transport=httpx.MockTransport(handler), clock=lambda: elapsed[0])
    assert calls == ['GET', 'POST'] and len(result['responses']) == 1
    assert result['failure'] == 'batch_deadline_reached'
    assert result['health_after'] is None and result['elapsed_seconds'] == 300.0


def test_unchanged_raw_returns_to_existing_cpu_owners(packet):
    from analysis_if_route_service import _restore_prepared
    if_packet = _if_slot_packet
    from analysis_semantic_map import MODEL_SCHEMA
    recorded = json.loads((Path(__file__).parent / 'fixtures/piece_cmee_realization_recorded.json').read_text())
    piece_raw = {'PIECE-' + row['case_id']: row['raw_output'] for row in recorded['rows']}
    rows = []
    for case in packet['cases']:
        wire = json.loads(case['wire_json'])
        if case['owner'] == 'emlis':
            raw = '書いてくださった内容を受け取りました。'
        elif case['owner'] == 'piece':
            raw = piece_raw[case['case_id']]
        elif case['owner'] == 'if':
            raw = json.dumps(if_packet(_restore_prepared(case['prepared'])), ensure_ascii=False)
        else:
            material = json.loads(wire['messages'][1]['content'])
            field = material['fields'][0]
            raw = json.dumps(dict(schema_version=MODEL_SCHEMA,
                overview=dict(title='記録にあること', summary='記録した内容を分けて読みます。'),
                nodes=[dict(node_id='n1', node_kind='STATE_CONTEXT', title='ノートに書いたこと',
                    summary='記録した内容です。', explanation='本人の記録から読みます。',
                    perspective='SELF', unknowns=[],
                    evidence=[dict(field=field['field'], quote=field['text'])])], edges=[]), ensure_ascii=False)
        response = dict(model=wire['model'], choices=[dict(finish_reason='stop',
            message=dict(role='assistant', content=raw))])
        if case['owner'] == 'piece':
            response['candidate_format'] = 'piece.field_slots.v1'
        rows.append(dict(case_id=case['case_id'], attempt=1, state='RECEIVED',
            status_code=200, body=json.dumps(response, ensure_ascii=False)))
    results = dict(packet_sha256=tool.sha(tool.canonical(packet)), responses=rows)
    before = copy.deepcopy(results)
    admitted = tool.admit_results(packet, results)
    assert results == before
    assert admitted['model_calls'] == admitted['database_writes'] == 0
    assert [row['status'] for row in admitted['results']] == [
        'FORMAT_ADMITTED', 'FORMAT_ADMITTED', 'GENERATED', 'GENERATED', 'GENERATED', 'GENERATED']
    for received, checked in zip(rows, admitted['results'], strict=True):
        raw = json.loads(received['body'])['choices'][0]['message']['content']
        assert checked['raw_sha256'] == tool.sha(raw)
    results['packet_sha256'] = 'wrong'
    with pytest.raises(ValueError, match='response_packet_binding_invalid'):
        tool.admit_results(packet, results)


def _if_slot_packet(prepared, count=None, material=None):
    """Fictional proposal with the current serving slots, admitted independently."""
    from test_analysis_if_routes import packet as original_packet
    value = original_packet(prepared, count=count)
    material = material or json.loads(prepared.messages()[1]['content'])
    for scenario in value['scenarios']:
        choice, unknown = scenario['nodes'][1:]
        choice.update(node_id='choice', step_kind='POSSIBLE_CHOICE')
        unknown.update(node_id='unknown', step_kind='UNKNOWN_AFTERMATH')
        anchors = [dict(node_id='anchor_' + str(i), step_kind='BASE_MAP_ANCHOR', origin='OBSERVED_ANCHOR',
            text=anchor['visible_label'], anchor_ref=anchor['node_ref'], source_refs=[], unknown_reasons=[])
            for i, anchor in enumerate(material['anchors'], 1)]
        scenario['nodes'] = anchors + [choice, unknown]
        scenario['required_conditions'] = [dict(condition_id='constraint_' + str(i), text=f['text'],
            source_refs=[f['field']]) for i, f in enumerate(
                [f for f in material['fields'] if f['purpose'] == 'CONSTRAINT'], 1)]
        scenario['edges'] = [dict(edge_id='anchor_' + str(i) + '_to_choice', **{'from': a['node_id'],
            'to': 'choice'}, condition_refs=[]) for i, a in enumerate(anchors, 1)] + [
                dict(edge_id='choice_to_unknown', **{'from':'choice','to':'unknown'}, condition_refs=[])]
    return value


def _if_parser_accepts(messages, raw):
    from ai.tools.serve_emlis_natural_reply import semantic_json_parser
    # Use the same pinned parser and initial Unicode alphabet as serving.
    raw_bytes = raw.encode('utf-8')
    decoded = raw_bytes.decode('utf-8')
    assert decoded.encode('utf-8') == raw_bytes
    parser = semantic_json_parser(messages, ''.join(dict.fromkeys(decoded)))
    for character in decoded:
        if character not in parser.get_allowed_characters():
            return False
        parser = parser.add_character(character)
    return parser.can_end()


def test_if_dispatcher_real_grammar_raw_and_existing_meaning_owner(packet):
    from ai.tools.serve_emlis_natural_reply import semantic_output_schema, semantic_json_parser, IF_CANDIDATE_SCHEMA
    from analysis_if_route_service import _restore_prepared
    from cocolon_meaning_experience_engine.engine import MeaningExperienceEngine
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        AnalysisModelQuotedParentUnitsResponse, digest)
    if_packet = _if_slot_packet
    case = packet['cases'][-1]
    prepared = _restore_prepared(case['prepared'])
    messages = prepared.messages()
    schema = semantic_output_schema(messages)
    assert schema['properties']['schema_version']['enum'] == [IF_CANDIDATE_SCHEMA]
    assert semantic_json_parser(messages, 'abc').config.force_json_field_order is True

    def admit(value):
        raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
        assert _if_parser_accepts(messages, raw)
        response = AnalysisModelQuotedParentUnitsResponse(prepared.request_ref,
            digest(messages), tool.sha(raw), 'stop', raw)
        return MeaningExperienceEngine().generate(prepared.request, semantic_input=response)

    value = if_packet(prepared)
    valid = admit(value)
    assert valid.status.value == 'GENERATED' and valid.artifact is not None
    assert valid.artifact.to_storage()['model_receipt']['raw'] == json.dumps(
        value, ensure_ascii=False, separators=(',', ':'))
    # Generation forbids an invented person choice; direct receipts still
    # fail the independent owner rather than being repaired by the mask.
    changed = copy.deepcopy(value)
    chosen = changed['scenarios'][0]['nodes'][1]
    chosen.update(origin='USER_CHOICE', text='本人が選んだと勝手に決めた別の案。')
    changed_raw = json.dumps(changed, ensure_ascii=False, separators=(',', ':'))
    assert not _if_parser_accepts(messages, changed_raw)
    assert MeaningExperienceEngine().generate(prepared.request, semantic_input=
        AnalysisModelQuotedParentUnitsResponse(prepared.request_ref, digest(messages),
            tool.sha(changed_raw), 'stop', changed_raw)).status.value == 'REJECTED'
    pending = admit(dict(schema_version=IF_CANDIDATE_SCHEMA, scenarios=[],
        clarification=dict(reason_code='CONSTRAINT_UNCLEAR', prompt='大切な条件を教えてください。')))
    assert pending.status.value == 'QUESTION_PENDING' and pending.artifact is None
    invalid = copy.deepcopy(value)
    invalid['scenarios'][0]['extra'] = 'unexpected'
    assert not _if_parser_accepts(messages, json.dumps(invalid, ensure_ascii=False))


def test_if_generation_binds_origins_without_dropping_escaped_source_text(packet):
    from analysis_if_route_service import _restore_prepared
    if_packet = _if_slot_packet
    prepared = _restore_prepared(packet['cases'][-1]['prepared'])
    messages = prepared.messages()
    material = json.loads(messages[1]['content'])
    value = if_packet(prepared)

    def accepts(candidate):
        return _if_parser_accepts(messages, json.dumps(candidate, ensure_ascii=False, separators=(',', ':')))

    assert accepts(value)  # Includes a genuine anchor with an escaped newline.
    anchor = next(n for n in value['scenarios'][0]['nodes'] if n['origin'] == 'OBSERVED_ANCHOR')
    assert '\n' in anchor['text']
    changed = copy.deepcopy(value)
    wrong = next(n for n in changed['scenarios'][0]['nodes'] if n['origin'] == 'OBSERVED_ANCHOR')
    wrong.update(text=material['fields'][1]['text'], anchor_ref=None, source_refs=[2])
    assert not accepts(changed)
    changed = copy.deepcopy(value)
    next(n for n in changed['scenarios'][0]['nodes'] if n['origin'] == 'UNKNOWN')['unknown_reasons'] = []
    assert not accepts(changed)
    # IF's isolated grammar now enforces the empty list, while the independent
    # owner still refuses a direct receipt which bypassed generation constraints.
    changed = copy.deepcopy(value)
    next(n for n in changed['scenarios'][0]['nodes'] if n['origin'] == 'UNKNOWN')['source_refs'] = [1]
    from cocolon_meaning_experience_engine import MeaningExperienceEngine
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import AnalysisModelQuotedParentUnitsResponse, digest
    raw = json.dumps(changed, ensure_ascii=False, separators=(',', ':'))
    assert not accepts(changed)
    assert MeaningExperienceEngine().generate(prepared.request, semantic_input=
        AnalysisModelQuotedParentUnitsResponse(prepared.request_ref, digest(messages),
            tool.sha(raw), 'stop', raw)).status.value == 'REJECTED'
    chosen = next(n for n in value['scenarios'][0]['nodes'] if n['origin'] == 'SIMULATED_EXTENSION')
    # An unknown explanation belongs to UNKNOWN, never an invented action.
    changed = copy.deepcopy(value)
    next(n for n in changed['scenarios'][0]['nodes'] if n['origin'] == 'SIMULATED_EXTENSION')[
        'unknown_reasons'] = ['結果を確かめる材料がありません。']
    assert not accepts(changed)
    chosen.update(origin='USER_CHOICE', text=material['fields'][0]['text'], source_refs=[1])
    assert not accepts(value)  # Intent repeated in each graph is not a proposed action.
    # A partial authentic option remains eligible, independently of the intent.
    number = len(material['fields']) + 1
    option = '話が終わったら、自分の意見を一つ伝えたい。'
    material['fields'].append(dict(field=number, source_role='SIMULATION_SESSION_MATERIAL',
        purpose='PERSON_ALTERNATIVE', text=option))
    messages[1]['content'] = json.dumps(material, ensure_ascii=False)
    chosen.update(text=option, source_refs=[number])
    assert accepts(value)
    for key, bad in [('text', option[:-1]), ('source_refs', [2])]:
        changed = copy.deepcopy(value)
        next(n for n in changed['scenarios'][0]['nodes'] if n['origin'] == 'USER_CHOICE')[key] = bad
        assert not accepts(changed)


@pytest.mark.parametrize('anchor_count', [1, 2])
def test_person_authored_if_labels_and_choices_remain_exact_without_duplicate_steps(packet, anchor_count):
    from analysis_if_route_service import _restore_prepared
    if_packet = _if_slot_packet
    prepared = _restore_prepared(packet['cases'][-1]['prepared'])
    messages = prepared.messages()
    material = json.loads(messages[1]['content'])
    choices = ['資料を20分読んでから、残り10分で要点を書く。',
        '最初の10分で疑問点を書き、残り20分で読む。',
        '資料を15分読み、残り15分で明日の作業順を書く。']
    numbers = []
    for text in choices:
        number = len(material['fields']) + 1
        material['fields'].append(dict(field=number, source_role='SIMULATION_SESSION_MATERIAL',
            purpose='PERSON_ALTERNATIVE', text=text))
        numbers.append(number)
    material['requested_candidate_count'] = 3
    if anchor_count == 2:
        material['anchors'].append(dict(node_ref='second-anchor', visible_label='別の観測項目です。'))
    messages[1]['content'] = json.dumps(material, ensure_ascii=False)
    value = if_packet(prepared, count=3)
    for index, scenario in enumerate(value['scenarios']):
        scenario['label'] = choices[index]
        choice = scenario['nodes'][1]
        choice.update(node_id='choice', origin='USER_CHOICE', text=choices[index], source_refs=[numbers[index]])
        unknown = scenario['nodes'][2]
        unknown['node_id'] = 'unknown'
        anchors = [dict(node_id='anchor_' + str(i), step_kind='BASE_MAP_ANCHOR', origin='OBSERVED_ANCHOR',
            text=anchor['visible_label'], anchor_ref=anchor['node_ref'], source_refs=[], unknown_reasons=[])
            for i, anchor in enumerate(material['anchors'], 1)]
        scenario['nodes'] = anchors + [choice, unknown]
        scenario['edges'] = [dict(edge_id='anchor_' + str(i) + '_to_choice', **{'from':'anchor_' + str(i),
            'to':'choice'}, condition_refs=[]) for i in range(1, anchor_count + 1)]
        scenario['edges'].append(dict(edge_id='choice_to_unknown', **{'from':'choice','to':'unknown'}, condition_refs=[]))
    def accepts(candidate):
        return _if_parser_accepts(messages, json.dumps(candidate, ensure_ascii=False, separators=(',', ':')))
    assert accepts(value)
    assert _if_parser_accepts(messages, json.dumps(value, ensure_ascii=False, indent=1))
    for transform in [lambda nodes: nodes[:-1], lambda nodes: nodes + [nodes[-1]],
                      lambda nodes: nodes[:-2] + [nodes[-1], nodes[-2]]]:
        changed = copy.deepcopy(value)
        changed['scenarios'][0]['nodes'] = transform(changed['scenarios'][0]['nodes'])
        assert not accepts(changed)
    changed = copy.deepcopy(value)
    changed['scenarios'][0]['edges'][-1]['to'] = 'absent'
    assert not accepts(changed)
    changed = copy.deepcopy(value)
    changed['scenarios'][0]['label'] = choices[1]
    assert not accepts(changed)  # Label and USER_CHOICE must bind to the same option.
    changed = copy.deepcopy(value)
    changed['scenarios'][2]['label'] = '資料を半分読み、作業順を書く。'
    assert not accepts(changed)
    changed = copy.deepcopy(value)
    changed['scenarios'][0]['nodes'][anchor_count].update(origin='SIMULATED_EXTENSION',
        text='午前の30分で20分読み、残り10点を要点に配分する。')
    assert not accepts(changed)
    # Partial or repeated person options do not collapse three requested
    # hypothetical choices into a single allowed label.
    for remaining in ([material['fields'][-3]], [material['fields'][-3]] * 3):
        partial = copy.deepcopy(messages)
        fields = [f for f in material['fields'] if f['purpose'] != 'PERSON_ALTERNATIVE']
        fields += [dict(f, field=len(fields) + i + 1) for i, f in enumerate(remaining)]
        partial[1]['content'] = json.dumps(dict(material, fields=fields), ensure_ascii=False)
        generic = if_packet(prepared, count=3, material=json.loads(partial[1]['content']))
        assert _if_parser_accepts(partial, json.dumps(generic, ensure_ascii=False, separators=(',', ':')))


@pytest.mark.parametrize('text', ['一行目\n二行目', '「引用」 "語"', 'path\\file',
    '前\t後', '前\r後', '前\x00後', '補足🙂'])
def test_if_exact_enum_preserves_json_escaped_text_without_changing_upstream(text):
    from ai.tools.serve_emlis_natural_reply import _if_json_schema_parser
    from lmformatenforcer import CharacterLevelParserConfig, jsonschemaparser
    original = (jsonschemaparser.StringParsingState, jsonschemaparser.ListParsingState)
    schema = {'type': 'object', 'properties': {'quote': {'type': 'string', 'enum': [text]}},
        'required': ['quote'], 'additionalProperties': False}

    def accepts(value):
        raw = json.dumps({'quote': value}, ensure_ascii=False, separators=(',', ':'))
        parser = _if_json_schema_parser(schema, CharacterLevelParserConfig(alphabet=''.join(dict.fromkeys(raw))))
        for char in raw:
            if char not in parser.get_allowed_characters():
                return False
            parser = parser.add_character(char)
        return parser.can_end()

    assert accepts(text)
    assert not accepts(text + '別文')
    assert (jsonschemaparser.StringParsingState, jsonschemaparser.ListParsingState) == original


def test_if_real_serving_closure_selects_mask_and_returns_exact_raw_to_owner(packet, monkeypatch):
    import time
    from analysis_if_route_service import _restore_prepared
    if_packet = _if_slot_packet
    from test_piece_model_server_constraints import synthetic_generator
    from cocolon_meaning_experience_engine.engine import MeaningExperienceEngine
    from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import (
        AnalysisModelQuotedParentUnitsResponse, digest)
    prepared = _restore_prepared(packet['cases'][-1]['prepared'])
    raw = json.dumps(if_packet(prepared), ensure_ascii=False, separators=(',', ':'))
    generate, captured, expected, eos = synthetic_generator(monkeypatch,
        constrained=True, raw_output=raw)
    returned, finish = generate(prepared.messages(), time.monotonic() + 10)
    assert (returned, finish) == (expected, 'stop')
    assert returned.encode('utf-8') == raw.encode('utf-8')
    assert len(captured['generate']) == 1
    options = captured['generate'][0]
    assert options['max_new_tokens'] == 4096 and options['eos_token_id'] == eos
    assert callable(options['prefix_allowed_tokens_fn'])
    outcome = MeaningExperienceEngine().generate(prepared.request,
        semantic_input=AnalysisModelQuotedParentUnitsResponse(prepared.request_ref,
            digest(prepared.messages()), tool.sha(returned), finish, returned))
    assert outcome.status.value == 'GENERATED'


@pytest.mark.parametrize('change', [
    lambda value: value.update(extra='unexpected'),
    lambda value: value.update(base_map_kind='PERSON_ORIGINAL'),
    lambda value: value.update(requested_candidate_count=True),
    lambda value: value['fields'][0].update(source_role='ORIGINAL_INPUT'),
    lambda value: value['fields'][0].update(extra='unexpected'),
])
def test_if_marker_requires_exact_prepared_shape(packet, change):
    from ai.tools.serve_emlis_natural_reply import semantic_output_schema
    messages = json.loads(packet['cases'][-1]['wire_json'])['messages']
    material = json.loads(messages[1]['content'])
    change(material)
    messages[1]['content'] = json.dumps(material, ensure_ascii=False)
    with pytest.raises(ValueError, match='if_material_invalid'):
        semantic_output_schema(messages)


def test_if_dispatch_preserves_current_map_sequence_and_unmarked_fields():
    from ai.tools.serve_emlis_natural_reply import semantic_output_schema, semantic_json_parser
    messages = [dict(role='system', content='synthetic'), dict(role='user', content=json.dumps(
        dict(fields=[dict(field=1, text='部屋を整えた。')]), ensure_ascii=False))]
    schema = semantic_output_schema(messages)
    assert len(tool.canonical(schema).encode()) == 2275
    # The intentional semantic-map sequence is evidence before meaning and
    # overview after nodes/edges. IF dispatch must not modify that grammar.
    assert schema['required'] == ['schema_version', 'nodes', 'edges', 'overview']
    assert schema['properties']['nodes']['items']['required'][0] == 'evidence'
    assert tool.sha(tool.canonical(schema)) == 'ac39c4f1c4638abba9f7b3d3a4c6b55ecd9ceb3a6d78d55f881f6a98d257d742'
    unmarked_parser = semantic_json_parser(messages, 'abc')
    material = json.loads(messages[1]['content'])
    material['model_schema'] = 'different.owner.v1'
    messages[1]['content'] = json.dumps(material, ensure_ascii=False)
    assert semantic_output_schema(messages) == schema
    assert (semantic_json_parser(messages, 'abc').config.force_json_field_order
        == unmarked_parser.config.force_json_field_order)


def test_standard_if_keeps_all_anchors_and_known_conditions_in_decoding(packet):
    from analysis_if_route_service import _restore_prepared
    prepared = _restore_prepared(packet['cases'][-1]['prepared'])
    messages = prepared.messages()
    material = json.loads(messages[1]['content'])
    material['anchors'].append(dict(node_ref='second-anchor', visible_label='二つ目の基点。'))
    material['fields'].append(dict(field=3, source_role='SIMULATION_SESSION_MATERIAL',
        purpose='CONSTRAINT', text='追加費用はかけません。'))
    material['requested_candidate_count'] = 3
    messages[1]['content'] = json.dumps(material, ensure_ascii=False)
    value = _if_slot_packet(prepared, count=3, material=material)
    def accepts(v):
        return _if_parser_accepts(messages, json.dumps(v, ensure_ascii=False, separators=(',', ':')))
    assert accepts(value)
    for key, changed in [('required_conditions', []), ('nodes', value['scenarios'][0]['nodes'][1:])]:
        broken = copy.deepcopy(value)
        broken['scenarios'][0][key] = changed
        assert not accepts(broken)
    broken = copy.deepcopy(value)
    broken['scenarios'][0]['required_conditions'][1]['text'] = '費用をかけてもよい。'
    assert not accepts(broken)
    broken = copy.deepcopy(value)
    broken['scenarios'][0]['nodes'][-2].update(origin='USER_CHOICE',
        text=material['fields'][1]['text'], source_refs=[2])
    assert not accepts(broken)
