"""A reply, a thought about replying, and attending are different evidence."""
import asyncio
import json
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest

import health_consent_guard as guard
import analysis_cumulative_service as maps
import analysis_model_source as model
from analysis_plan_source_choices import restore_view
from api_deep_insight import HistoryQuestion
from cocolon_meaning_experience_engine.cores.analysis import semantic_admission
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_CLARIFIED_FORMS, THEME_SCENES, THEME_SCENE_WORDING, _PREVIOUS_CONDITIONAL_BODIES,
)
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_interpretation_correction_sources import sql_script
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source  # noqa: PLC0414
from test_analysis_v24_direct_capacity_recovery import bind_reply
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run


def _save_deep_answers(db, monkeypatch, *, quote, scene, theme_body, answers_by_lane,
                       record_target='最終的に断る決め手', record_text=None, record_action='', record_field='thought',
                       theme_name='人間関係', theme_angle='priority', record_ask='引用した内容の理由',
                       record_age_days=1, before_map=None):
    assert 'code' not in db.query('alter table public.emotions add column is_secret boolean not null default false')
    for migration in ('20261121185000_deep_insight_theme_cooldown.sql',
                      '20261121190000_deep_insight_theme_candidate_context.sql',
                      '20261221093000_analysis_deep_insight_answer_context.sql'):
        sql_script(db, migration)
    assert 'code' not in db.query('insert into auth.users values ($1)', [OWNER])
    assert 'code' not in db.query("insert into public.profiles values ($1,'premium')", [OWNER])
    assert 'code' not in db.query("""insert into public.emotions values
        ($1,$2,(now()-$5::int*interval '1 day') at time zone 'UTC',$3,$4,array['生活'],array['平穏'],'[]')""",
        [str(UUID(int=899)), OWNER, record_text if record_text is not None else quote + '。', record_action, record_age_days])

    def call(name, **payload):
        return asyncio.run(maps._rpc(name, dict(p_user_id=OWNER, **payload)))

    day = call('deep_insight_state')['day']
    answers = {}
    for lane, answer in answers_by_lane:
        if lane == 'theme':
            theme = theme_name
            context = call('deep_insight_theme_candidate_context', p_theme=theme)
            result, _ = theme_run(theme, theme_body,
                                  questions=context['material']['questions'],
                                  choose_theme=select_theme_angle(scene, theme_angle))
        else:
            theme = None
            context = call('deep_insight_candidate_context')
            result, _ = run(context['material'], ask(source='r1.' + record_field, quote=quote,
                                                     ask=record_ask), 'そうしたのはなぜですか？')
            assert record_target in result.candidate.text
        candidate = result.candidate
        issued = call('deep_insight_issue_grounded', p_day=day, p_lane=lane, p_theme=theme,
                      p_question_text=candidate.text, p_question_key=candidate.question_key,
                      p_text_key=candidate.text_key, p_material_guard=context['guard'],
                      p_grounding_receipt=candidate.receipt)
        assert issued['status'] == 'issued'
        qid = issued['question']['id']
        saved = call('deep_insight_answer', p_question_id=qid, p_answer_text=answer)
        assert saved['question']['answer_text'] == answer
        answers[qid] = (candidate.text, answer)

    if before_map:
        before_map(db, call, answers)

    def author(request):
        body = json.loads(request.content)
        _, phase, packet = bind_reply(body['messages'])
        if phase == 'PLAN':
            # With several sentences the model sees individual source choices.
            # Retain source order, one field and at most four references per unit.
            _, choices, _ = restore_view(json.loads(body['messages'][1]['content']))
            for node in packet['nodes']:
                unit, = node['units']
                root, = unit['evidence']
                field = root['field']
                parts = {part: key for (owner, key), part in choices.items() if owner == field}
                # A newline is not an allowed quote character. Select the
                # two original lines separately, in their original order.
                paired_lines = len(parts) == 2 and '\n'.join(parts) == root['quote']
                if paired_lines or (len(parts) >= 3 and (''.join(parts) == root['quote'] or root['quote'].count('訂正') >= 2)):
                    refs = [dict(field=field, quote=key) for key in parts.values()]
                    node['units'] = [dict(evidence=refs[i:i+4]) for i in range(0, len(refs), 4)]
            if record_action:
                # A record with both fields has one PLAN owner. Keep the
                # second field as its own unit and both answers independent.
                nodes = packet['nodes']
                nodes[0]['units'].extend(nodes.pop(1)['units'])
                for index, node in enumerate(nodes, 1):
                    node['node_id'] = f'n{index}'
        if phase == 'RELATIONS':
            packet['primary_structures'] = []
        return httpx.Response(200, json=dict(model=body['model'], usage=dict(completion_tokens=100),
            choices=[dict(finish_reason='stop', message=dict(role='assistant',
                content=json.dumps(packet, ensure_ascii=False)))]))

    provider = model.SelfHostedSemanticAnalysisModelSource(endpoint='https://isolated.invalid/chat/completions',
        model=model.SEMANTIC_OCCURRENCE_V24_9B_MODEL, api_key='synthetic-only',
        transport=httpx.MockTransport(author), semantic_prompt_version=semantic_admission.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE)
    monkeypatch.setenv('COCOLON_ANALYSIS_PLAN_READ_ROLLOUT', 'free_plus.v1')
    monkeypatch.setenv('COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT', 'grounded.v1')
    monkeypatch.setattr('fcm_push_queue.enqueue_single_user_push_notification', AsyncMock())
    async def receipt(name, payload, **kwargs):
        assert name == 'emlis_server_health_consent' and payload == {'p_user_id': OWNER}
        return httpx.Response(200, json=dict(version='test-only', revision=1, granted=True))

    with monkeypatch.context() as scoped:
        scoped.setattr(guard, 'sb_post_rpc', receipt)
        owner = guard.bind_owner(OWNER, 'test-only', 1)
        try:
            generated = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, model_source=provider)), 'semantic.v3')
        finally:
            guard.reset_owner(owner)
    current = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert current['report_id'] == generated['report_id'] and current['report_id']
    assert current['content_text'] == generated['content_text'] and current['meta'] == generated['meta']
    return current, call, answers


