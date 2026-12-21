"""One sentence may have a reason for waiting and a separate later decision."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_EDITING_FORMS
from cocolon_meaning_experience_engine.emlis_thread_source import identity
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, source
from test_deep_insight_reply_changes import _save_deep_answers


_REQUEST = '私は同級生から演奏会の司会を頼まれた。'
_PAUSE = '勤務表を確認したかったので、返事を一度保留した'
_HOLD_QUESTION = '同級生から演奏会の司会を頼まれたとき、返事を保留したのはなぜですか？'
_LATER = '同級生から演奏会の司会を頼まれて返事を保留したあと、'


@pytest.mark.parametrize('when,action', [('翌週', '断った'), ('その日の夜', '引き受けた')])
@pytest.mark.parametrize('link', ['が、', 'けど、', 'けれども、', '。'])
def test_a_stated_reason_for_waiting_leaves_the_final_reply_open(when, action, link):
    clause = when + '、' + action
    text = _REQUEST + _PAUSE + link + clause + '。'
    rows = material(source(text))
    result, calls = run(rows, ask(quote=action), 'そうしたのはなぜですか？')
    assert calls[0][1]['decision_candidate']['quote'] == calls[-1][1]['citation'] == clause
    question = _LATER + when + 'に' + action + 'のはなぜですか？'
    assert result.candidate.text == question == calls[-1][1]['question']
    receipt = result.candidate.receipt
    assert text[receipt['start']:receipt['end']] == clause
    assert run(rows, ask(quote=_PAUSE))[0].plan_rejection_reason == 'known_reason'
    prior = question.replace('なぜ', 'どうして')
    for field in ('emlis_open_question', 'emlis_skipped_question'):
        previous = material(source(text, **{field: prior}))
        assert not run(previous, ask(quote=clause))[0].candidate


@pytest.mark.parametrize('reply', [
    '翌週、先約があったので、断った', '翌週、弟が断った', 'その日の夜、断ったと聞いた',
    'その日の夜、断ったわけではない', '翌週、断った。訂正。友人の話だった',
])
def test_no_new_question_about_an_explained_or_unconfirmed_decision(reply):
    text = _REQUEST + _PAUSE + 'が、' + reply + '。'
    assert not run(material(source(text)), ask(quote='断った'))[0].candidate


@pytest.mark.parametrize('sentence,clip,question,answer,description,action', [
    ('返事を保留したが、次の日、引き受けた。', '次の日、引き受けた', _LATER + '次の日に引き受けたのはなぜですか？',
     '時間が取れたからです。', 'いったん返事を保留し、次の日、演奏会の司会を引き受けました。決め手になったのは、時間が取れたことです。', '次の日に引き受けた'),
    (_PAUSE + 'が、翌週、断った。', '翌週、断った', _LATER + '翌週に断ったのはなぜですか？',
     '先約があったからです。', 'いったん返事を保留し、翌週、演奏会の司会を断りました。決め手になったのは、先約があったことです。', '翌週に断った'),
    ('返事を保留したけれど、その日の夜、引き受けた。', '返事を保留した', _HOLD_QUESTION,
     '家族に相談したかったからです。', '同級生から演奏会の司会を頼まれ、いったん返事を保留しました。家族に相談したかったからです。', '返事を保留した'),
])
def test_the_issued_clause_survives_answer_save_and_map_read(
        choice_sql_source, monkeypatch, sentence, clip, question, answer, description, action):
    text = _REQUEST + sentence
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=clip, record_text=text, record_target=question,
        theme_name='これからのこと', scene='learning_goal', theme_angle='boundary',
        theme_body=THEME_EDITING_FORMS['これからのこと', 'learning_goal', 'boundary'],
        answers_by_lane=[('records', answer), ('theme', '二つです。')])
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        decision, estimate = view['meta']['overview']['primary_structures']
        assert decision['description'] == description and description in view['content_text']
        assert estimate['description'] == '一度に無理なく学び始められそうなことの数は「二つ」です。'
        assert estimate['scope'] == 'self_report' and estimate['description'] in view['content_text']
        nodes = {node['node_ref']: node for node in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert edge['explanation'] == description
        assert nodes[edge['to_ref']]['title'].endswith(action)
        assert nodes[edge['to_ref']]['explanation'] == text
        for ref, expected in ((edge['from_ref'], answer), (estimate['node_refs'][0], '二つです。')):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            issued, original = answers[item['id']]
            assert original == expected == nodes[ref]['explanation']
            assert item['deep_insight'] == dict(question_text=issued, answer_text=original)

    snapshot = call('analysis_cumulative_source_snapshot')
    context = call('deep_insight_candidate_context')['material']
    row, = (q for q in context['prior'] if q['lane'] == 'records')
    linked = short.verified_targets(OWNER, snapshot, context)[row['id']]
    assert text[linked['start']:linked['end']] == clip
    # An otherwise consistent key for the whole sentence must not be
    # accepted as evidence for just the pause or just the later decision.
    scope = (linked['source'], 'thought', len(_REQUEST), len(text)-1)
    row['question_key'] = identity('deep-insight-target', 'records', scope, 'REASON', None)
    row['grounding_receipt']['target_key'] = row['question_key'].rsplit('-', 1)[1]
    assert not short.verified_targets(OWNER, snapshot, context)
