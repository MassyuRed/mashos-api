"""Separate responses about the same role on two different occasions."""
import asyncio
from uuid import UUID

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_DISPLAY_WORDING_CORRECTIONS, THEME_SCENES, THEME_TARGET_FORMS, _PREVIOUS_CONDITIONAL_BODIES,
)
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_FIRST = "私は友人から撮影と司会を頼まれた。撮影は引き受けた。司会は断った。"
_SECOND = "私は友人から会計と司会を頼まれた。会計は引き受けた。司会は断った。"
_PREVIOUS = '練習する時間がありませんでした。'
_LATER = '経験がありませんでした。'
_VALUE = '先に約束した方です。'
_CHOICE = 'どちらを優先するか、何を大切にして決めますか？'


def _same_role(db, monkeypatch, *, previous_edition=False):
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')

    def second_request(db, call, answers):
        if previous_edition:
            from cocolon_meaning_experience_engine.deep_insight_question import _normal, _text_key
            old = '友人から撮影と司会を頼まれたとき、司会を断る決め手になったのは何でしたか？'
            _execute(db, """update public.deep_insight_questions set question_text=$1, text_key=$2
                         where user_id=$3 and lane='records'""", old, _text_key(_normal(old)), OWNER)
            qid, = [qid for qid, (_, a) in answers.items() if a == _PREVIOUS]
            answers[qid] = (old, _PREVIOUS)
        _execute(db, """update public.deep_insight_questions set issued_on=issued_on-8,
                    issued_at=issued_at-interval '8 days', answered_at=answered_at-interval '8 days'
                    where user_id=$1""", OWNER)
        _execute(db, """insert into public.emotions values ($1,$2,
                     (now()-interval '2 days') at time zone 'UTC',$3,'',array['生活'],array['平穏'],'[]')""",
                 str(UUID(int=929)), OWNER, _FIRST if previous_edition else _SECOND)
        context = call('deep_insight_candidate_context')
        result, _ = run(context['material'], ask(quote='司会は断った'), 'そうしたのはなぜですか？')
        candidate = result.candidate
        assert candidate, result
        issued = call('deep_insight_issue_grounded', p_day=call('deep_insight_state')['day'],
                      p_lane='records', p_theme=None, p_question_text=candidate.text,
                      p_question_key=candidate.question_key, p_text_key=candidate.text_key,
                      p_material_guard=context['guard'], p_grounding_receipt=candidate.receipt)
        assert issued['status'] == 'issued'
        qid = issued['question']['id']
        saved = call('deep_insight_answer', p_question_id=qid, p_answer_text=_LATER)
        assert saved['question']['answer_text'] == _LATER
        answers[qid] = (candidate.text, _LATER)
        _execute(db, "update public.profiles set subscription_tier='plus' where id=$1", OWNER)

    return _save_deep_answers(
        db, monkeypatch, quote='司会は断った', record_text=_FIRST, record_age_days=10,
        record_target='断', theme_name='自分の価値観', scene='competing_commitments', theme_angle='priority',
        theme_body=_CHOICE, answers_by_lane=[('records', _PREVIOUS), ('theme', _VALUE)],
        before_map=second_request)


