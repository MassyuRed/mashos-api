"""Rebuilding a map must not depend on which prompts fit in the next generation window."""
import asyncio
from uuid import UUID

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_CONTEXT = 'analysis_deep_insight_answer_context'
_RECORD_ID = str(UUID(int=899))
_RECORD = '私は会場の設営を断った'
_REASON = '時間が取れませんでした。'
_LIMIT = '二件までです。'
_LATER = ['猫を見かけた。', '紅茶を飲んだ。', '公園を歩いた。', '大根を買った。', '小説を読んだ。',
          '花を飾った。', '川を眺めた。', 'パンを焼いた。']


def _execute(db, sql, *params):
    result = db.query(sql, params)
    assert 'code' not in result, result
    return result['rows']


def _older_answers(db, monkeypatch, tier, *, more_records=True, more_questions=True):
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')

    def advance_history(db, call, answers):
        # Advance the fixture by 35 days without changing the source or its receipt.
        _execute(db, """update public.deep_insight_questions set issued_on=issued_on-35,
            issued_at=issued_at-interval '35 days', answered_at=answered_at-interval '35 days'
            where user_id=$1""", OWNER)
        if more_records:
            for i, text in enumerate(_LATER, 1):
                _execute(db, """insert into public.emotions values ($1,$2,
                    (now()-$3::int*interval '1 day') at time zone 'UTC',$4,'',array['生活'],array['平穏'],'[]')""",
                    str(UUID(int=i+901)), OWNER, i, text)
        if more_questions:
            _execute(db, """insert into public.deep_insight_questions
              (user_id,lane,theme,question_text,issued_on,issued_at,question_key,text_key)
              select $1,'theme','人間関係','誰と過ごしたいですか？ '||n,
                (now() at time zone 'Asia/Tokyo')::date-n,now()-n*interval '1 day','question-'||n,'text-'||n
              from generate_series(1,30) n""", OWNER)
        # The record lane is issued on Premium. Downgrade before generating
        # the map to check the already-saved answers remain available on Plus.
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        material = call('deep_insight_candidate_context')['material']
        assert (_RECORD_ID not in {r['id'] for r in material['records']}) == more_records
        assert set(answers).isdisjoint(q['id'] for q in material['prior']) == more_questions
        assert not short.verified_targets(OWNER, call('analysis_cumulative_source_snapshot'), material)

    return _save_deep_answers(
        db, monkeypatch, quote=_RECORD, record_age_days=36, record_target='そのとき、何が決め手になりましたか？',
        theme_name='日々の過ごし方', scene='short_day', theme_angle='boundary',
        theme_body='ゆとりを残すために、予定は一日にいくつまでにしますか？',
        answers_by_lane=[('records', _REASON), ('theme', _LIMIT)], before_map=advance_history)


@pytest.mark.parametrize('tier,records,questions', [
    ('plus', True, True), ('premium', True, True), ('plus', False, True), ('premium', True, False)])
def test_answer_evidence_survives_newer_inputs_and_questions(choice_sql_source, monkeypatch, tier, records, questions):
    db = choice_sql_source
    current, call, answers = _older_answers(db, monkeypatch, tier, more_records=records, more_questions=questions)
    for plan in (tier, 'plus' if tier == 'premium' else 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, plan)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['map_subscription_tier'] == plan and view['report_id'] == current['report_id']
        assert view['content_text'] == current['content_text']
        decision, limit = view['meta']['overview']['primary_structures']
        assert decision['scope'] == 'in_this_record' and limit['scope'] == 'self_report'
        assert decision['description'] == '会場の設営を断りました。決め手になったのは、時間が取れなかったことです。'
        assert limit['description'] == '一日に入れる予定の目安は「二件まで」です。'
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert nodes[edge['from_ref']]['explanation'] == _REASON
        assert nodes[edge['to_ref']]['explanation'] == _RECORD + '。'
        assert nodes[limit['node_refs'][0]]['explanation'] == _LIMIT
        remaining = answers.copy()
        for ref in nodes:
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            evidence, = maps._project_evidence(OWNER, raw)
            if 'deep_insight' in evidence:
                question, reply = remaining.pop(evidence['id'])
                assert evidence['deep_insight'] == dict(question_text=question, answer_text=reply)
                assert question not in view['content_text']
            else:
                assert evidence['id'] == _RECORD_ID
        assert not remaining