def test_two_saved_answers_keep_the_first_and_last_reply_in_the_map(choice_sql_source, monkeypatch):
    current, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote='行くと返事したが、結局断った',
        scene='invitation', theme_body='行くかどうかの決め手になるのは、どんなことですか？',
        answers_by_lane=[
            ('theme', '友人から映画に誘われた。いったん断ったけど、予定が空いたし、久しぶりに会いたかったので、行くと答えた。'),
            ('records', '友人から映画に誘われた。行くと返事したが、仕事が入ったし、翌朝も早かったので、断った。'),
        ])
    axis, = current['meta']['overview']['primary_structures']
    assert len(current['meta']['edges']) == 1
    assert 'いったん断りました' in axis['description'] and '行くと答えた理由' in axis['description']
    assert 'いったん行くと返事しました' in axis['description'] and '断った理由' in axis['description']
    assert '行きました' not in axis['description'] and '参加しました' not in axis['description']
    nodes = {n['node_ref']: n for n in current['meta']['nodes']}
    assert {n['title'] for n in nodes.values()} == {'行くと答えた', '断った'}
    for ref in axis['node_refs']:
        # Plan-specific public graphs intentionally hide the underlying IDs.
        raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
        item, = maps._project_evidence(OWNER, raw)
        question, answer = answers.pop(item['id'])
        assert item['deep_insight'] == dict(question_text=question, answer_text=answer)
        assert nodes[ref]['explanation'] == answer
        assert question not in current['content_text']
    assert not answers


