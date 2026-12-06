"""A recorded, separately answered additional request is only one scene."""
import asyncio
from copy import deepcopy
import json

import httpx
import pytest

import analysis_merge_wire as wire
import analysis_model_source as sources
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_merge_scoped_commitments import _merge_snapshot, merge_artifact, response


THOUGHT = ('対応できる範囲は先に伝えた。'
           '追加の依頼も担当する前提で話が進められていた。運ぶ時刻まで決めた覚えはない。')
ACTION = '最初に引き受けた作業と後から依頼された件について、それぞれに回答した。'


def test_current_merge_preserves_the_actual_reply_and_only_its_reported_context():
    snapshot = source_snapshot(2, tier='plus')
    snapshot['members'][0]['original'].update(
        memo='対応できる範囲は先に伝えたあと、追加の依頼も担当する前提で話が進められていた。',
        memo_action=ACTION)
    snapshot['members'][1]['original'].update(memo='日が差してきて気持ちがよかった。', memo_action='窓を開けた。')
    stage = _merge_snapshot(snapshot)
    older = merge_artifact(stage, source_reading=True)
    old_projection = core.assemble_semantic_node_local_v4(stage, older)
    assert old_projection['overview']['primary_structures'] == []
    phases = []

    def model_request(request):
        data = json.loads(request.content)
        system, user = wire.legacy_messages(data['messages'])
        phase = json.loads(user['content'])['author_phase']
        previous = older['phases'][len(phases)]
        phases.append(phase)
        if phase == 'RELATIONS':
            assert '実際に分けて返事をした内容' in system['content']
            assert previous['messages_sha256'] != core.semantic_map_hash(data['messages'])
        else:
            assert previous['messages_sha256'] == core.semantic_map_hash(data['messages'])
        return httpx.Response(200, json=dict(model=data['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=previous['raw']))]))

    model = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model='synthetic', api_key='synthetic', transport=httpx.MockTransport(model_request),
        semantic_prompt_version=stage.prompt_version)
    current = json.loads(asyncio.run(model(stage)).raw)
    assert phases == ['PLAN', 'NODES', 'RELATIONS']
    assert core.assemble_semantic_node_local_v4(stage, older) == old_projection
    finished = core.build_semantic_stage(stage, response(stage, current)).artifact
    projection = finished.safe_projection(authenticated_owner_scope=OWNER)
    axis, = projection['overview']['primary_structures']
    assert axis['scope'] == 'in_this_record'
    assert axis['node_refs'] == ['n1', 'n2']
    assert '追加で頼まれた分を分けて返事をしました' in axis['description']
    assert '前提で話が進んでいたと記録しています' in axis['description']
    assert '時刻' not in axis['description']
    assert '断った' not in axis['description']
    assert '了承した' not in axis['description']
    assert '分担' not in axis['description']
    edge, = projection['edges']
    assert edge['relation_kind'] == 'SHARED_MEANING'
    roots = finished.private_evidence()['graph']['meaning_review']['original_scoped_commitment_roots']
    assert [len(scene) for scene in roots] == [1, 1]
    assert len({root for scene in roots for root in scene}) == 2
    for field in ('messages_sha256', 'logical_messages_sha256'):
        mismatched = deepcopy(current)
        mismatched['phases'][-1][field] = older['phases'][-1][field]
        with pytest.raises(core.AnalysisSemanticMapError, match='lineage_invalid'):
            core.assemble_semantic_node_local_v4(stage, mismatched)


@pytest.mark.parametrize(('thought', 'action', 'origin_options', 'eligible'), [
    (THOUGHT, ACTION, {}, True),
    ('手伝える範囲を伝えたあとで、残りも引き受ける前提で話が進んでいた。',
     '引き受けていた部分と追加のお願いは区別して返答しました。', {}, True),
    ('対応できる範囲を伝えた後、追加分も担当する前提で話が進んだ。',
     '引き受けた範囲と、追加で依頼された分を分けて返事した。', {}, True),
    (THOUGHT, '最初に引き受けた作業と後から依頼された件について、それぞれに返答しようと思った。', {}, False),
    (THOUGHT, '同僚は最初に引き受けた作業と後から依頼された件について、それぞれに回答した。', {}, False),
    (THOUGHT, ACTION + '先ほどの記述は例文だった。', {}, False),
    (THOUGHT, '別件で連絡した。' + ACTION, {}, False),
    (THOUGHT, ACTION, {'perspective': 'OBSERVED_INTERACTION'}, False),
    (THOUGHT, ACTION, {'source_mode': 'DECIDED_PLAN'}, False),
    (THOUGHT, ACTION, {'active_source_updates': True}, False),
    ('追加の依頼も担当する前提で話が進められていた。', ACTION, {}, False),
    ('対応できる範囲は先に伝えたいと思った。追加の依頼も担当する前提で話が進められていた。', ACTION, {}, False),
])
def test_commitment_distinction_requires_recorded_scope_and_reply(thought, action, origin_options, eligible):
    fields = [
        dict(field=1, record=1, source_role='ORIGINAL_INPUT', field_path='memo', text=thought),
        dict(field=2, record=1, source_role='ORIGINAL_INPUT', field_path='memo_action', text=action),
    ]
    prepared = type('Prepared', (), dict(fields=tuple((field['field'], field['text']) for field in fields),
        active_source_updates=origin_options.get('active_source_updates', False), map_correction_sources_json=''))()
    unit = dict(source_mode=origin_options.get('source_mode', 'RECORDED'), unknowns=[],
                evidence=[dict(field=2, quote=action)])
    node = dict(node_id='n1', perspective=origin_options.get('perspective', 'SELF'), units=[unit])
    assert (core._v3_commitment_distinction_case(prepared, dict(fields=fields), [node]) is not None) is eligible
