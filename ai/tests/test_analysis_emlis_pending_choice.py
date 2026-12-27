"""Saved answers distinguish a worry, a wish, a shared value and a decision."""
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
from cocolon_meaning_experience_engine.cores.analysis.answered_replies import answered_structures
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


def _model(prepared):
    def provider(request):
        body = json.loads(request.content)
        _, phase, reply = bind_reply(body['messages'])
        if phase == 'PLAN':
            fields = json.loads(prepared.material_json)['fields']
            selected = [[[(f['field'], text) for text in core._semantic_qualification_spans(f['text'])]] for f in fields]
            reply['nodes'] = packet(prepared, selected)['nodes']
        elif phase == 'NODES':
            memo = json.loads(prepared.material_json)['fields'][0]['text']
            if memo.startswith('駅まで'):
                reply['nodes']['n1']['units']['u1']['unknowns'] = [dict(source_field=1, source_quote=memo)]
            # A wish remains a wish when read alongside a recorded action.
            if 'n4' in reply['nodes']:
                reply['nodes']['n4']['units']['u1']['source_mode'] = 'PERSON_WISH'
        else:
            candidates = json.loads(body['messages'][1]['content']).get('qualification_candidates', {})
            reply['qualification_review'] = {key: dict(status='OPEN', source_quote=part['source_quote'])
                                             for key, part in candidates.items()}
            reply['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=500),
            choices=[dict(finish_reason='stop', message=dict(role='assistant', content=json.dumps(reply, ensure_ascii=False)))]))

    return model.SelfHostedSemanticAnalysisModelSource(endpoint='https://test.invalid/chat/completions',
        model=model.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        transport=httpx.MockTransport(provider), semantic_prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)