@pytest.mark.parametrize('position', [
    ("人間関係", "favors", "cue"),
    ("人間関係", "asking_help", "boundary"),
    ("自分の価値観", "giving_credit", "priority"),
    ("自分の価値観", "anonymous", "cue"),
    ("仕事・学び", "transfer", "priority"),
    ("仕事・学び", "audience", "outcome"),
    ("日々の過ごし方", "short_day", "cue"),
    ("日々の過ごし方", "space", "boundary"),
    ("これからのこと", "together", "boundary"),
    ("これからのこと", "trial", "priority"),
    ("人間関係", "favors", "outcome"),
    ("人間関係", "advice", "cue"),
    ("自分の価値観", "ownership", "cue"),
    ("自分の価値観", "unpopular_choice", "cue"),
    ("仕事・学び", "stuck", "priority"),
    ("仕事・学び", "review", "cue"),
    ("日々の過ごし方", "between_tasks", "boundary"),
    ("日々の過ごし方", "sleep", "first_action"),
    ("日々の過ごし方", "sleep", "boundary"),
    ("日々の過ごし方", "screen", "priority"),
    ("これからのこと", "support", "first_action"),
    ("これからのこと", "new_role", "boundary"),
])
def test_edited_theme_uses_the_reviewed_body_for_a_new_question_and_exact_reread(position):
    theme, scene, angle = position
    prior = _PREVIOUS_CONDITIONAL_BODIES[position]
    edited = THEME_CLARIFIED_FORMS[position]
    result, calls = theme_run(theme, prior, choose_theme=select_theme_angle(scene, angle))
    lead = THEME_SCENE_WORDING.get(position, THEME_SCENES[theme][scene]) + '、'
    assert result.candidate.text == lead + edited
    assert calls[-1][1]['body'] == edited and calls[-1][1]['answer_kind'] == angle
    for prefix, displayed in [(lead, lead + edited), ('先月は' + lead, '先月は' + lead + prior)]:
        item = HistoryQuestion(id=UUID(int=34), lane='theme', theme=theme, question_text=prefix + prior,
                               issued_on='2026-12-01', answered_at='2026-12-01T16:00:00+09:00',
                               answer_text='そのときの状況によります。')
        assert item.model_dump()['question_text'] == displayed
        assert item.question_text == prefix + prior
        assert item.model_dump()['answer_text'] == item.answer_text


@pytest.mark.parametrize('text,target', [
    ('映画の誘いをいったん断った', 'いったん断ったのは、どんな理由からですか？'),
    ('一度断ったけれど、後から考えが変わった', '考えが変わったきっかけは何でしたか？'),
    ('断るつもりでしたが、気持ちが変わりました', '気持ちが変わったきっかけは何でしたか？'),
    ('一度断ったけれど、あとから引き受けた', '最終的に引き受ける決め手になったのは何でしたか？'),
    ('最初は断るつもりでしたが、引き受けました', '最終的に引き受ける決め手になったのは何でしたか？'),
    ('最初は断ろうと思ったけど、引き受けた', '最終的に引き受ける決め手になったのは何でしたか？'),
    ('休日出勤を一度引き受けたものの、結局断った', '最終的に断る決め手になったのは何でしたか？'),
    ('行くつもりだったけど、返事を保留した', 'そのあと、返事を保留したのはどんな理由からですか？'),
    ('最初は断ったけれど、やっぱり誘いに応じた', '最終的に誘いに応じる決め手は何でしたか？'),
    ('一度は断ったけど、行くと伝えた', 'そのあと、行くと伝えたのはどんな理由からですか？'),
    ('参加すると答えたが、あとで参加しないと答えた', 'そのあと、参加しないと答えたのはどんな理由からですか？'),
    ('返事を保留したが、行かないと返事をした', 'そのあと、行かないと返事をしたのはどんな理由からですか？'),
])
def test_complete_reply_asks_only_about_the_last_documented_step(text, target):
    result, calls = run(material(source('予定を確認した。', action=text + '。')),
                        ask(source='r1.action', quote=text), 'そうしたのはなぜですか？')
    assert result.candidate.text == f'「{text}」と書いていましたが、{target}'
    assert calls[-1][1]['body'] == target
    assert calls[-1][1]['citation'] == text


