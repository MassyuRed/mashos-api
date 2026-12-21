"""A saved Emlis correction can replace one person's whole, unique answer."""
from asyncio import run
from copy import deepcopy
import json

import pytest

import analysis_cumulative_service as cumulative
from analysis_observed_service import private_storage_evidence
from emlis_thread_service import EmlisThreadService, Q3_PROFILE, _request
from cocolon_meaning_experience_engine.natural_reply import NaturalReply
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as admission
from cocolon_meaning_experience_engine.cores.analysis.source_adapter import AnalysisSourceError
from test_analysis_active_update_material import saved_update
from test_analysis_emlis_direct_feeling_correction import direct_correction_migrations
from test_analysis_interpretation_correction_sources import sql_snapshot
from test_emlis_analysis_material import answer_request, prepare
from test_emlis_interpretation_correction import correct
from test_emlis_natural_question_application import natural_questions, qdb
from test_emlis_q3_application import cont


def _fields(owner, snapshot):
    req = cumulative._cumulative_model_request(owner, snapshot)
    prepared = admission.prepare_analysis_semantic_map(req, snapshot,
        prompt_version=admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    return [field['text'] for field in json.loads(prepared.material_json)['fields']]


@pytest.mark.parametrize('tier, answers, index', [
    ('plus', ['私は仲間を守りたい。'], 0),
    ('premium', ['私は嬉しかった。', '私は資料を調べた。'], 0),
    pytest.param('premium', ['私は怖かった。', '私は嬉しかった。'], 0, id='first-feeling'),
    ('premium', ['私は資料を調べた。', '私は日程を決めた。', '私は嬉しかった。'], 1),
    ('premium', ['私は資料を調べた。', '私は嬉しかった。', '私は約束を守りたい。'], 2),
])
def test_saved_revision_preserves_the_other_rounds(
        qdb, direct_correction_migrations, natural_questions, tier, answers, index):
    memo = ''.join(('褒められたのに、嬉しくなかった。', '誘われたのに、悲しかった。',
                    '頼まれたのに、寂しかった。')[:len(answers)])
    owner, parent, _, _ = natural_questions(tier=tier, memo=memo)
    action = '私は費用を記録した。'
    assert 'code' not in qdb.query('UPDATE public.emotions SET memo_action=$2 WHERE id=$1', [parent, action])

    async def provider(material):
        return NaturalReply('ご自身が大切にしたいことを教えてくださったのですね。',
                            'synthetic-natural-provider', material.source_prefix_ref)

    service = EmlisThreadService(runtime_profile=Q3_PROFILE, natural_reply_source=provider, paid_question_policy=True)
    dto = run(service.start(owner, parent))
    for i, text in enumerate(answers):
        if i:
            dto = run(cont(service, owner, dto, 'continue-' + str(i)))
        assert dto['state'] == 'AWAITING_ANSWER' and dto['current_observation'] is None
        dto = run(service.answer(owner, dto['thread_id'], question_id=dto['pending_question']['question_id'],
            expected_revision=dto['revision'], idempotency_key='answer-' + str(i), answer_text=text,
            authored_at=qdb.query('SELECT clock_timestamp() AS t')['rows'][0]['t']))
    assert dto['state'] == 'COMPLETED'
    before = sql_snapshot(qdb, owner)
    old = answers[index].rstrip('。')
    if old == '私は怖かった':
        # The existing uncorrected answer remains out of scope.
        assert before['members'][0]['thread']['data']['analysis_material']['reason_codes'] == [
            'analysis_supplement_interpretation_pending']
        new, rendered = '私は寂しかった', '寂しかった（記録された気持ち）'
    else:
        assert _fields(owner, before) == [memo, action, *answers]
        new, rendered = '私は家族を守りたい', '家族を守ることへの希望'
    explanation = f'「{old}」ではなく「{new}」です。'
    revised = run(correct(service, owner, dto, text='ご自身が大切にしたいこと', explanation=explanation))
    assert revised['state'] == 'COMPLETED' and revised['correction_saved']
    assert run(service.get(owner, parent))['current_observation'] == revised['current_observation']
    saved = sql_snapshot(qdb, owner)
    raw, = saved['members']
    assert saved['guard'] != before['guard'] and raw['original'] == before['members'][0]['original']
    material = raw['thread']['data']['analysis_material']
    target = material['graph']['source_updates'][0]['target_evidence']
    source = next(s for s in material['sources'] if s['source_envelope_id'] == target['source_envelope_id'])
    assert source['source_role'] == 'SUPPLEMENTAL_ANSWER' and source['fields']['memo'] == answers[index]
    expected = [memo, action, *[a for i, a in enumerate(answers) if i != index], new]
    assert _fields(owner, saved) == expected
    assert [f['text'] for f in material['active_fields']] == expected
    artifact, coverage = cumulative.build_cumulative_map(owner, saved)
    assert artifact and coverage['mapped_count'] == 1
    graph = artifact.safe_projection(authenticated_owner_scope=owner)
    text = artifact.safe_text_projection(authenticated_owner_scope=owner)['text']
    assert rendered in text and '費用を記録する' in text
    if old == '私は怖かった':
        assert '嬉しかった（記録された気持ち）' in text and '怖かった' not in text
    assert old not in [n.visible_label for n in artifact.graph.nodes]
    private = dict(private_storage_evidence(artifact), coverage=coverage, source_record_refs=[parent])
    result = qdb.query('select public.analysis_cumulative_commit($1,$2,$3,$4::jsonb,$5::jsonb,$6,$7,$8) as id',
        [owner, saved['guard'], artifact.artifact_id, json.dumps(private), json.dumps(graph), text,
         saved['period_start'], saved['period_end']], 'service_role')
    assert 'code' not in result, result
    rid = result['rows'][0]['id']
    month = qdb.query('select snapshot_month from public.analysis_cumulative_months where artifact_id=$1',
        [rid], 'service_role')['rows'][0]['snapshot_month']
    value = qdb.query('select public.analysis_cumulative_read($1,$2,false,60,0,$3) as value',
        [owner, rid, month], 'service_role')
    item, = value['rows'][0]['value']['items']
    assert item['content_text'] == text
    node = next(n for n in graph['nodes'] if rendered in n['visible_label'])
    result = qdb.query('select public.analysis_cumulative_evidence($1,$2,$3) as value',
        [owner, rid, node['node_ref']], 'service_role')
    evidence, = cumulative._project_evidence(owner, result['rows'][0]['value'])
    assert evidence['answers'] == [explanation] and evidence['version_state'] == 'CURRENT'

    # A previous writer saved the same explanation as pending. Check the full
    # old derivation, then let the current source path resolve the answer.
    previous = deepcopy(saved)
    older, = previous['members']
    legacy = admission.prepare_emlis_analysis_material(_request(dict(older, tier=tier, now=previous['now'])),
        owner_scope=owner, original_record=older['original'], as_of=material['as_of'], original_targets_only=True)
    reason = ('analysis_supplement_interpretation_pending' if old == '私は怖かった'
              else 'analysis_correction_target_unresolved')
    assert legacy['reason_codes'] == [reason]
    last = [e for e in older['events'] if e['kind'] == 'OBSERVATION'][-1]['payload']['artifact']
    for target in (older['thread']['data'], last):
        target.update(analysis_material=legacy, analysis_state=legacy['state'])
    assert _fields(owner, previous) == expected
    legacy['reason_codes'] = ['altered']
    with pytest.raises(AnalysisSourceError, match='analysis_emlis_material_binding_invalid'):
        _fields(owner, previous)


@pytest.mark.parametrize('memo, action, answers', [
    ('私は演奏を続けたい。', '', ['私は演奏を続けたい。']),
    ('私は資料を読んだ。', '私は演奏を続けたい。', ['私は演奏を続けたい。']),
    ('私は資料を読んだ。', '', ['私は演奏を続けたい。', '私は演奏を続けたい。']),
    ('私は資料を読んだ。', '', ['私は演奏を続けたい。私は日程を決めた。']),
    ('私は資料を読んだ。', '', ['私は家族を守りたい。']),
])
def test_ambiguous_partial_or_absent_answer_is_not_a_revision_target(memo, action, answers):
    saved = saved_update('「私は演奏を続けたい」ではなく「私は撮影を続けたい」です。', memo=memo, action=action)
    material = prepare(saved, request=answer_request(saved, answers))
    assert material['reason_codes'] == ['analysis_correction_target_unresolved']
    assert not material['active_fields']


def test_withdraw_one_answer_without_erasing_other_answers():
    saved = saved_update('「私は演奏を続けたい」は取り消します。', memo='私は資料を読んだ。', action='')
    material = prepare(saved, request=answer_request(saved, ['私は演奏を続けたい。', '私は撮影を続けたい。']))
    assert [f['text'] for f in material['active_fields']] == ['私は資料を読んだ。', '私は撮影を続けたい。']
    assert material['graph']['source_updates'][0]['operation'] == 'WITHDRAW'


@pytest.mark.parametrize('answers', [
    ['私は怖かった。', '私は怖かった。'],
    ['怖かった。'],
    ['妹は怖かった。'],
    ['私は怖かったと思う。'],
    ['私は怖かった。私は資料を読んだ。'],
    ['「私は怖かった」と友人が話した。'],
])
def test_feeling_revision_requires_one_unambiguous_complete_self_answer(answers):
    saved = saved_update('「私は怖かった」ではなく「私は寂しかった」です。', memo='私は資料を読んだ。', action='')
    material = prepare(saved, request=answer_request(saved, answers))
    assert material['coverage']['active_state'] == 'PENDING'
    assert not material['active_fields']


def test_prior_complete_answer_policy_remains_verifiable_after_a_feeling_revision():
    saved = saved_update('「私は嬉しかった」ではなく「私は悲しかった」です。', memo='私は資料を読んだ。', action='')
    request = answer_request(saved, ['私は嬉しかった。'])
    current = prepare(saved, request=request)
    assert [f['text'] for f in current['active_fields']] == ['私は資料を読んだ。', '私は悲しかった']
    options = dict(owner_scope=current['owner_scope'], original_record=saved['original'], as_of=current['as_of'])
    legacy = admission.prepare_emlis_analysis_material(request, correction_scope='answers', **options)
    assert legacy['reason_codes'] == ['analysis_correction_replacement_unsupported']
    assert admission.rederive_saved_emlis_analysis_material(request, saved=legacy, **options) == legacy
    assert admission.rederive_saved_emlis_analysis_material(
        request, saved=legacy, discard_verified_legacy=True, **options) is None