def test_saved_wishes_and_priorities_do_not_decide_the_occasion(choice_sql_source, monkeypatch):
    db = choice_sql_source
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    for memo, action, words, concern, wish, priority in (
        ('今夜は自炊するか外食するか迷っている。', '冷蔵庫の中を確認した。',
         ['帰宅時間が気になります。', '家でゆっくり食べたいです。', '休む時間を大切にしたいです。'],
         '帰宅時間が気に', '家でゆっくり食べたい', '休む時間を大切にしたい'),
        ('駅まで歩くかバスに乗るか迷っている。', '時刻表を見た。',
         ['雨が心配です。', '時間に余裕を持って着きたいです。', '時間に間に合うことです。'],
         '雨が心配', '時間に余裕を持って着きたい', '時間に間に合うこと'),
        ('靴を買うか迷っています。', '値段を調べた。',
         ['値段。', '毎日履きたいです。'], '値段が気に', '毎日履きたい', ''),
        ('前回も今回も上司から資料の作成を頼まれた。', '前回は引き受けた。今回は断った。',
         ['締め切りが近かったからです。', '自分の仕事を優先したかったです。', '無理をしないことです。'],
         '締め切りが近かった', '自分の仕事を優先したかった', '無理をしないこと'),
    ):
        repeated = memo.startswith('前回')
        with contextmanager(natural_questions.__wrapped__)(db, monkeypatch) as make:
            user, parent = _input(make, db, 'premium', memo, action, ['仕事' if repeated else '生活'], '不安', 'medium')
            owner = _replay(monkeypatch, '何を優先するか、すでに決めたのですね。', [])
            dto = run(owner.start(user, parent))
            for index, text in enumerate(words):
                if index:
                    dto = run(cont(owner, user, dto, f'continue-{index}'))
                dto = run(answer(owner, user, dto, text, f'answer-{index}'))
                assert dto['answer_assessment'] == 'RESOLVED'
            if dto['can_continue']:
                dto = run(owner.action(user, dto['thread_id'], action='stop', expected_revision=dto['revision'],
                                       idempotency_key='stop'))
            assert dto['state'] == 'COMPLETED' and dto == run(owner.get(user, parent))
            prepared = maps.prepare_semantic_map(user, sql_snapshot(db, user),
                prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
            member, = prepared.request.members
            control = member.supplements[0].received_answer_control
            assert all(q.prompt_private not in prepared.material_json for q in control.questions)
            wrong = replace(control, questions=(*control.questions[:-1], replace(control.questions[-1],
                prompt_private='実際にはどちらにしましたか？')))
            altered = replace(member, supplements=tuple(replace(s, received_answer_control=wrong) for s in member.supplements))
            with pytest.raises(AnalysisSourceError, match='analysis_supplement_binding_invalid'):
                freeze_analysis_sources(replace(prepared.request, members=(altered,)))
            material = json.loads(prepared.material_json)
            nodes = [dict(node_id=f"n{f['field']}", perspective='SELF', units=[dict(source_mode='RECORDED',
                          unknowns=[], evidence=[dict(field=f['field'], quote=f['text'])])]) for f in material['fields']]
            assert len(list(answered_structures(prepared, material, nodes, set()))) == 1
            assert not list(answered_structures(prepared, material, nodes[:-1], set()))
            nodes[-1]['units'][0]['unknowns'] = [dict(source_field=len(nodes), source_quote=words[-1])]
            assert not list(answered_structures(prepared, material, nodes, set()))
            nodes[-1]['units'][0]['unknowns'] = []
            nodes[-1]['perspective'] = 'OBSERVED_INTERACTION'
            assert not list(answered_structures(prepared, material, nodes, set()))
            initial = run(service.ensure_map(user, model_source=_model(prepared), paid_only=True))
            assert initial['report_id']
            views = []
            for tier in ('plus', 'premium', 'plus'):
                assert 'code' not in db.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
                saved = service.map_response_for_renderer(run(service.ensure_map(user, ensure=False)), 'semantic.v3')
                assert saved['report_id'] == initial['report_id']
                node, = saved['meta']['nodes']
                body = saved['content_text']
                assert concern in body and not saved['meta']['edges']
                if repeated:
                    assert '今回断ったのは' in body
                else:
                    assert wish in body and '未定' in node['title'] and node['node_kind'] == 'STATE_CONTEXT'
                    assert '決めました' not in body
                if tier == 'premium':
                    assert wish in body and wish in node['explanation']
                    if priority:
                        assert priority in body and priority in ''.join(node['context'])
                    if repeated:
                        assert 'どちらのときも大切にしていた' in body
                elif priority:
                    assert priority not in body
                raw = run(service._rpc('analysis_cumulative_evidence',
                    dict(p_user_id=user, p_id=saved['report_id'], p_node=node['node_ref'])))
                original, = service._project_evidence(user, raw)
                assert original['id'] == parent
                views.append((body, node))
            assert views[0] == views[-1]

@pytest.mark.parametrize('memo,reply,subject,concern', [
    ('今夜は外食するか自炊するか迷う。', '食費です。', '外食するか、自炊するか', '食費が気になっています'),
    ('帰りはバスで帰るか歩くか悩んでる。', '雨が心配です。', 'バスで帰るか、歩くか', '雨が心配です'),
    ('自転車を買おうか迷っている。', '予算です。', '自転車を買うかどうか', '予算が気になっています'),
])
def test_one_answer_can_explain_an_open_choice_without_an_action(
        choice_sql_source, monkeypatch, memo, reply, subject, concern):
    db = choice_sql_source
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    with contextmanager(natural_questions.__wrapped__)(db, monkeypatch) as make:
        user, parent = _input(make, db, 'plus', memo, '', ['生活'], '不安', 'medium')
        owner = _replay(monkeypatch, 'すでに決めましたね。', [])
        first = run(owner.start(user, parent))
        assert subject in first['pending_question']['text']
        result = run(answer(owner, user, first, reply, 'answer'))
        assert result['state'] == 'COMPLETED' and result['issued_count'] == 1
        prepared = maps.prepare_semantic_map(user, sql_snapshot(db, user),
            prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
        material = json.loads(prepared.material_json)
        assert [f['text'] for f in material['fields']] == [memo, reply]
        nodes = [dict(node_id=f"n{f['field']}", perspective='SELF', units=[dict(source_mode='RECORDED',
                      unknowns=[], evidence=[dict(field=f['field'], quote=f['text'])])]) for f in material['fields']]
        assert len(list(answered_structures(prepared, material, nodes, set()))) == 1
        for partial in (nodes[:1], nodes[1:]):
            assert not list(answered_structures(prepared, material, partial, set()))
        saved = run(service.ensure_map(user, model_source=_model(prepared), paid_only=True))
        assert saved['report_id']
        for tier in ('plus', 'premium', 'plus'):
            db.query('update public.profiles set subscription_tier=$2 where id=$1', [user, tier])
            view = service.map_response_for_renderer(run(service.ensure_map(user, ensure=False)), 'semantic.v3')
            assert view['report_id'] == saved['report_id']
            node, = view['meta']['nodes']
            assert node['node_kind'] == 'STATE_CONTEXT' and '未定' in node['title']
            assert subject in view['content_text'] and concern in view['content_text']
            assert concern in node['explanation'] and not view['meta']['edges']
            assert '決めました' not in view['content_text']
            evidence = run(service._rpc('analysis_cumulative_evidence',
                dict(p_user_id=user, p_id=saved['report_id'], p_node=node['node_ref'])))
            original, = service._project_evidence(user, evidence)
            assert original['id'] == parent