@pytest.mark.parametrize('text,quote', [
    ('後輩は一度断ったけれど、あとから引き受けた', '後輩は一度断ったけれど、あとから引き受けた'),
    ('昨日、同僚が一度引き受けたけど、断った', '昨日、同僚が一度引き受けたけど、断った'),
    ('一度断ったが、後で友人が引き受けた', '一度断ったが、後で友人が引き受けた'),
    ('最初は引き受けたけれど、断ったと聞いた', '最初は引き受けたけれど、断った'),
    ('最初は断るつもりだったが、あとで引き受けた。時間に余裕があったからです', 'あとで引き受けた'),
    ('いったん断ったけれど、行くと伝えた。予定が空いたからです', 'いったん断ったけれど、行くと伝えた'),
    ('最初は行くつもりだったが、断った。仕事が入ったから', '最初は行くつもりだったが、断った'),
    ('最初は行こうと思ったが、断った。体調を崩したから', '最初は行こうと思ったが、断った'),
    ('一度は引き受けたけど、急用ができて断った', '一度は引き受けたけど、急用ができて断った'),
    ('いったん断ったけど、時間ができて引き受けた', 'いったん断ったけど、時間ができて引き受けた'),
    ('一度は断ったけど、時間ができたから引き受けた', '一度は断ったけど、時間ができたから引き受けた'),
    ('行くと返事したが、仕事が入ったので断った', '行くと返事したが、仕事が入ったので断った'),
])
def test_do_not_infer_a_personal_choice_from_a_report_or_reask_a_given_reason(text, quote):
    result, calls = run(material(source(text + '。')), ask(quote=quote), 'そうしたのはなぜですか？')
    assert not result.candidate and len(calls) == 1


def test_a_clipped_final_choice_restores_the_full_quote_before_independent_reading():
    text = 'いったん断ったけど、あとで引き受けた'
    result, calls = run(material(source(text + '。')), ask(quote='あとで引き受けた'), 'そうしたのはなぜですか？')
    assert calls[1][1]['quote'] == text
    assert result.candidate.text == f'「{text}」と書いていましたが、最終的に引き受ける決め手になったのは何でしたか？'
    rejected, _ = run(material(source(text + '。')), ask(quote=text), 'そうしたのはなぜですか？',
                      reading={'verdict': 'reject', 'reason': 'already_answered'})
    assert rejected.candidate is None