def test_history_context_is_limited_to_live_matching_owner_and_version(choice_sql_source, monkeypatch):
    db = choice_sql_source
    _, call, answers = _older_answers(db, monkeypatch, 'plus', more_records=False)
    question, theme = answers
    other = str(UUID(int=177))
    _execute(db, 'insert into auth.users values ($1)', other)
    _execute(db, "insert into public.profiles values ($1,'premium')", other)
    query = f'select public.{_CONTEXT}($1,$2) as value'
    empty = dict(prior=[], records=[])

    def resolve():
        return call(_CONTEXT, p_question_ids=[question])

    snapshot = call('analysis_cumulative_source_snapshot')
    context = resolve()
    assert set(short.verified_targets(OWNER, snapshot, context)) == {question}
    assert db.query(query, [other, [question]], 'service_role')['rows'] == [{'value': empty}]
    for role in ('anon', 'authenticated'):
        assert db.query(query, [OWNER, [question]], role)['code'] == '42501'
    assert call(_CONTEXT, p_question_ids=[theme]) == empty
    assert call(_CONTEXT, p_question_ids=[]) == empty
    assert call(_CONTEXT, p_question_ids=[question] * 41) == empty
    assert call(_CONTEXT, p_question_ids=[question] * 40) == context
    assert call('analysis_cumulative_source_snapshot')['guard'] == snapshot['guard']

    for sql, key in [
        ("update public.profiles set subscription_tier='free' where id=$1", OWNER),
        ('update public.emotions set is_secret=true where id=$1', _RECORD_ID),
        ("update public.emotions set memo_action='引き受けた。' where id=$1", _RECORD_ID),
        ("update public.emotions set emotions=array['喜び'] where id=$1", _RECORD_ID),
        ("update public.deep_insight_questions set grounding_receipt=jsonb_set(grounding_receipt,"
         "'{source_id}',to_jsonb('invalid'::text)) where id=$1", question),
        ("update public.deep_insight_questions set grounding_receipt=null where id=$1", question),
        ("update public.deep_insight_questions set answer_text=null,answered_at=null where id=$1", question),
        ("update public.deep_insight_questions set answered_at=now()+interval '1 hour' where id=$1", question),
        ("delete from public.deep_insight_questions where id=$1", question),
        ("delete from public.emotions where id=$1", _RECORD_ID),
    ]:
        _execute(db, 'begin')
        try:
            _execute(db, sql, key)
            assert resolve() == empty, sql
        finally:
            _execute(db, 'rollback')

    _execute(db, """insert into public.emlis_input_threads
      (id,user_id,original_emotion_id,revision,state,issued_count,source_snapshot,data)
      select gen_random_uuid(),user_id,id,1,'COMPLETED',0,public.emlis_parent_source(e),'{}'
      from public.emotions e where id=$1""", _RECORD_ID)
    assert resolve() == context
    for sql in [
        """update public.emlis_input_threads set data='{"body_state":"SAFETY"}'""",
        """update public.emlis_input_threads set data='{"failure_code":"separate_safety_owner_required"}'""",
        """update public.emlis_input_threads set source_snapshot='{}'""",
        """insert into public.emlis_thread_events(id,thread_id,seq,kind,round_index,question_id,payload)
           select gen_random_uuid(),id,1,'ANSWER',1,'answer','{}' from public.emlis_input_threads""",
        """insert into public.emlis_thread_events(id,thread_id,seq,kind,round_index,payload)
           select gen_random_uuid(),id,1,'OPERATION',0,'{"stage":"INTERPRETATION_CORRECTION"}'
           from public.emlis_input_threads""",
    ]:
        _execute(db, 'begin')
        try:
            _execute(db, sql)
            assert resolve() == empty, sql
        finally:
            _execute(db, 'rollback')
    assert resolve() == context


