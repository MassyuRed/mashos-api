"""An earlier decision to wait is separate from two later replies and a personal limit."""
import asyncio
from uuid import UUID

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import (
    THEME_DISPLAY_WORDING_CORRECTIONS, THEME_SCENES, _PREVIOUS_CONDITIONAL_BODIES,
)
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source  # noqa: PLC0414
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_LEAD = '先輩から受付を頼まれた。返事を保留した。'
_OLD, _NEW = '後日、断った', '翌朝、引き受けた'
_WHY = '先輩から受付を頼まれて返事を保留したあと、'
_PREVIOUS = '先約がありました。'
_LATER = '時間が取れました。'
_MINUTES = '15分です。'
_MEAL = '食事の支度に使えるのは、長くて何分くらいですか？'


def _after_hold(db, monkeypatch):
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')

    def second_request(db, call, answers):
        _execute(db, """update public.deep_insight_questions set issued_on=issued_on-8,
                    issued_at=issued_at-interval '8 days', answered_at=answered_at-interval '8 days'
                    where user_id=$1""", OWNER)
        _execute(db, """insert into public.emotions values ($1,$2,
                     (now()-interval '2 days') at time zone 'UTC',$3,'',array['生活'],array['平穏'],'[]')""",
                 str(UUID(int=929)), OWNER, _LEAD + _NEW + '。')
        context = call('deep_insight_candidate_context')
        result, _ = run(context['material'], ask(quote=_NEW), 'そうしたのはなぜですか？')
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
        db, monkeypatch, quote=_OLD, record_text=_LEAD + _OLD + '。', record_age_days=10,
        record_target='断', theme_name='日々の過ごし方', scene='meal', theme_angle='boundary',
        theme_body=_MEAL, answers_by_lane=[('records', _PREVIOUS), ('theme', _MINUTES)],
        before_map=second_request)


def test_two_different_final_decisions_and_a_time_limit(choice_sql_source, monkeypatch):
    plus, call, answers = _after_hold(choice_sql_source, monkeypatch)
    assert set(answers.values()) == {
        (_WHY + '後日断ったのはなぜですか？', _PREVIOUS),
        (_WHY + '翌朝引き受けたのはなぜですか？', _LATER),
        (THEME_SCENES['日々の過ごし方']['meal'] + '、' + _MEAL, _MINUTES),
    }
    for qid, (question, answer) in answers.items():
        result = call('deep_insight_question_by_id', p_question_id=qid)
        item = result.get('question', result)
        assert (item['question_text'], item['answer_text']) == (question, answer)
    for tier in ('plus', 'premium', 'plus'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        result = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert result['report_id'] == plus['report_id'] and result['map_subscription_tier'] == tier
        assert result['content_text'] == plus['content_text']
        nodes = {n['node_ref']: n for n in result['meta']['nodes']}
        assert len(nodes) == 5
        links = {nodes[e['from_ref']]['explanation']: (nodes[e['to_ref']]['explanation'], e['explanation'])
                 for e in result['meta']['edges']}
        assert links == {
            _PREVIOUS: (_LEAD + _OLD + '。', 'いったん返事を保留し、後日、受付を断りました。決め手になったのは、先約があったことです。'),
            _LATER: (_LEAD + _NEW + '。', 'いったん返事を保留し、翌朝、受付を引き受けました。決め手になったのは、時間が取れたことです。'),
        }
        remaining = answers.copy()
        for node in nodes.values():
            raw = call('analysis_cumulative_evidence', p_id=plus['report_id'], p_node=node['node_ref'])
            item, = maps._project_evidence(OWNER, raw)
            assert node['explanation'] == item['memo']
            if 'deep_insight' in item:
                question, answer = remaining.pop(item['id'])
                assert item['deep_insight'] == dict(question_text=question, answer_text=answer)
        assert not remaining
        articles = result['meta']['overview']['primary_structures']
        limit, = [a for a in articles if a['scope'] == 'self_report']
        assert limit['description'] == '食事の支度に使える時間の目安は「15分」です。'
        assert all(a['description'] in plus['content_text'] for a in articles)
        assert {text for _, text in links.values()} == {a['description'] for a in articles if a != limit}
    _execute(choice_sql_source, "update public.profiles set subscription_tier='free' where id=$1", OWNER)
    free = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
    assert free['report_id'] == plus['report_id'] and free['map_subscription_tier'] == 'free'
    assert len(free['meta']['edges']) == 1
    for action in ('後日断った', '翌朝引き受けた'):
        assert f'先輩から頼まれた受付を{action}とき' in free['content_text']
    assert not any(word in free['content_text'] for word in ('理由', '15分', '先約', '時間が取れた'))


def test_previous_questions_keep_original_evidence_outside_recent_history(choice_sql_source, monkeypatch):
    from api_deep_insight import HistoryQuestion
    from cocolon_meaning_experience_engine.deep_insight_question import _normal, _text_key

    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    old = {
        _PREVIOUS: '後日、受付を断る決め手になったのは何でしたか？',
        _MINUTES: '家で食事を用意する時間が少ないとき、食事の支度にかける時間は、何分までなら余裕がありそうですか？',
    }

    def old_questions(db, call, answers):
        # Reproduce the previous writer in the fixture, retaining the same
        # question ID, target span, owner, source version and saved answer.
        for qid, (_, answer) in answers.items():
            _execute(db, """update public.deep_insight_questions set question_text=$2, text_key=$3,
                    issued_on=issued_on-35, issued_at=issued_at-interval '35 days',
                    answered_at=answered_at-interval '35 days' where id=$1""",
                     qid, old[answer], _text_key(_normal(old[answer])))
        _execute(db, """insert into public.deep_insight_questions
              (user_id,lane,theme,question_text,issued_on,issued_at,question_key,text_key)
              select $1,'theme','人間関係','誰と過ごしたいですか？ '||n,
                (now() at time zone 'Asia/Tokyo')::date-n,now()-n*interval '1 day','question-'||n,'text-'||n
              from generate_series(1,30) n""", OWNER)
        prior = call('deep_insight_candidate_context')['material']['prior']
        assert set(answers).isdisjoint(q['id'] for q in prior)

    view, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_OLD, record_text=_LEAD + _OLD + '。', record_age_days=36,
        record_target='断', theme_name='日々の過ごし方', scene='meal', theme_angle='boundary',
        theme_body=_MEAL, answers_by_lane=[('records', _PREVIOUS), ('theme', _MINUTES)], before_map=old_questions)
    assert '先約があったことです。' in view['content_text'] and '「15分」です。' in view['content_text']
    for qid, (today, answer) in answers.items():
        row = call('deep_insight_question_by_id', p_question_id=qid)
        item = HistoryQuestion.model_validate(row.get('question', row))
        assert item.question_text == old[answer] and item.answer_text == answer
        display = today if item.lane == 'theme' else old[answer]
        assert item.model_dump()['question_text'] == display
    for node in view['meta']['nodes']:
        raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node['node_ref'])
        item, = maps._project_evidence(OWNER, raw)
        if 'deep_insight' in item:
            _, answer = answers.pop(item['id'])
            assert item['deep_insight'] == dict(question_text=old[answer], answer_text=answer)
    assert not answers