def test_two_answered_questions_preserve_a_second_change_of_reply_across_plans(choice_sql_source, monkeypatch):
    db = choice_sql_source
    premium, call, answers = _save_deep_answers(
        db, monkeypatch, quote='いったん断ったけど、引き受けたものの、最後は断った',
        scene='favors', theme_body='引き受けるかどうか、何を一番重視して決めますか？',
        answers_by_lane=[
            ('theme', '同僚から受付を頼まれた。時間があったので、引き受けた。'),
            ('records', '同僚から受付を頼まれた。いったん断ったけど、予定が空いたので引き受けた。でも、急用が入ったので断った。'),
        ])
    assert 'code' not in db.query("update public.profiles set subscription_tier='plus' where id=$1", [OWNER])
    plus = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert plus['report_id'] == premium['report_id']
    for tier, current in [('plus', plus), ('premium', premium)]:
        assert current['map_subscription_tier'] == tier
        axis, = current['meta']['overview']['primary_structures']
        edge, = current['meta']['edges']
        assert edge['relation_kind'] == 'CONTEXT_CONTRAST'
        for text in (axis['description'], current['content_text'], edge['explanation']):
            assert text.index('時間があった') < text.index('予定が空いた') < text.index('急用が入った')
        nodes = {n['node_ref']: n for n in current['meta']['nodes']}
        assert len(nodes) == len(answers) == 2 and set(axis['node_refs']) == set(nodes)
        remaining = answers.copy()
        for ref, node in nodes.items():
            raw = call('analysis_cumulative_evidence', p_id=current['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            question, answer = remaining.pop(item['id'])
            assert item['deep_insight'] == dict(question_text=question, answer_text=answer)
            assert node['explanation'] == answer and question not in current['content_text']
            if '急用' in answer:
                assert node['title'] == '断ったあと、引き受けたが、最後は断った'
                reason = '急用が入った'
            else:
                assert node['title'] == '引き受けた'
                reason = '時間があった'
            assert node['context'] == (['選んだ理由', reason] if tier == 'premium' else [])
        assert not remaining


@pytest.mark.parametrize('record,clip,verb', [
    ('一度引き受けたが、返事を保留したけど、結局断った', '結局断った', '断る'),
    ('最初は断ったが、引き受けた後で、最終的に断った', '最終的に断った', '断る'),
    ('返事を保留したが、いったん断ったものの、最後は引き受けた', '引き受けた', '引き受ける'),
])
def test_only_the_final_choice_is_queried_after_a_second_change_of_reply(record, clip, verb):
    rows = material(source(record + '。'))
    result, calls = run(rows, ask(quote=clip), 'そうしたのはなぜですか？')
    assert calls[1][1]['quote'] == calls[-1][1]['citation'] == record
    assert result.candidate.text == f'「{record}」と書いていましたが、最終的に{verb}決め手になったのは何でしたか？'
    rejected, _ = run(rows, ask(quote=clip), 'そうしたのはなぜですか？',
                      reading={'verdict': 'reject', 'reason': 'already_answered'})
    assert not rejected.candidate


@pytest.mark.parametrize('clip', ['でも、最終的に断った', '最終的に断った'])
def test_an_explicit_later_reply_uses_only_its_own_ledger_span(clip):
    rows = material(source('いったん断ったが、引き受けた。でも、最終的に断った。'))
    result, calls = run(rows, ask(quote=clip), 'そうしたのはなぜですか？')
    assert calls[1][1]['quote'] == calls[-1][1]['citation'] == '最終的に断った'
    assert result.candidate.text == '「最終的に断った」と書いていましたが、断る決め手になったのは何でしたか？'


@pytest.mark.parametrize('record,clip', [
    ('いったん断ったが、引き受けたものの、最後は断った。', 'いったん断った'),
    ('いったん断ったが、引き受けたものの、最後は断った。', 'いったん断ったが、引き受けた'),
    ('いったん断ったが、引き受けたものの、最後は断った。', '断った'),
    ('いったん断ったが、引き受けた。でも、最終的に断った。', '引き受けた'),
    ('いったん断ったが、引き受けた。でも、急用が入ったので断った。', 'いったん断ったが、引き受けた'),
    ('いったん断ったが、引き受けた。でも、最終的に断った。仕事が入ったからです。', '最終的に断った'),
    ('一度引き受けたが、返事を保留したけど、結局断った。予定が入ったからです。', '結局断った'),
    ('先輩はいったん断ったが、引き受けた。でも、最終的に断った。', '最終的に断った'),
    ('先輩はいったん断ったが、引き受けたものの、最後は断った。', '最後は断った'),
    ('いったん断ったが、引き受けたものの、最後は断ったと聞いた。', '最後は断った'),
    ('いったん断ったが、引き受けたものの、最後は断ったわけではない。', '最後は断った'),
])
def test_do_not_ask_about_a_superseded_ambiguous_or_explained_answer(record, clip):
    result, _ = run(material(source(record)), ask(quote=clip), 'そうしたのはなぜですか？')
    assert not result.candidate
