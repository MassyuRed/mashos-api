import asyncio
import hashlib
import json

import httpx
import pytest

import analysis_job_progress
import analysis_merge_wire as wire
from analysis_cumulative_service import map_projection_for_plan
from analysis_model_source import SelfHostedSemanticAnalysisModelSource
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.structure_continuity import REVIEW_KEY, valid_axis_proof
from test_analysis_commitment_distinction import ACTION
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_merge_scoped_commitments import _merge_snapshot, merge_artifact, response


def _bind_ordinarily(stage, artifact, *, commitment=False, ordinary=True, allow_unpunctuated_reason=False):
    version = artifact['merge_wire_version']
    plan = nodes = None
    for receipt in artifact['phases']:
        phase = receipt['phase']
        messages = core.semantic_node_local_v4_wire_messages(stage, phase, plan=plan, nodes=nodes)
        packet = wire.response_codec(messages).decode(json.loads(receipt['raw']))
        if phase == 'PLAN':
            plan = core.admit_semantic_node_local_v4_plan_response(stage, packet, merge_anchors=True,
                merge_action_sources=True, context_sources=True, distinct_context_sources=True,
                speaker_context_sources=True, attributed_context_sources=True)
        elif phase == 'NODES':
            nodes = core.admit_semantic_node_local_v4_nodes_response(stage, plan, packet,
                                                                   bound_titles=True, ordered_titles=True)
        else:
            if commitment:
                bound = core.semantic_node_local_v4_commitment_distinction_messages(stage, plan, nodes, messages,
                                                                                   wire_version=version)
                assert bound is not messages
                messages = bound
            if ordinary:
                bound = core.semantic_node_local_v4_ordinary_structure_messages(stage, plan, nodes, messages,
                    wire_version=version, allow_unpunctuated_reason=allow_unpunctuated_reason)
                assert bound is not messages
                messages = bound
            receipt['messages_sha256'] = core.semantic_map_hash(messages)
            receipt['logical_messages_sha256'] = core.semantic_map_hash(wire.legacy_messages(messages))
            receipt['raw'] = wire.compact_json(wire.response_codec(messages).encode(packet))
            receipt['raw_sha256'] = hashlib.sha256(receipt['raw'].encode()).hexdigest()
    return artifact


def test_completed_actions_under_distinct_ordinary_conditions_compile_as_a_plus_comparison():
    snapshot = source_snapshot(2, tier='plus')
    notes = ('時刻表をもう一度見たくて、私は海側の席を選んだ。',
             '窓の外を撮るために、私は海側の席を選んだ。')
    for row, note in zip(snapshot['members'], notes, strict=True):
        row['original'].update(memo=note, memo_action='')
    stage = _merge_snapshot(snapshot)
    older = merge_artifact(stage, source_reading=True)
    assert not core.assemble_semantic_node_local_v4(stage, older)['overview']['primary_structures']
    new = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True))
    result = core.build_semantic_stage(stage, response(stage, new))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    axis, = projection['overview']['primary_structures']
    assert axis['scope'] == 'across_records'
    assert '時刻表をもう一度見たくて' in axis['description']
    assert '窓の外を撮るために' in axis['description']
    assert projection['edges'][0]['relation_kind'] == 'CONTEXT_CONTRAST'
    assert result.coverage['mapped_count'] == 2
    plus, text = map_projection_for_plan(projection, 'plus')
    assert plus['overview']['primary_structures'] == [{key: value for key, value in axis.items() if key != 'criterion'}]
    assert axis['title'] in text
    review = result.artifact.private_evidence()['graph']['meaning_review']
    proof, = review[REVIEW_KEY]
    assert valid_axis_proof(proof)
    assert not proof['contrasts'][0]['different_choices']
    assert len(proof['records']) == 2