def test_the_same_decision_has_distinct_reasons_and_an_independent_personal_priority(choice_sql_source, monkeypatch):
    plus, call, answers = _same_role(choice_sql_source, monkeypatch)
    assert set(answers.values()) == {
        ('友人から撮影と司会を頼まれたとき、司会を断ったのはなぜですか？', _PREVIOUS),
        ('友人から会計と司会を頼まれたとき、司会を断ったのはなぜですか？', _LATER),
        ('自分の大切な予定が二つ重なったとき、' + _CHOICE, _VALUE),
    }
    expected = {
        _PREVIOUS: (_FIRST, '撮影', '練習する時間がなかった'),
        _LATER: (_SECOND, '会計', '経験がなかった'),
    }
    for tier in ('plus', 'premium', 'free', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == plus['report_id'] and view['map_subscription_tier'] == tier
        if tier == 'free':
            assert len(view['meta']['edges']) == 1
            assert not any(phrase in view['content_text'] for phrase in ('練習する時間', '経験が', '先に約束'))
            continue
        assert view['content_text'] == plus['content_text']
        nodes = {node['node_ref']: node for node in view['meta']['nodes']}
        assert len(nodes) == 5
        links = {nodes[edge['from_ref']]['explanation']: (nodes[edge['to_ref']], edge['explanation'])
                 for edge in view['meta']['edges']}
        assert links.keys() == expected.keys()
        for answer, (record, companion, reason) in expected.items():
            destination, text = links[answer]
            assert destination['explanation'] == record
            assert destination['title'] == f'{companion}と一緒に頼まれた司会を断った'
            assert text == f'{companion}は引き受けましたが、司会は断りました。司会を断ったのは、{reason}からです。'
            assert text in view['content_text']
        axes = view['meta']['overview']['primary_structures']
        assert len({row['title'] for row in axes}) == 3
        priority, = [row for row in axes if row['scope'] == 'self_report']
        assert priority['description'] == '優先したい予定は「先に約束した方」です。'
        ref, = priority['node_refs']
        assert nodes[ref]['explanation'] == _VALUE
        remaining = answers.copy()
        for node in nodes.values():
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node['node_ref'])
            item, = maps._project_evidence(OWNER, raw)
            if 'deep_insight' in item:
                q, a = remaining.pop(item['id'])
                assert item['deep_insight'] == dict(question_text=q, answer_text=a)
                saved = call('deep_insight_question_by_id', p_question_id=item['id'])
                saved = saved.get('question', saved)
                assert (saved['question_text'], saved['answer_text']) == (q, a)
        assert not remaining


@pytest.mark.parametrize('text,role', [(_FIRST, '撮影'), (_SECOND, '会計')])
@pytest.mark.parametrize('target,decision,verb', [('司会', '断った', '断る'), ('other', '引き受けた', '引き受ける')])
def test_a_question_targets_just_one_of_two_different_replies(text, role, target, decision, verb):
    if target == 'other':
        target = role
    clip = f'{target}は{decision}'
    result, calls = run(material(source(text)), ask(quote=clip), 'そうしたのはなぜですか？')
    item = result.candidate
    lead = f'友人から{role}と司会を頼まれたとき、{target}を'
    assert calls[-1][1]['question'] == item.text == lead + decision + 'のはなぜですか？'
    start, end = item.receipt['start'], item.receipt['end']
    assert text[start:end] == clip
    old = lead + verb + '決め手になったのは何でしたか？'
    for question in (item.text, old):
        assert short._decision(text, question, start, end) == ('友人', target, decision)
        assert not short._decision(text, question.replace(role, '別の仕事'), start, end)
        assert not short._decision(text, question.replace('友人', '先輩'), start, end)
        assert not short._decision(text, question, start + 1, end)
        assert not short._decision(text + '訂正。実際は相手の返事だ。', question, start, end)
    assert not run(material(source(text)), ask(quote=clip), reading={'verdict': 'reject'})[0].candidate


def test_do_not_promote_a_role_to_another_speaker_in_the_displayed_question():
    data = material(source(_FIRST))
    plan = ask(quote='司会は断った')
    result, calls = run(data, plan, '司会が断ったのは、どんな理由からですか？')
    assert result.candidate.text == calls[-1][1]['question'] == '友人から撮影と司会を頼まれたとき、司会を断ったのはなぜですか？'
    for wrong in ('友人が断った', '撮影が断った', '司会が引き受けた'):
        assert not run(data, plan, wrong + 'のは、どんな理由からですか？')[0].candidate


def test_two_identical_records_retain_distinct_saved_questions_and_answers(choice_sql_source, monkeypatch):
    view, call, answers = _same_role(choice_sql_source, monkeypatch, previous_edition=True)
    nodes = {node['node_ref']: node for node in view['meta']['nodes']}
    links = {nodes[e['from_ref']]['explanation']: nodes[e['to_ref']] for e in view['meta']['edges']}
    assert len(links) == 2
    ids = set()
    for answer, marker in ((_PREVIOUS, '先の記録'), (_LATER, '後の記録')):
        node = links[answer]
        assert marker in node['title'] and marker in view['content_text']
        raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node['node_ref'])
        item, = maps._project_evidence(OWNER, raw)
        assert item['memo'] == _FIRST
        ids.add(item['id'])
    assert len(ids) == 2
    for qid, (q, a) in answers.items():
        saved = call('deep_insight_question_by_id', p_question_id=qid)
        saved = saved.get('question', saved)
        assert (saved['question_text'], saved['answer_text']) == (q, a)