@pytest.mark.parametrize('when', ['後日', '翌朝', '翌日', '次の日'])
@pytest.mark.parametrize('reply,verb', [('断った', '断る'), ('引き受けた', '引き受ける')])
def test_later_reason_uses_only_issued_final_reply(when, reply, verb):
    quote = when + '、' + reply
    text = _LEAD + quote + '。'
    result, calls = run(material(source(text)), ask(quote=quote), 'そうしたのはなぜですか？')
    candidate = result.candidate
    assert calls[0][1]['decision_candidate']['quote'] == quote
    assert calls[0][1]['reply_pair']['今回尋ねる場面'] == '後の返事'
    assert candidate.text == calls[-1][1]['question']
    mark = '後日' if when == '後日' else '返事を保留した' + when
    old = f'{mark}、受付を{verb}決め手になったのは何でしたか？'
    if when in ('後日', '翌朝'):
        assert candidate.text == _WHY + when + reply + 'のはなぜですか？'
    start, end = candidate.receipt['start'], candidate.receipt['end']
    assert text[start:end] == quote
    for question in (candidate.text, old):
        assert short._decision(text, question, start, end) == ('先輩', '受付', when + reply)
        assert not short._decision(text, question.replace('受付', '司会'), start, end)
        assert not short._decision(text, question.replace(when, '昨日'), start, end)
        assert not short._decision(text, question, start + 1, end)
        assert not short._decision(text, question, text.index('返事'), text.index('した。') + 2)
        assert not short._decision(text + '訂正。別の人の返事だ。', question, start, end)
        for addition in ('同僚が', '先約があったので、'):
            assert not short._decision(text.replace(reply, addition + reply), question, start, end + len(addition))


def test_the_question_and_map_use_the_same_requester():
    text = '祖母から手伝いを頼まれた。返事を保留した。後日、断った。'
    result, _ = run(material(source(text)), ask(quote=_OLD), 'そうしたのはなぜですか？')
    item = result.candidate
    assert item.text == '祖母から手伝いを頼まれて返事を保留したあと、後日断ったのはなぜですか？'
    span = item.receipt['start'], item.receipt['end']
    assert short._decision(text, item.text, *span) == ('祖母', '手伝い', '後日断った')
    assert not short._decision(text, item.text.replace('祖母', '先輩'), *span)


def test_an_existing_home_question_leaves_the_other_reply_open():
    text = _LEAD + _OLD + '。'
    first, last = '返事を保留した', _OLD
    first_q = '先輩から受付を頼まれたとき、返事を保留したのはなぜですか？'
    last_q = _WHY + '後日断ったのはなぜですか？'
    for previous, remaining, expected in [(first_q, last, last_q), (last_q, first, first_q)]:
        data = material(source(text, emlis_skipped_question=previous))
        result, calls = run(data, ask(quote=remaining), 'そうしたのはなぜですか？')
        assert calls[0][1]['decision_candidate']['quote'] == remaining
        assert result.candidate.text == expected