@pytest.mark.parametrize('punctuated', [True, False])
def test_watashi_map_compares_completed_choices_split_across_the_input_fields(punctuated):
    snapshot = source_snapshot(2, tier='plus')
    first_marker, second_marker = ('ので、', 'ため、') if punctuated else ('ので', 'ので')
    records = (
        (f'窓際で音の変化を確かめたかった。外の音が小さかった{first_marker}',
         '私は窓側の席を選びました。そこで録音を聞き直しました。'),
        (f'録音の小さい音も拾って聞きたい。外の工事音が続いていた{second_marker}',
         '私は窓側の席を選びませんでした。入口側で録音を聞きました。'),
    )
    for row, (thought, action) in zip(snapshot['members'], records, strict=True):
        row['original'].update(memo=thought, memo_action=action)
    stage = _merge_snapshot(snapshot)
    older = merge_artifact(stage, source_reading=True)
    assert not core.assemble_semantic_node_local_v4(stage, older)['overview']['primary_structures']
    artifact = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True),
                                allow_unpunctuated_reason=not punctuated)
    result = core.build_semantic_stage(stage, response(stage, artifact))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    axis, = projection['overview']['primary_structures']
    assert axis['scope'] == 'across_records'
    assert '外の音が小さかったため、窓側の席を選びました。' in axis['description']
    assert '外の工事音が続いていたため、窓側の席を選びませんでした。' in axis['description']
    assert 'そこで録音を聞き直し' not in axis['description']
    assert projection['edges'][0]['relation_kind'] == 'CONTEXT_CONTRAST'
    proof, = result.artifact.private_evidence()['graph']['meaning_review'][REVIEW_KEY]
    assert valid_axis_proof(proof)
    assert len(proof['records']) == 2


@pytest.mark.parametrize('thought, action', [
    ('外の音が小さかった。', '私は窓側の席を選びました。'),
    ('外の音が小さかったので。録音の時刻を確認した。', '私は窓側の席を選びました。'),
    ('外の音が小さかったので', '姉が窓側の席を選びました。'),
    ('外の音が小さかったので', '私は窓側の席を選ぶつもりでした。'),
])
def test_unpunctuated_reason_does_not_join_unqualified_action_or_unconnected_fields(thought, action):
    from cocolon_meaning_experience_engine.cores.analysis.ordinary_choice_evidence import ordinary_choices

    snapshot = source_snapshot(2, tier='plus')
    for row in snapshot['members']:
        row['original'].update(memo=thought, memo_action=action)
    stage = _merge_snapshot(snapshot)
    assert not ordinary_choices(stage, json.loads(stage.material_json), allow_unpunctuated_reason=True)


def test_merge_reuses_old_ordinary_receipts_and_selects_wider_guidance_for_fresh_work(monkeypatch):
    snapshot = source_snapshot(3, tier='plus')
    records = (
        ('外の音が小さかったので', '私は窓側の席を選びました。'),
        ('外の工事音が続いていたので', '私は窓側の席を選びませんでした。'),
        ('手帳を閉じたら、心拍が落ち着いた。', ''),
    )
    for row, (thought, action) in zip(snapshot['members'], records, strict=True):
        row['original'].update(memo=thought, memo_action=action)
    stage = _merge_snapshot(snapshot)
    old = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True))
    new = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), allow_unpunctuated_reason=True)
    assert old['phases'][-1]['messages_sha256'] != new['phases'][-1]['messages_sha256']

    cache = {}
    remaining = core.SEMANTIC_MAP_NODE_LOCAL_V4_TOKEN_BUDGET
    for receipt in old['phases']:
        cache[receipt['phase']] = (remaining, receipt)
        remaining -= receipt['completion_tokens']

    async def read_cache(source, prepared):
        return cache

    monkeypatch.setattr(analysis_job_progress, 'map_merge_phase_responses', read_cache)
    calls = []

    def provider(request):
        receipt = new['phases'][len(calls)]
        assert core.semantic_map_hash(json.loads(request.content)['messages']) == receipt['messages_sha256']
        calls.append(receipt['phase'])
        return httpx.Response(200, json=dict(model='test-map-model', usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=receipt['raw']))]))

    transport = SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model='test-map-model', api_key='test', transport=httpx.MockTransport(provider),
        semantic_prompt_version=stage.prompt_version)
    resumed = asyncio.run(transport(stage, per_phase=True))
    assert json.loads(resumed.raw) == old and not calls
    cache.clear()
    acquired = asyncio.run(transport(stage, per_phase=True))
    assert json.loads(acquired.raw) == new and calls == ['PLAN', 'NODES', 'RELATIONS']


