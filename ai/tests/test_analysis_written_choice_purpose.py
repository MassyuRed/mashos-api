"""Exercise literal one-scene purposes without changing older raw receipts."""
import asyncio
from copy import deepcopy
import json
from unittest.mock import AsyncMock

import httpx
import pytest

import analysis_cumulative_service as service
import analysis_job_progress as progress
import analysis_merge_wire as wire
import analysis_model_source as sources
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from test_analysis_cumulative import OWNER, source_snapshot
from test_analysis_merge_scoped_commitments import _merge_snapshot, merge_artifact, response


@pytest.mark.parametrize(('reason', 'statement', 'decision'), [
    ('原稿を読み返すために', '原稿を読み返すために、私は奥の席を選んだ。', '選びました'),
    ('原稿を読み返したくて', '原稿を読み返したくて私は奥の席を選んだ。', '選びました'),
    ('原稿を読み返すために', '原稿を読み返すために、私は奥の席を選ばなかった。', '選びませんでした'),
])
def test_v24_merge_preserves_known_receipts_and_bounds_written_purpose(reason, statement, decision, monkeypatch):
    snapshot = source_snapshot(2, tier='plus')
    other = '昨日は表紙を見やすくしたくて、私は窓の席を選んだ。'
    for member, memo in zip(snapshot['members'], (statement, other), strict=True):
        member['original'].update(memo=memo, memo_action='')
    stage = _merge_snapshot(snapshot)
    chosen = '選んだ' if decision == '選びました' else '選ばなかった'
    basis = '原稿を読み返すこと' if reason.endswith('ために') else '原稿を読み返したいという気持ち'
    candidate = dict(scope='in_this_record', anchors=['n1.u1.e1'], decision_factor='原稿を読み返',
        heading=f'奥の席を{chosen}場面', criterion=f'この場面では、{basis}が選択の理由でした。',
        case_reading=f'{reason}、奥の席を{decision}。')
    legacy = merge_artifact(stage, source_reading=True, primary_structures=[candidate])
    old_empty = core.assemble_semantic_node_local_v4(stage, legacy)
    assert old_empty['overview']['primary_structures'] == []
    phases_received = []

    def model_request(request):
        data = json.loads(request.content)
        messages = data['messages']
        system, user = wire.legacy_messages(messages)
        phase = json.loads(user['content'])['author_phase']
        receipt = legacy['phases'][len(phases_received)]
        phases_received.append(phase)
        if phase == 'RELATIONS':
            assert core.semantic_map_hash(messages) != receipt['messages_sha256']
            assert all(text in system['content'] for text in ('n1.u1.e1', 'in_this_recordだけ',
                '原文の理由・つなぎ方・選択', '「この場面では、」', '原文にない結果や別の理由を加えません'))
        else:
            assert core.semantic_map_hash(messages) == receipt['messages_sha256']
        return httpx.Response(200, json=dict(model=data['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=receipt['raw']))]))

    model = sources.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model='synthetic', api_key='synthetic', transport=httpx.MockTransport(model_request),
        semantic_prompt_version=stage.prompt_version)
    artifact = json.loads(asyncio.run(model(stage)).raw)
    assert phases_received == ['PLAN', 'NODES', 'RELATIONS']
    previous_phases = {row['phase']: (core.SEMANTIC_MAP_NODE_LOCAL_V4_TOKEN_BUDGET - 100 * index, row)
                       for index, row in enumerate(legacy['phases'])}
    monkeypatch.setattr(progress, 'map_merge_phase_responses', AsyncMock(return_value=previous_phases))
    resumed = asyncio.run(model(stage, per_phase=True))
    assert json.loads(resumed.raw) == legacy
    assert phases_received == ['PLAN', 'NODES', 'RELATIONS']
    assert core.assemble_semantic_node_local_v4(stage, legacy) == old_empty
    result = core.assemble_semantic_node_local_v4(stage, artifact)
    axis, = result['overview']['primary_structures']
    assert axis['scope'] == 'in_this_record'
    assert axis['description'] == candidate['criterion'] + candidate['case_reading']
    map_artifact = core.build_semantic_stage(stage, response(stage, artifact)).artifact
    visible, _ = service.map_projection_for_plan(map_artifact.safe_projection(authenticated_owner_scope=OWNER), 'plus')
    section, = visible['overview']['primary_structures']
    assert section['description'].count('奥の席を') == 1
    assert section['description'].endswith(f'奥の席を{decision}。')
    for field in ('messages_sha256', 'logical_messages_sha256'):
        mismatched = deepcopy(artifact)
        mismatched['phases'][-1][field] = legacy['phases'][-1][field]
        with pytest.raises(core.AnalysisSemanticMapError, match='lineage_invalid'):
            core.assemble_semantic_node_local_v4(stage, mismatched)


@pytest.mark.parametrize(('source', 'extra', 'change', 'eligible'), [
    ('原稿を読み返すために、私は奥の席を選んだ。', 'その後、私は落ち着いた。', {}, True),
    ('原稿を読み返すために私は奥の席を選んだ', '', {}, True),
    ('原稿を読み返すために、妹が奥の席を選んだ。', '', {}, False),
    ('原稿を読み返すために、私は田中が奥の席を選んだ。', '', {}, False),
    ('冷たくて、私は奥の席を選んだ。', '', {}, False),
    ('仮に原稿を読み返すために、私は奥の席を選んだ。', '', {}, False),
    ('原稿を読み返すために、私は奥の席を選びたい。', '', {}, False),
    ('原稿を読み返すために、私は奥の席を選んだ。', '実際は奥の席を選ばなかった。', {}, False),
    ('奥の席を選んだら落ち着いた。', '', {}, False),
    ('原稿を読み返すために、私は奥の席を選んだ。', '', dict(scope='across_records'), False),
    ('原稿を読み返すために、私は奥の席を選んだ。', '', dict(heading='毎回落ち着ける席'), False),
    ('原稿を読み返すために、私は奥の席を選んだ。', '', dict(heading='奥の席を選びました場面'), False),
    ('原稿を読み返すために、私は奥の席を選んだ。', '',
        dict(criterion='この場面では、原稿を読み返すために、いつも奥の席を選びました。'), False),
    ('原稿を読み返すために、私は奥の席を選んだ。', '',
        dict(case_reading='原稿を読み返すために、奥の席を選んだので落ち着きました。'), False),
    ('原稿を読み返すために、私は奥の席を選んだ。', '',
        dict(case_reading='原稿を読み返すために、奥の席を選びませんでした。'), False),
])
def test_written_purpose_requires_one_proven_literal_choice(source, extra, change, eligible):
    field = dict(field=1, record=1, source_role='ORIGINAL_INPUT', field_path='memo', text=source + extra)
    unit = dict(source_mode='RECORDED', evidence=[dict(field=1, quote=source)], unknowns=[])
    node = dict(node_id='n1', perspective='SELF', units=[unit])
    material = dict(fields=[field], records=[dict(record=1)], primary_structure_reading='karen.v3')
    prepared = type('Prepared', (), dict(prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
        active_source_updates=False, map_correction_sources_json='', complete_choice_source_json=''))()
    candidate = dict(scope='in_this_record', anchors=['n1.u1.e1'], decision_factor='原稿を読み返',
        heading='奥の席を選んだ場面', criterion='この場面では、原稿を読み返すことが選択の理由でした。',
        case_reading='原稿を読み返すために、奥の席を選びました。')
    if eligible:
        assert core._v3_written_purpose_matches(candidate, '原稿を読み返', (node, unit, field, source),
            core._semantic_display_sentences(material), {'memo': field['text']})
    else:
        # Positive proof never changes ordinary across-record policy, and generated
        # variants still require the existing one-record/role/source authorization.
        result = core._read_primary_structures(prepared, material, [node], [dict(candidate, **change)],
            allow_written_purpose=True)
        assert result == []


@pytest.mark.parametrize('sibling', ['これは架空の例です。実際は奥の席を選ばなかった。',
                                     '実際は奥の席を選ばなかった。'])
def test_unselected_action_can_revoke_the_choice(sibling):
    quote = '原稿を読み返すために、私は奥の席を選んだ。'
    field = dict(field=1, record=1, source_role='ORIGINAL_INPUT', field_path='memo', text=quote)
    action = dict(field, field=2, field_path='memo_action', text=sibling)
    unit = dict(source_mode='RECORDED', evidence=[dict(field=1, quote=quote)], unknowns=[])
    node = dict(node_id='n1', perspective='SELF', units=[unit])
    material = dict(fields=[field, action], records=[dict(record=1)], primary_structure_reading='karen.v3')
    prepared = type('Prepared', (), dict(prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
        active_source_updates=False, map_correction_sources_json='', complete_choice_source_json=''))()
    contexts = core._written_purpose_context(prepared, material)
    assert not core._written_purpose_choice((node, unit, field, quote),
        core._semantic_display_sentences(material), contexts[1])