def test_a_repeated_qualifier_is_removed_before_reading_the_meal_limit_question():
    body = '食事の支度に使えるのは、余裕を残したまま長くて何分くらいですか？'
    theme = '日々の過ごし方'
    result, calls = theme_run(theme, body, choose_theme=select_theme_angle('meal', 'boundary'))
    assert calls[-1][1]['body'] == _MEAL
    intro = THEME_SCENES[theme]['meal'] + '、'
    assert result.candidate.text == intro + _MEAL
    assert short._theme(theme, intro + body, '15') == short._theme(theme, result.candidate.text, '15分')


@pytest.mark.parametrize('scene,focus', [('meal', '食事の支度'), ('move', '運動を加える'), ('commute', '寄り道')])
def test_time_questions_give_the_unit_but_not_a_past_action(scene, focus):
    key = ('日々の過ごし方', scene, 'boundary')
    old = _PREVIOUS_CONDITIONAL_BODIES[key]
    result, calls = theme_run(key[0], old, choose_theme=select_theme_angle(*key[1:]))
    lead = THEME_SCENES[key[0]][scene] + '、'
    question = result.candidate.text
    expected_lead = 'ふだんの予定に運動を加えるとき、' if scene == 'move' else lead
    assert question == THEME_DISPLAY_WORDING_CORRECTIONS[key[0], lead + old] == expected_lead + calls[-1][1]['body']
    assert focus in question and '何分' in question
    for wording in (question, lead + old):
        assert short._theme(key[0], wording, '15')[2] == '15分'
        assert short._theme(key[0], wording, '十五分くらいです。')[2] == '十五分くらい'
        assert not short._theme(key[0], '例えば、' + wording, '15分')
        assert not short._theme('仕事・学び', wording, '15分')
        for other in ('15分かかりました。', '友人は15分です。', '15分では無理です。', '二件まで。', '15分か30分。'):
            assert not short._theme(key[0], wording, other)


def test_issuing_receipt_supplements_only_the_exact_final_sentence():
    text = _LEAD + _OLD + '。'
    link = dict(start=len(_LEAD), end=len(text) - 1)
    question = _WHY + '後日断ったのはなぜですか？'
    proof = [('RECORDED', part + '。') for part in _LEAD[:-1].split('。')] + [('RECORDED', _LEAD)]
    assert short._reply_evidence(text, question, link, proof) == ('先輩', '受付', '後日断った', '後日')
    assert not short._reply_evidence(text, question, link, proof[:1])
    assert not short._reply_evidence(text, question, link, proof[1:2])
    assert not short._reply_evidence(text, question, link, proof + [('PERSON_WISH', _OLD)])
    assert not short._reply_evidence(text, question, link, proof + [('RECORDED', _NEW)])
    assert not short._reply_evidence(text, question, dict(link, start=link['start'] + 3), proof)
    assert not short._reply_evidence(text, question.replace('先輩', '後輩'), link, proof)
    assert not short._reply_evidence(text + '別の記録の話だ。', question, link, proof)


@pytest.mark.parametrize('theme,scene,answer,expected', [
    ('日々の過ごし方', 'quiet_time', '30分です。', '30分'),
    ('日々の過ごし方', 'messages', '5分まで。', '5分まで'),
    ('日々の過ごし方', 'waiting', '20', '20分'),
    ('日々の過ごし方', 'week', '三件までです。', '三件まで'),
    ('日々の過ごし方', 'week', '3', '3件'),
    ('日々の過ごし方', 'short_day', '二', '二件'),
    ('これからのこと', 'community', '２', '月に２回'),
    ('仕事・学び', 'shift', '三時間半。', '三時間半'),
    ('仕事・学び', 'shift', '８です。', '８時間'),
    ('仕事・学び', 'tools', '10分くらい。', '10分くらい'),
    ('これからのこと', 'leave_space', '1時間30分。', '1時間30分'),
    ('これからのこと', 'leave_space', '十二', '十二時間'),
    ('自分の価値観', 'spare_time', '二時間までです。', '二時間まで'),
])
def test_short_limit_matches_its_own_question_only(theme, scene, answer, expected):
    from cocolon_meaning_experience_engine.deep_insight_theme import THEME_EDITING_FORMS
    key = (theme, scene, 'boundary')
    result, _ = theme_run(theme, THEME_EDITING_FORMS[key], choose_theme=select_theme_angle(*key[1:]))
    question = result.candidate.text
    assert short._theme(theme, question, answer)[2] == expected
    if '何時間' in question:
        assert not short._theme(theme, question, '30')
    if 'どれくらい' in question or 'どのくらい' in question:
        assert not short._theme(theme, question, '20')
    assert not short._theme(theme, question, '二三')
    assert not short._theme(theme, question, '場合によります。')
    assert not short._theme(theme, question, '15分かかりました。')