def test_preserves_existing_commitment_and_appends_a_separately_supported_comparison():
    snapshot = source_snapshot(3, tier='plus')
    snapshot['members'][0]['original'].update(memo='対応できる範囲は先に伝えたあと、追加の依頼も担当する前提で話が進められていた。',
                                             memo_action=ACTION)
    snapshot['members'][1]['original'].update(memo='静かに過ごしたくて、私は夕方の予定を見送った。', memo_action='')
    snapshot['members'][2]['original'].update(memo='夜の予定を取り下げたら、家でゆっくり食べられた。', memo_action='')
    stage = _merge_snapshot(snapshot)
    artifact = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True), commitment=True)
    result = core.build_semantic_stage(stage, response(stage, artifact))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    first, second = projection['overview']['primary_structures']
    assert first['scope'] == 'in_this_record' and '追加の依頼への返事' in first['title']
    assert second['scope'] == 'across_records' and '予定の調整' in second['title']
    assert {edge['relation_kind'] for edge in projection['edges']} == {'SHARED_MEANING', 'CONTEXT_CONTRAST'}
    assert result.coverage['mapped_count'] == 3
    review = result.artifact.private_evidence()['graph']['meaning_review']
    assert len(review[REVIEW_KEY]) == 2 and all(valid_axis_proof(proof) for proof in review[REVIEW_KEY])
    ordinary, = review['original_ordinary_structure_roots']
    assert ordinary['title'] == second['title'] and len(ordinary['records']) == 2
    artifact['phases'][-1]['logical_messages_sha256'] = '0' * 64
    with pytest.raises(core.AnalysisSemanticMapError, match='lineage_invalid'):
        core.assemble_semantic_node_local_v4(stage, artifact)


def test_distinct_actions_with_the_same_written_result_get_a_shared_edge():
    snapshot = source_snapshot(2, tier='plus')
    notes = ('手帳を閉じたら、心拍が落ち着いた。', '窓を開いたら、心拍が落ち着いた。')
    for row, note in zip(snapshot['members'], notes, strict=True):
        row['original'].update(memo=note, memo_action='')
    stage = _merge_snapshot(snapshot)
    artifact = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True))
    result = core.build_semantic_stage(stage, response(stage, artifact))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    axis, = projection['overview']['primary_structures']
    assert axis['scope'] == 'across_records'
    assert axis['criterion'] == 'どちらの場面でも、行動したあとに、心拍が落ち着いたと記録しています。'
    assert axis['description'].count('手帳を閉じた') == axis['description'].count('窓を開いた') == 1
    assert projection['edges'][0]['relation_kind'] == 'SHARED_MEANING'
    assert result.coverage['mapped_count'] == 2


def test_keeps_the_different_written_outcomes_of_a_shared_aspect():
    snapshot = source_snapshot(2, tier='plus')
    notes = ('午後の遠出の予定を取り下げたら、落ち着いて夕食を食べられた。',
             '翌日の予定を増やさずにいたら、気持ちが落ち着いた。')
    for row, note in zip(snapshot['members'], notes, strict=True):
        row['original'].update(memo=note, memo_action='')
    stage = _merge_snapshot(snapshot)
    artifact = _bind_ordinarily(stage, merge_artifact(stage, source_reading=True))
    result = core.build_semantic_stage(stage, response(stage, artifact))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    axis, = projection['overview']['primary_structures']
    assert axis['scope'] == 'across_records'
    assert axis['title'] == '予定の調整をめぐる二つの場面' and 'その後の落ち着き' in axis['criterion']
    assert '落ち着いて夕食を食べられた' in axis['description'] and '気持ちが落ち着いた' in axis['description']
    assert projection['edges'][0]['relation_kind'] == 'CONTEXT_CONTRAST'
