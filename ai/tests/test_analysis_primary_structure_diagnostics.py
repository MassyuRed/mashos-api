"""Inspect a failed merge without exposing source or proposed prose."""
import asyncio
import json
import logging

import httpx
import pytest

import analysis_merge_wire as wire
import analysis_model_source as sources
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from test_analysis_cumulative import source_snapshot
from test_analysis_merge_scoped_commitments import _merge_snapshot, merge_artifact


@pytest.mark.parametrize(('kind', 'outcome', 'reason'), [
    ('unbound', 'invalid', 'unbound_anchors'),
    ('unproven_pair', 'empty', 'no_independent_choice_pair'),
    ('unknown_factor', 'empty', 'factor_missing_from_required_text'),
    ('unsupported_case', 'empty', 'case_does_not_match_written_choice'),
    ('empty', 'empty', None),
])
def test_compact_merge_reports_only_counts_and_fixed_results(caplog, kind, outcome, reason):
    private = 'スミレ色の記念品'
    snapshot = source_snapshot(2, tier='plus')
    notes = (f'時間がなかったので、私は{private}を買わなかった。', '昨日は庭で木の葉を見ました。')
    for member, note in zip(snapshot['members'], notes, strict=True):
        member['original'].update(memo=note, memo_action='')
    stage = _merge_snapshot(snapshot)
    proposal = dict(scope='in_this_record', anchors=['n1.u1.e1'], heading=f'{private}の買い物',
        decision_factor='時間', criterion=f'時間がなかったので{private}を買いませんでした。',
        case_reading=f'時間に余裕がなかったので、{private}を買いませんでした。')
    if kind == 'unbound':
        proposal['anchors'] = ['n99.u1.e1']
    if kind == 'unproven_pair':
        proposal.update(scope='across_records', anchors=['n1.u1.e1', 'n2.u1.e1'])
    if kind == 'unknown_factor':
        proposal.update(decision_factor='色')
    original = merge_artifact(stage, source_reading=True, primary_structures=[] if kind == 'empty' else [proposal])
    calls = []

    def fake_provider(request):
        body = json.loads(request.content)
        messages = body['messages']
        phase = json.loads(wire.legacy_messages(messages)[1]['content'])['author_phase']
        receipt = original['phases'][len(calls)]
        calls.append(phase)
        assert core.semantic_map_hash(messages) == receipt['messages_sha256']
        # Constrain the RELATIONS phase to its current budget to avoid asking
        # for a second response, whose behavior is covered independently.
        consumed = body['max_tokens'] if phase == 'RELATIONS' else 100
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=consumed),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=receipt['raw']))]))

    transport = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model='synthetic', api_key='sensitive-not-loggable', transport=httpx.MockTransport(fake_provider),
        semantic_prompt_version=stage.prompt_version)
    with caplog.at_level(logging.INFO, logger=sources.__name__):
        if outcome == 'invalid':
            with pytest.raises(RuntimeError, match='analysis_model_source_unavailable'):
                asyncio.run(transport(stage))
        else:
            result = json.loads(asyncio.run(transport(stage)).raw)
            assert core.assemble_semantic_node_local_v4(stage, result) == core.assemble_semantic_node_local_v4(stage, original)
    assert calls == ['PLAN', 'NODES', 'RELATIONS']
    line, = [record.message for record in caplog.records if 'analysis_primary_structure_diagnostics' in record.message]
    assert f'pass=original outcome={outcome} ' in line
    counts = json.loads(line.split('counts=', 1)[1])
    assert counts['choice_anchors'] == counts['retry_choice_anchors'] == counts['choice_records'] == 1
    assert counts['retry_token_room'] is False
    assert counts['records'] == 2
    assert private not in line and 'sensitive-not-loggable' not in line and 'n1.u1.e1' not in line
    assert [row['result'] for row in counts['proposals']] == ([reason] if reason is not None else [])
