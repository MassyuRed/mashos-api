"""Actual saved dialogue, synthetic model responses, and reloaded maps."""
from dataclasses import replace
import json
from unittest.mock import AsyncMock

import httpx
from contextlib import contextmanager

import pytest

import analysis_cumulative_service as service
import analysis_model_source as model
import analysis_semantic_map as maps
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission as core
from cocolon_meaning_experience_engine.cores.analysis.source_adapter import AnalysisSourceError, freeze_analysis_sources
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_interpretation_correction_sources import sql_snapshot
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source  # noqa: PLC0414
from test_analysis_occurrence_v17_record_owners import packet
from test_analysis_v24_direct_capacity_recovery import bind_reply
from test_emlis_combined_answer_reception import _replay
from test_emlis_concern_and_decision_follow import _input
from test_emlis_natural_question_application import natural_questions
from test_emlis_q2_application import answer, run
from test_emlis_q3_application import cont


def _source(prepared):
    def provider(request):
        body = json.loads(request.content)
        _, stage, reply = bind_reply(body['messages'])
        if stage == 'PLAN':
            fields = json.loads(prepared.material_json)['fields']
            digest = reply['source_choices_sha256']
            # The author can select the first cue for an entire answer or
            # start its account at the present reply, after the earlier one.
            if len(fields) == 3 and 'し、' in fields[2]['text']:
                reply = packet(prepared, [[[(1, fields[0]['text']), (2, '前回は引き受けた。'), (2, '今回は断った。')],
                                           [(3, '先約があったし'), (2, '今回は断った。')]]])
            elif len(fields) == 4:
                reply = packet(prepared, [[[(2, '今回は断った。'), (3, fields[2]['text']), (4, fields[3]['text'])]]])
            else:
                reply = packet(prepared, [[[(f['field'], text) for text in core._semantic_qualification_spans(f['text'])]]
                                          for f in fields])
            reply['source_choices_sha256'] = digest
        if stage == 'RELATIONS':
            reply['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=500),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=json.dumps(reply, ensure_ascii=False)))]))

    return model.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        transport=httpx.MockTransport(provider), semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)


def test_current_reply_answer_and_partial_revision_stay_with_the_named_occasion(choice_sql_source, monkeypatch):
    db = choice_sql_source
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    paired = '先約があったし、準備する時間もなかったからです。'
    for words, reason in (
        (['先約があったからです。'], '先約があった'),
        ([paired], '先約があったし、準備する時間もなかった'),
        ([paired, '「準備する時間もなかった」ではなく「体調が悪かった」です。'], '先約があったし、体調が悪かった'),
        ([paired, '「先約があった」ではなく「体調が悪かった」です。'], '体調が悪かったし、準備する時間もなかった'),
        ([paired, '「先約があった」ではなく「体調が悪かった」です。', '体調を大切にしたかったです。'],
         '体調が悪かったし、準備する時間もなかった'),
    ):
        with contextmanager(natural_questions.__wrapped__)(db, monkeypatch) as make:
            user, parent = _input(make, db, 'premium' if len(words) > 1 else 'plus',
                '前回も今回も同僚から休日出勤を頼まれた。', '前回は引き受けた。今回は断った。', ['仕事'], '不安', 'medium')
            thread = _replay(monkeypatch, '前回と同じ理由で、今回も断ると決めたのですね。', [])
            dto = run(thread.start(user, parent))
            for i, text in enumerate(words):
                if i:
                    dto = run(cont(thread, user, dto, f'continue-{i}'))
                dto = run(answer(thread, user, dto, text, f'answer-{i}'))
                assert dto['answer_assessment'] == 'RESOLVED'
            skip = len(words) > 1 and '準備する時間' in words[1]
            if skip:
                dto = run(cont(thread, user, dto, 'next-question'))
                dto = run(thread.action(user, dto['thread_id'], action='skip', expected_revision=dto['revision'],
                                        question_id=dto['pending_question']['question_id'], idempotency_key='skip'))
            elif dto['can_continue']:
                dto = run(thread.action(user, dto['thread_id'], action='stop', expected_revision=dto['revision'],
                                        idempotency_key='stop'))
            assert dto['state'] == 'COMPLETED' and dto == run(thread.get(user, parent))
            prepared = maps.prepare_semantic_map(user, sql_snapshot(db, user),
                prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
            member, = prepared.request.members
            control = member.supplements[0].received_answer_control
            assert all(q.prompt_private not in prepared.material_json for q in control.questions)
            forged = replace(control, questions=(*control.questions[:-1], replace(control.questions[-1],
                prompt_private='前回、引き受けたのはなぜですか？')))
            altered = replace(member, supplements=tuple(replace(s, received_answer_control=forged) for s in member.supplements))
            with pytest.raises(AnalysisSourceError, match='analysis_supplement_binding_invalid'):
                freeze_analysis_sources(replace(prepared.request, members=(altered,)))
            if len(words) > 1:
                assert ('準備する時間' if skip else '先約') not in prepared.material_json
            initial = run(service.ensure_map(user, model_source=_source(prepared), paid_only=True))
            assert initial['report_id']
            proof, = db.query("select private_evidence->'graph'->'meaning_review'->'original_ordinary_structure_roots' as proof "
                "from public.analysis_observed_artifacts where id=$1 and user_id=$2",
                [initial['report_id'], user])['rows'][0]['proof']
            assert len(proof['roots']) == (4 if len(words) > 1 else 3)
            for tier in ('plus', 'premium', 'plus'):
                assert 'code' not in db.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
                saved = service.map_response_for_renderer(run(service.ensure_map(user, ensure=False)), 'semantic.v3')
                assert saved['report_id'] == initial['report_id']
                assert '前回は引き受けましたが、今回は断りました。' in saved['content_text']
                assert f'今回断ったのは、{reason}からです。' in saved['content_text']
                node, = saved['meta']['nodes']
                assert node['title'] == f'前回は引き受けた。今回は{reason}ので、断った'
                assert node['context'] == (['今回断った理由', reason] if tier == 'premium' else [])
                assert not saved['meta']['edges']
                raw = run(service._rpc('analysis_cumulative_evidence',
                    dict(p_user_id=user, p_id=saved['report_id'], p_node=node['node_ref'])))
                original, = service._project_evidence(user, raw)
                assert original['id'] == parent
