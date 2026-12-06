import asyncio
from copy import deepcopy
import json

import httpx
import pytest

import analysis_job_progress as progress
import analysis_merge_wire as wire
import analysis_model_source as sources
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from test_analysis_cumulative import source_snapshot
from test_analysis_merge_scoped_commitments import _merge_snapshot, merge_artifact


@pytest.mark.parametrize('outcome', ['repaired', 'empty', 'first_admitted', 'no_basis', 'still_empty',
                                     'unbound_retry', 'provider_limit', 'lost_lease', 'token_budget'])
def test_merge_reauthors_only_an_unsupported_primary_structure_with_a_grounded_case(outcome):
    first = ('寄り道の時間がなかったので、私は木のしおりを買わなかった。' if outcome != 'no_basis'
             else '寄り道の時間について考えた。')
    snapshot = source_snapshot(2, tier='plus')
    for member, memo in zip(snapshot['members'], (first, '午後は庭で葉の色を見た。'), strict=True):
        member['original'].update(memo=memo, memo_action='')
    prepared = _merge_snapshot(snapshot)
    invalid = dict(scope='across_records', anchors=['n1.u1.e1', 'n2.u1.e1'], decision_factor='寄り道の時間',
        heading='買い物と帰宅', criterion='どちらも寄り道の時間を大切にしています。',
        case_reading='葉を見る場面でも、寄り道の時間によってしおりを買うかを変えました。')
    valid = dict(scope='in_this_record', anchors=['n1.u1.e1'], decision_factor='寄り道の時間',
        heading='木のしおりを見送った日', criterion='この場面では、寄り道の時間を取れず、木のしおりを買いませんでした。',
        case_reading='寄り道の時間がなかったので、木のしおりを買いませんでした。')
    original = merge_artifact(prepared, source_reading=True,
        primary_structures=[] if outcome == 'empty' else [valid if outcome == 'first_admitted' else invalid])
    initial = core.assemble_semantic_node_local_v4(prepared, original)
    assert bool(initial['overview']['primary_structures']) == (outcome == 'first_admitted')
    requests, checks = [], []

    def handler(request):
        body = json.loads(request.content)
        messages = body['messages']
        logical = wire.legacy_messages(messages)
        phase = json.loads(logical[1]['content'])['author_phase']
        retrying = phase == 'RELATIONS' and ('主要構造の候補を根拠に戻って検討し直します。' in logical[0]['content'])
        requests.append((phase, retrying))
        if not retrying:
            row = next(r for r in original['phases'] if r['phase'] == phase)
            text = row['raw']
            assert core.semantic_map_hash(messages) == row['messages_sha256']
        else:
            assert checks == [requests[:-1]]
            assert body['max_tokens'] == core.SEMANTIC_MAP_NODE_LOCAL_V4_TOKEN_BUDGET - 300
            if outcome == 'provider_limit':
                return httpx.Response(429, headers={'Retry-After': '180'})
            codec = wire.response_codec(messages)
            packet = codec.decode(json.loads(original['phases'][-1]['raw']))
            packet['primary_structures'] = [invalid if outcome == 'still_empty' else valid]
            if outcome == 'unbound_retry':
                packet['primary_structures'] = [dict(valid, anchors=['n99.u1.e1'])]
            text = wire.compact_json(codec.encode(packet))
        completion = body['max_tokens'] if outcome == 'token_budget' and phase == 'RELATIONS' else 100
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=completion),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=text))]))

    async def renew():
        return None

    async def check():
        checks.append(list(requests))
        if outcome == 'lost_lease':
            raise progress.MapJobClaimChanged('map_claim_changed')

    source = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model='test-model', api_key='synthetic-only', semantic_prompt_version=prepared.prompt_version,
        transport=httpx.MockTransport(handler))
    with progress.map_job_progress(renew, check):
        if outcome == 'lost_lease':
            with pytest.raises(progress.MapJobClaimChanged):
                asyncio.run(source(prepared, per_phase=True))
            assert checks == [[('PLAN', False), ('NODES', False), ('RELATIONS', False)]]
            assert requests == checks[0]
            return
        if outcome == 'provider_limit':
            with pytest.raises(sources.AnalysisModelRateLimited) as error:
                asyncio.run(source(prepared, per_phase=True))
            assert error.value.retry_after == 180 and requests[-1] == ('RELATIONS', True)
            return
        artifact = json.loads(asyncio.run(source(prepared, per_phase=True)).raw)
    expected = [('PLAN', False), ('NODES', False), ('RELATIONS', False)]
    if outcome in {'repaired', 'still_empty', 'unbound_retry'}:
        expected.append(('RELATIONS', True))
    assert requests == expected
    assert artifact['phases'][:2] == original['phases'][:2]
    joined = core.assemble_semantic_node_local_v4(prepared, artifact)
    if outcome == 'repaired':
        axis, = joined['overview']['primary_structures']
        assert axis['scope'] == 'in_this_record' and axis['node_refs'] == ['n1']
        assert axis['description'] == valid['criterion'] + valid['case_reading']
        for key in ('logical_messages_sha256', 'messages_sha256'):
            wrong = deepcopy(artifact)
            wrong['phases'][2][key] = '0' * 64
            with pytest.raises(core.AnalysisSemanticMapError, match='lineage_invalid'):
                core.assemble_semantic_node_local_v4(prepared, wrong)
    else:
        assert joined == initial
        if outcome != 'token_budget':
            assert artifact == original
