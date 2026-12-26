"""The reason for one reply and time available for a future trip have distinct sources."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_question import _normal, _text_key
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_TARGET_FORMS
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, select_theme_angle, source, theme_run
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_TEXT = '私は先輩から読書会の司会を頼まれて、引き受けた'
_PROMPT = '先輩から読書会の司会を頼まれたとき、引き受けたのはなぜですか？'
_BEFORE = f'「{_TEXT}」と書いていましたが、そうしたのはなぜですか？'
_REASON = '練習する時間が取れたからです。'
_THEME = 'これからのこと'
_BODY = THEME_TARGET_FORMS[_THEME, 'long_trip', 'boundary']
_INTRO = 'いつか行ってみたい場所への旅を考えるとき、'
_TRIP = _INTRO + '予定を空けられそうなのは、長くて何日くらいですか？'
_PREVIOUS_TRIP = _INTRO + '長くて何日くらいの旅行なら、予定を組めそうですか？'
_LIMIT = '二泊三日くらいです。'


@pytest.mark.parametrize('marker', ['から読書会の司会を頼まれて、', 'に読書会の司会を依頼され、', 'から読書会の司会を頼まれたけれど、'])
@pytest.mark.parametrize('verb,plain', [('引き受けた', '引き受けた'), ('断りました', '断った')])
def test_request_and_reply_in_one_sentence_are_asked_once(marker, verb, plain):
    clause = '私は先輩' + marker + verb
    prompt = _PROMPT.replace('引き受けた', plain)
    for part in (clause, verb):
        result, calls = run(material(source(clause + '。')), ask(quote=part), 'そうしたのはなぜですか？')
        assert result.candidate.text == calls[-1][1]['question'] == prompt
        assert calls[0][1]['decision_candidate']['quote'] == calls[-1][1]['citation'] == clause
        assert short._decision(clause, prompt, 0, len(clause)) == ('先輩', '読書会の司会', plain)
        assert not short._decision(clause, prompt.replace('先輩', '同僚'), 0, len(clause))
        assert not short._decision(clause, prompt, 2, len(clause))
    for prior in (_BEFORE.replace(_TEXT, clause), prompt.replace('なぜ', 'どうして')):
        rows = material(source(clause + '。', emlis_skipped_question=prior))
        assert not run(rows, ask(quote=verb))[0].candidate


@pytest.mark.parametrize('text', [
    _TEXT.replace('私は', '弟は'), _TEXT.replace('、', '、友人が'), _TEXT + 'と聞いた',
    _TEXT + 'わけではない', _TEXT + '。訂正。引き受けたのは姉だ', _TEXT.replace('、', '、暇だったので、'),
])
def test_unbound_or_explained_reply_never_supplies_a_decision_candidate(text):
    result, calls = run(material(source(text + '。')), ask(quote='引き受けた'), 'そうしたのはなぜですか？')
    assert 'decision_candidate' not in calls[0][1]
    assert not result.candidate


@pytest.mark.parametrize('answer,days', [
    ('日帰りです。', '日帰り'), ('４', '４日'), ('5日間まで', '5日間まで'), ('２泊３日', '２泊３日'),
    ('二泊四日', '二泊四日'), ('十泊十一日くらい', '十泊十一日くらい'),
    ('一泊二日ではなく、三泊四日です。', '三泊四日'),
])
def test_trip_duration_must_answer_the_exact_question(answer, days):
    result, calls = theme_run(_THEME, _BODY, choose_theme=select_theme_angle('long_trip', 'boundary'))
    assert result.candidate.text == _TRIP == _INTRO + calls[-1][1]['body']
    for prompt in (_TRIP, _PREVIOUS_TRIP, _INTRO + _BODY):
        assert short._theme(_THEME, prompt, answer) == ('いつか行ってみたい場所への旅行', '旅行に使えそうな日数の目安', days)
        for unsupported in ('友人は三日です。', '三泊二日', '３泊', '4日出発です。', '二日間旅行しました。'):
            assert not short._theme(_THEME, prompt, unsupported)
        assert not short._theme('日々の過ごし方', prompt, answer)
        assert not short._theme(_THEME, prompt.replace('旅を', '出張を'), answer)


@pytest.mark.parametrize('event,reply', [
    ('先輩から読書会の司会を頼まれた', '私は引き受けた'),
    ('私は先輩から読書会の司会を頼まれた', '引き受けた'),
    ('先輩から読書会の司会を頼まれた', '断った'),
    ('私は先輩から読書会の司会を頼まれた', '私は断った'),
])
def test_immediate_reply_binds_only_the_second_sentence(event, reply):
    text = event + '。' + reply + '。'
    expected = _PROMPT if '引き受け' in reply else _PROMPT.replace('引き受けた', '断った')
    for clip in (text[:-1], reply, reply.removeprefix('私は')):
        result, calls = run(material(source(text)), ask(quote=clip), 'そうしたのはなぜですか？')
        assert result.candidate.text == expected
        assert calls[0][1]['decision_candidate']['quote'] == calls[-1][1]['citation'] == reply
        receipt = result.candidate.receipt
        assert text[receipt['start']:receipt['end']] == reply
        assert not short._decision(text, expected, 0, len(text)-1)
    if reply == '私は引き受けた':
        earlier = '「私は引き受けた」と書いていましたが、引き受ける決め手になったのは何でしたか？'
        assert short._decision(text, earlier, receipt['start'], receipt['end']) == ('先輩', '読書会の司会', '引き受けた')
        assert not run(material(source(text, emlis_skipped_question=earlier)), ask(quote=reply))[0].candidate


@pytest.mark.parametrize('after', [
    '午後から買い物をした。断った', '友人から受付を頼まれた。断った', '友達が断った',
    '僕は断った', '断ったわけではない', '断った。訂正。まだ返事はしていない',
])
def test_unrelated_actions_and_requests_cannot_lend_their_context(after):
    text = '私は先輩から読書会の司会を頼まれた。' + after + '。'
    result, calls = run(material(source(text)), ask(quote='断った'), 'そうしたのはなぜですか？')
    assert 'decision_candidate' not in calls[0][1] and not result.candidate


@pytest.mark.parametrize('old,record,verb,reason', [
    (False, _TEXT, '引き受けた', _REASON), (True, _TEXT, '引き受けた', _REASON),
    (False, '私は先輩から読書会の司会を頼まれた。引き受けた', '引き受けた', _REASON),
    (False, '私は先輩から読書会の司会を頼まれた。断った', '断った', '練習する時間が取れなかったからです。'),
])
def test_both_sources_survive_issue_save_and_reread(choice_sql_source, monkeypatch, old, record, verb, reason):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')

    def restore_previous(db, call, answers):
        for qid, (prompt, answer) in answers.items():
            before = {_PROMPT: _BEFORE, _TRIP: _INTRO + _BODY}[prompt]
            _execute(db, 'update public.deep_insight_questions set question_text=$1, text_key=$2 where user_id=$3 and id=$4',
                     before, _text_key(_normal(before)), OWNER, qid)
            answers[qid] = before, answer

    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=verb, record_text=record + '。', record_target=_PROMPT.replace('引き受けた', verb),
        theme_name=_THEME, scene='long_trip', theme_angle='boundary', theme_body=_BODY,
        answers_by_lane=[('records', reason), ('theme', _LIMIT)], before_map=restore_previous if old else None)
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        decision, limit = view['meta']['overview']['primary_structures']
        assert decision['title'] == '先輩から頼まれた読書会の司会'
        action = '引き受けました' if verb == '引き受けた' else '断りました'
        assert decision['description'] == f'読書会の司会を{action}。決め手になったのは、{reason.removesuffix("からです。")}ことです。'
        assert limit['scope'] == 'self_report' and limit['description'] == '旅行に使えそうな日数の目安は「二泊三日くらい」です。'
        assert all(s['description'] in view['content_text'] for s in (decision, limit))
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert edge['explanation'] == decision['description']
        assert nodes[edge['to_ref']]['explanation'] == record + '。'
        for ref, expected in ((edge['from_ref'], reason), (limit['node_refs'][0], _LIMIT)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            q, a = answers[item['id']]
            assert a == nodes[ref]['explanation'] == expected
            assert item['deep_insight'] == dict(question_text=q, answer_text=a)
            reread = call('deep_insight_question_by_id', p_question_id=item['id'])
            assert reread.get('question', reread)['question_text'] == q