@pytest.mark.parametrize('theme,scene,answer,value', [
    ('自分の価値観', 'competing_commitments', _VALUE, '先に約束した方'),
    ('自分の価値観', 'competing_commitments', '最初に入れた予定です。', '最初に入れた予定'),
    ('自分の価値観', 'competing_commitments', '変更できないほう。', '変更できないほう'),
    ('自分の価値観', 'competing_commitments', '先約', '先約'),
    ('自分の価値観', 'competing_commitments', '相手の都合です。', '相手の都合'),
    ('仕事・学び', 'collaboration', '得意なことです。', '得意なこと'),
    ('仕事・学び', 'collaboration', 'それぞれの希望。', 'それぞれの希望'),
    ('仕事・学び', 'collaboration', '公平さ', '公平さ'),
])
def test_only_the_exact_choice_question_can_disambiguate_a_short_priority(theme, scene, answer, value):
    key = theme, scene, 'priority'
    prior = (THEME_TARGET_FORMS if scene == 'competing_commitments' else _PREVIOUS_CONDITIONAL_BODIES)[key]
    lead = THEME_SCENES[theme][scene] + '、'
    result, calls = theme_run(theme, prior, choose_theme=select_theme_angle(scene, 'priority'))
    current = result.candidate.text
    assert current == lead + calls[-1][1]['body'] == THEME_DISPLAY_WORDING_CORRECTIONS[theme, lead + prior]
    for question in (current, lead + prior):
        assert short._theme(theme, question, answer)[2] == value
        assert not short._theme(theme, '例えば、' + question, answer)
        assert not short._theme('人間関係', question, answer)
        for unknown in ('相手は' + answer, '他の人の話です。', 'たぶん' + answer, value + 'ではありません。', '場合によります。'):
            assert not short._theme(theme, question, unknown)


@pytest.mark.parametrize('fault', ['same_source', 'same_answer', 'same_time', 'missing', 'generic', 'partial', 'same_root'])
def test_repeated_prose_stays_unqualified_without_distinct_witnesses(fault):
    reply = '司会は断った'
    start = _FIRST.index(reply)
    q = '友人から撮影と司会を頼まれたとき、司会を断ったのはなぜですか？'
    fields, records, nodes = [], [], []
    for key, answer in ((1, _PREVIOUS), (3, _LATER)):
        records.extend([dict(record=key, recorded_at=f'2026-12-0{key}T06:00:00Z'),
                        dict(record=key + 1, deep_insight_question=q,
                             decision_source=dict(field=key, start=start, end=start + len(reply)))])
        for number, text, role in ((key, _FIRST, 'ORIGINAL_INPUT'), (key + 1, answer, 'USER_DEEP_INSIGHT_ANSWER')):
            fields.append(dict(field=number, record=number, text=text, source_role=role))
            nodes.append(dict(title=text, summary=text, explanation=text, evidence=[dict(field=number, quote=text)]))
    if fault == 'same_source':
        records[3]['decision_source']['field'] = 1
    elif fault == 'same_answer':
        fields[-1]['text'] = nodes[-1]['evidence'][0]['quote'] = _PREVIOUS
    elif fault == 'same_time':
        records[2]['recorded_at'] = records[0]['recorded_at']
    elif fault == 'missing':
        nodes.pop()
    elif fault == 'generic':
        nodes[0]['summary'] = nodes[2]['summary'] = '選んだこと'
    elif fault == 'partial':
        nodes[0]['evidence'][0]['quote'] = reply
    elif fault == 'same_root':
        nodes.append(nodes[2].copy())
    before = [node['title'] for node in nodes]
    short.distinguish_answered_records(dict(records=records, fields=fields), nodes)
    assert [node['title'] for node in nodes] == before