def test_new_reader_can_use_an_older_database_without_guessing_a_reason(choice_sql_source, monkeypatch):
    db = choice_sql_source

    def remove_context(db, call, answers):
        prior = call('deep_insight_candidate_context')['material']
        original = call('analysis_cumulative_source_snapshot')
        assert short.verified_targets(OWNER, original, prior)
        _execute(db, 'drop function public.analysis_deep_insight_answer_context(uuid,uuid[])')
        assert call('deep_insight_candidate_context')['material'] == prior
        assert call('analysis_cumulative_source_snapshot')['guard'] == original['guard']

    view, _, _ = _save_deep_answers(
        db, monkeypatch, quote=_RECORD, record_target='そのとき、何が決め手になりましたか？',
        theme_name='日々の過ごし方', scene='short_day', theme_angle='boundary',
        theme_body='ゆとりを残すために、予定は一日にいくつまでにしますか？',
        answers_by_lane=[('records', _REASON), ('theme', _LIMIT)], before_map=remove_context)
    limit, = view['meta']['overview']['primary_structures']
    assert limit['scope'] == 'self_report' and '二件まで' in limit['description']
    assert not view['meta']['edges'] and '設営' not in view['content_text']


def test_request_only_eligible_answer_ids_in_bounded_queries(monkeypatch):
    calls = []

    async def rpc(name, args):
        assert name == _CONTEXT and args['p_user_id'] == OWNER
        calls.append(args['p_question_ids'])
        return dict(prior=[], records=[])

    monkeypatch.setattr(maps, '_rpc', rpc)

    def entry(number, owner=OWNER, lane='records', text=_REASON):
        return dict(deep_insight=dict(user_id=owner, lane=lane), original=dict(id=str(UUID(int=number)), memo=text))

    rows = [entry(i) for i in range(1, 83)]
    snapshot = dict(tier='plus', members=rows + [entry(111, 'other'), entry(112, lane='theme'),
                                                entry(113, text='そうかもしれません。')])
    assert asyncio.run(maps._answer_decisions(OWNER, snapshot)) == {}
    assert [len(batch) for batch in calls] == [40, 40, 2]
    assert [qid for batch in calls for qid in batch] == [r['original']['id'] for r in rows]
    calls.clear()
    assert asyncio.run(maps._answer_decisions(OWNER, dict(snapshot, tier='free'))) == {}
    assert not calls


@pytest.mark.parametrize('answer,mode,accepted', [
    ('時間が取れませんでした。', 'PERSON_WISH', True),
    ('先約があったからです。', 'PERSON_WISH', True),
    ('一度やってみたかった。', 'PERSON_WISH', False),
    ('時間が取れませんでした。', 'DECIDED_PLAN', False),
    ('時間が取れませんでした。', None, False),
    ('時間が取れなかったかもしれません。', 'PERSON_WISH', False),
])
def test_a_wish_label_can_only_be_resolved_by_the_complete_past_fact_and_recorded_choice(answer, mode, accepted):
    question = f'「{_RECORD}」と書いていましたが、断る決め手になったのは何でしたか？'
    material = dict(records=[dict(record=1), dict(record=2, deep_insight_question=question,
                    decision_source=dict(field=1, start=0, end=len(_RECORD)))],
                    fields=[dict(field=1, record=1, source_role='ORIGINAL_INPUT', text=_RECORD + '。'),
                            dict(field=2, record=2, source_role='USER_DEEP_INSIGHT_ANSWER', text=answer)])
    origins = {1: [('RECORDED', _RECORD)], 2: [(mode, answer.removesuffix('。'))]}
    assert bool(list(short.structures(material, origins, set()))) == accepted
    for changed in [{1: [('PERSON_WISH', _RECORD)]}, {2: [(mode, answer[:4])]}, {2: [(mode, answer)] * 2}]:
        assert not list(short.structures(material, origins | changed, set()))
