"""A check precedes a reply. Only the person can supply its reason or a future estimate."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_question import _normal, _text_key
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_EDITING_FORMS, THEME_TARGET_FORMS
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_REQUEST = '私は同僚から試写会の受付を頼まれた。'
_ASK = '同僚から試写会の受付を頼まれ、'
_ACCEPT = '即答せず、勤務表を確認してから引き受けた'
_DECLINE = '手帳を見てから、断った'
_FREQUENCY = 'これからのこと', 'community', 'boundary'
_SHIFT = '仕事・学び', 'shift', 'boundary'
_START = '新しい集まりに参加してみたいと思ったとき、'
_OLD = '無理なく参加できるのは、月に何回くらいまでですか？'
_NEW = '月に何回くらいまでなら、無理なく参加できそうですか？'


@pytest.mark.parametrize('clause,check,action,verb', [
    (_ACCEPT, '勤務表を確認した', '引き受けた', '引き受ける'),
    (_DECLINE, '手帳を見た', '断った', '断る'),
    ('すぐには返事をせず、予定を確認してから、断った', '予定を確認した', '断った', '断る'),
    ('日程を確かめてから引き受けました', '日程を確かめた', '引き受けました', '引き受ける'),
    ('その場では返事をせずに、シフトを見てから断った', 'シフトを見た', '断った', '断る'),
])
@pytest.mark.parametrize('join', ['た。', 'て、'])
def test_target_is_the_reply_after_the_check(clause, check, action, verb, join):
    text = _REQUEST[:-2] + join + clause + '。'
    citation = clause if join == 'た。' else text[:-1]
    question = _ASK + check + 'あと、' + verb + '決め手になったのは何でしたか？'
    for part in (citation, action):
        result, calls = run(material(source(text)), ask(quote=part), 'そうしたのはなぜですか？')
        assert result.candidate.text == calls[-1][1]['question'] == question
        assert calls[0][1]['decision_candidate']['quote'] == calls[-1][1]['citation'] == citation
        receipt = result.candidate.receipt
        start, end = receipt['start'], receipt['end']
        assert text[start:end] == citation
        assert short._decision(text, question, start, end)
        before = f'「{citation}」と書いていましたが、そうしたのはなぜですか？'
        assert not short._decision(text, before, start, end)
        assert not short._decision(text, question.replace('同僚', '店長'), start, end)
        assert not short._decision(text, question, start + 1, end)
    for previous in (before, question):
        rows = material(source(text, emlis_skipped_question=previous))
        assert not run(rows, ask(quote=action))[0].candidate


@pytest.mark.parametrize('clause', [
    '予定を確認したら先約があったので、断った', '手帳を見てから弟が断った', '手帳を見てから断ったと聞いた',
    '勤務表を確認してから断ったわけではない', '予定を確認してから断った。訂正。返事はまだだ',
    '手帳を見てから別の依頼を断った', '手帳を見た。買い物をした。断った', '日程を確認してから返事をするつもりだ',
])
def test_no_shortcut_from_a_plan_or_someone_elses_reply(clause):
    result, calls = run(material(source(_REQUEST + clause + '。')), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert 'decision_candidate' not in calls[0][1] and not result.candidate


@pytest.mark.parametrize('draft', [_OLD, _NEW, THEME_TARGET_FORMS[_FREQUENCY]])
def test_frequency_keeps_an_explicit_period_in_the_writers_words(draft):
    theme, scene, angle = _FREQUENCY
    result, calls = theme_run(theme, draft, choose_theme=select_theme_angle(scene, angle))
    assert result.candidate.text == _START + _NEW and calls[-1][1]['body'] == _NEW
    for question in {_START + draft, result.candidate.text}:
        for value in ('月に一度くらい', '月２回ほど', 'ひと月に2回まで', '二週間に一度', '月に1〜2回くらい', '月に一、二回'):
            assert short._theme(theme, question, value + 'です。')[2] == value
        assert short._theme(theme, question, '2回ではなく、1回です。')[2] == '月に1回'
        for answer in ('弟は月に2回です。', '月に2回参加しました。', '月に3〜1回', '毎回とは限りません。', '２時間'):
            assert not short._theme(theme, question, answer)


@pytest.mark.parametrize('key', [_SHIFT, ('これからのこと', 'leave_space', 'boundary')])
def test_hours_available_in_one_day(key):
    theme, scene, angle = key
    result, _ = theme_run(theme, THEME_EDITING_FORMS[key], choose_theme=select_theme_angle(scene, angle))
    question = result.candidate.text
    for answer, expected in [('2時間ほどです。', '2時間ほど'), ('1時間30分程度です。', '1時間30分程度'),
                             ('2〜3時間くらいなら大丈夫です。', '2〜3時間くらい')]:
        assert short._theme(theme, question, answer)[2] == expected
    for answer in ('25時間です。', '24時間半', '二十四時間三十分', '2時間65分', '4〜1時間', '3時間働いた。', '週2回'):
        assert not short._theme(theme, question, answer)


@pytest.mark.parametrize('key', [('仕事・学び', 'collaboration', 'boundary'), ('人間関係', 'favors', 'boundary')])
def test_duration_as_a_limit_for_helping_others(key):
    theme, scene, angle = key
    result, _ = theme_run(theme, THEME_EDITING_FORMS[key], choose_theme=select_theme_angle(scene, angle))
    question = result.candidate.text
    assert short._theme(theme, question, '20〜30分程度なら大丈夫です。')[2] == '20〜30分程度'
    assert not short._theme(theme, question, '30〜20分ほどです。')


@pytest.mark.parametrize('clause,check,reason,key,estimate,label', [
    (_ACCEPT, '勤務表を確認した', '予定が空いていた', _FREQUENCY, '二週間に一度くらいです。',
     '無理なく参加できそうな頻度は「二週間に一度くらい」です。'),
    (_DECLINE, '手帳を見た', '先約と重なっていた', _SHIFT, '2〜3時間くらいなら大丈夫です。',
     'いつもと違う日に出勤するなら、無理なく働けそうなのは「2〜3時間くらい」です。'),
    ('予定を確認してから断った', '予定を確認した', '授業と重なっていた', _FREQUENCY, '月２回ほどです。',
     '無理なく参加できそうな頻度は「月２回ほど」です。'),
])
def test_saved_reason_belongs_only_to_the_answer_after_checking(
        choice_sql_source, monkeypatch, clause, check, reason, key, estimate, label):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    text = _REQUEST + clause + '。'
    action = '引き受けた' if clause == _ACCEPT else '断った'
    verb = '引き受ける' if clause == _ACCEPT else '断る'
    after = f'{check}あと、{verb}決め手になったのは何でしたか？'
    reason_answer = reason + 'からです。'

    def earlier(db, call, answers):
        for qid, (prompt, answer) in answers.items():
            old = {_ASK + after: f'「{clause}」と書いていましたが、{after}', _START + _NEW: _START + _OLD}[prompt]
            _execute(db, 'update public.deep_insight_questions set question_text=$1, text_key=$2 where user_id=$3 and id=$4',
                     old, _text_key(_normal(old)), OWNER, qid)
            answers[qid] = old, answer

    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=action, record_text=text, record_target=_ASK + after,
        theme_name=key[0], scene=key[1], theme_angle=key[2], theme_body=THEME_EDITING_FORMS[key],
        answers_by_lane=[('records', reason_answer), ('theme', estimate)],
        before_map=earlier if check == '予定を確認した' else None)
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        decision, limit = view['meta']['overview']['primary_structures']
        polite = '引き受けました' if action == '引き受けた' else '断りました'
        assert decision['description'] == f'{check}あと、試写会の受付を{polite}。決め手になったのは、{reason}ことです。'
        assert limit['scope'] == 'self_report' and limit['description'] == label
        assert all(s['description'] in view['content_text'] for s in (decision, limit))
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert edge['explanation'] == decision['description']
        assert nodes[edge['to_ref']]['title'] == f'{check}あと、試写会の受付を{action}'
        assert nodes[edge['to_ref']]['explanation'] == text
        for ref, expected in ((edge['from_ref'], reason_answer), (limit['node_refs'][0], estimate)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            q, a = answers[item['id']]
            assert a == nodes[ref]['explanation'] == expected
            assert item['deep_insight'] == dict(question_text=q, answer_text=a)
            reread = call('deep_insight_question_by_id', p_question_id=item['id'])
            assert reread.get('question', reread)['question_text'] == q
