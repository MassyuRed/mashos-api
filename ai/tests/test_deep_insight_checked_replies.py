"""A proposed check, a completed check and a reason for replying are separate facts."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine import deep_insight_decisions as decisions
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_DISPLAY_WORDING_CORRECTIONS
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, source
from test_deep_insight_reply_changes import _save_deep_answers
from test_deep_insight_reply_on_hold import _THEME, _OLD_BODY, _THEME_Q, _OLD_THEME_Q

_CHECK = '同僚から写真撮影を頼まれた。予定を確認したかったので、いったん返事を保留した。翌日、予定を確認した。断った。'
_ASK = '先輩から司会を頼まれた。家族に相談したかったので、返事を保留した。翌日、家族に相談してから、引き受けた。'
_PREFERENCE = '締め切りと作業にかかる時間です。'
_CASES = [
    (_CHECK, '断った', '同僚から写真撮影を頼まれたとき、翌日に予定を確認してから断ったのはなぜですか？',
     '先約があったからです。', '翌日に予定を確認してから断りました。'),
    (_ASK, '翌日、家族に相談してから、引き受けた', '先輩から司会を頼まれたとき、翌日に家族に相談してから引き受けたのはなぜですか？',
     '準備する時間があったからです。', '翌日に家族に相談してから引き受けました。'),
]


@pytest.mark.parametrize('record,quote,prompt,reason,action', _CASES)
def test_issued_checked_reply_and_future_preference_have_distinct_evidence(
        choice_sql_source, monkeypatch, record, quote, prompt, reason, action):
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=quote, record_text=record, record_target=prompt,
        theme_name=_THEME, scene='favors', theme_angle='cue', theme_body=_OLD_BODY,
        answers_by_lane=[('records', reason), ('theme', _PREFERENCE)])
    assert set(answers.values()) == {(prompt, reason), (_THEME_Q, _PREFERENCE)}
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['map_subscription_tier'] == tier and view['report_id'] == saved['report_id']
        decision, preference = view['meta']['overview']['primary_structures']
        assert decision['scope'] == 'in_this_record' and preference['scope'] == 'self_report'
        assert preference['description'] == '返事の前に相手に確認したいことは「締め切りと作業にかかる時間」です。'
        assert action + reason in decision['description']
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert nodes[edge['to_ref']]['explanation'] == record
        for ref, expected in ((edge['from_ref'], reason), (preference['node_refs'][0], _PREFERENCE)):
            evidence = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, evidence)
            question, original = answers[item['id']]
            assert original == expected == nodes[ref]['explanation']
            assert item['deep_insight'] == dict(question_text=question, answer_text=expected)


def test_existing_outcome_prompt_keeps_the_criterion_and_does_not_become_a_future_wish():
    old = '人から頼み事を受けたとき、返事をしたあと、どんなことがあれば、自分の返事でよかったと思いますか？'
    current = '人から頼み事を受けたとき、返事をしたあと、どんなことがあればそう答えてよかったと思えますか？'
    assert THEME_DISPLAY_WORDING_CORRECTIONS[_THEME, old] == current
    assert (_THEME, '昨日、' + old) not in THEME_DISPLAY_WORDING_CORRECTIONS
    assert not short._theme(_THEME, old, _PREFERENCE)


@pytest.mark.parametrize('record,clip,echo,index', [
    (_CHECK, '翌日、予定を確認した。断った', '断った', 0),
    (_ASK, '翌日、家族に相談してから、引き受けた', '家族に相談してから引き受けた', 1),
])
def test_a_larger_model_quote_and_echo_target_the_same_exact_reply(record, clip, echo, index):
    _, receipt, prompt, _, _ = _CASES[index]
    body = echo + 'のは、どんな理由からですか？'
    generated, calls = run(material(source(record)), ask(quote=clip), body)
    assert generated.candidate.text == prompt
    assert calls[-1][1]['citation'] == receipt
    for field in ('emlis_open_question', 'emlis_skipped_question'):
        prior = material(source(record, **{field: prompt.replace('なぜ', 'どうして')}))
        assert not run(prior, ask(quote=clip), body)[0].candidate
    assert not run(material(source(record)), ask(quote=clip), '友人に相談してから引き受けたのは、どんな理由からですか？')[0].candidate


def test_no_unchecked_or_borrowed_reason():
    hold, answer = decisions.delayed_replies(_CHECK)
    assert hold.reason and not answer.reason
    assert answer.same_prompt(answer.question)
    assert answer.matches('翌日、予定を確認した。断った')
    assert not answer.matches('翌日、予定を確認した')
    assert not answer.matches('翌日、勤務表を確認した。断った')
    start = _CHECK.index(answer.quote)
    link = dict(start=start, end=start + len(answer.quote))
    proof = [('RECORDED', line) for line in _CHECK.split('。')[:-2]]
    assert short._reply_evidence(_CHECK, answer.question, link, proof)
    assert not short._reply_evidence(_CHECK, answer.question, link, proof[:-1])
    assert not short._reply_evidence(_CHECK, answer.question.replace('予定', '勤務表'), link, proof)
    for wrong in ('同僚が予定を確認した', '予定を確認するつもりだ', '予定を確認したかった', '予定を確認できなかった'):
        assert not decisions.delayed_replies(_CHECK.replace('予定を確認した。', wrong + '。'))
    for q in (_OLD_THEME_Q, _THEME_Q):
        assert short._theme(_THEME, q, _PREFERENCE)[-1] == '締め切りと作業にかかる時間'
        for bad in ('締め切りと作業にかかる時間を確認した。', '同僚が作業にかかる時間を確かめたい。',
                    '締め切りと締め切りです。', '締め切りと、先約があったからです。'):
            assert not short._theme(_THEME, q, bad)
