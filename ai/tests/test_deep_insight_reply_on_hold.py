"""The reason for waiting belongs to the first reply, not the next day's decision."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_question import _normal, _text_key
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_DISPLAY_WORDING_CORRECTIONS
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_answer_history import _execute
from test_deep_insight_reply_changes import _save_deep_answers, sql_script


_HOLD = 'いったん返事を保留した'
_LATER = '翌日、断った'
_RECORD = f'友人から写真撮影を頼まれた。{_HOLD}。{_LATER}。'
_FIRST_Q = '友人から写真撮影を頼まれたとき、返事を保留したのはなぜですか？'
_LAST_Q = '友人から写真撮影を頼まれて返事を保留したあと、翌日に断ったのはなぜですか？'
_OLD_LAST_Q = '返事を保留した翌日、写真撮影を断る決め手になったのは何でしたか？'
_THEME = '人間関係'
_INTRO = '人から頼み事を受けたとき、'
_OLD_BODY = '返事をする前に、頼まれたことについて相手に何を確かめたいですか？'
_OLD_THEME_Q = _INTRO + _OLD_BODY
_THEME_Q = _INTRO + '相手に何を確かめてから返事をしたいですか？'
_REASON = '家族の予定を確認したかったからです。'
_ANSWER = 'いつまでに必要かです。'


@pytest.mark.parametrize('clip,earlier', [(_HOLD, False), (_HOLD, True), (_LATER, False), (_LATER, True)])
def test_who_asked_why_the_reply_waited_and_what_the_owner_wants_to_check(
        choice_sql_source, monkeypatch, clip, earlier):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')
    waiting = clip == _HOLD
    prompt = _FIRST_Q if waiting else _LAST_Q
    explanation = _REASON if waiting else '先約があったからです。'

    def prior(db, call, answers):
        for qid, (q, answer) in answers.items():
            old = {_FIRST_Q: _FIRST_Q, _LAST_Q: _OLD_LAST_Q, _THEME_Q: _OLD_THEME_Q}[q]
            _execute(db, 'update public.deep_insight_questions set question_text=$1, text_key=$2 where user_id=$3 and id=$4',
                     old, _text_key(_normal(old)), OWNER, qid)
            answers[qid] = (old, answer)

    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=clip, record_text=_RECORD, record_target=prompt,
        theme_name=_THEME, scene='favors', theme_angle='cue', theme_body=_OLD_BODY,
        answers_by_lane=[('records', explanation), ('theme', _ANSWER)], before_map=prior if earlier else None)
    assert THEME_DISPLAY_WORDING_CORRECTIONS[_THEME, _OLD_THEME_Q] == _THEME_Q
    assert set(answers.values()) == {(_OLD_LAST_Q if earlier and not waiting else prompt, explanation),
                                     (_OLD_THEME_Q if earlier else _THEME_Q, _ANSWER)}
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['map_subscription_tier'] == tier and view['report_id'] == saved['report_id']
        decision, preference = view['meta']['overview']['primary_structures']
        assert decision['scope'] == 'in_this_record' and preference['scope'] == 'self_report'
        assert preference['description'] == '返事の前に相手に確認したいことは「いつまでに必要か」です。'
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert edge['explanation'] == decision['description']
        assert nodes[edge['to_ref']]['explanation'] == _RECORD
        assert decision['description'] in view['content_text'] and preference['description'] in view['content_text']
        if waiting:
            assert decision['description'] == '友人から写真撮影を頼まれ、いったん返事を保留しました。家族の予定を確認したかったからです。'
            assert edge['label'] == '返事を保留した理由'
            assert nodes[edge['from_ref']]['title'] == '家族の予定を確認したかった'
            assert nodes[edge['to_ref']]['title'] == '写真撮影について返事を保留した'
            assert '断った' not in view['content_text'] and '断りました' not in view['content_text']
        else:
            assert decision['description'] == 'いったん返事を保留し、翌日、写真撮影を断りました。決め手になったのは、先約があったことです。'
            assert nodes[edge['from_ref']]['title'] == '先約があった'
        for ref, expected in ((edge['from_ref'], explanation), (preference['node_refs'][0], _ANSWER)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            q, original = answers[item['id']]
            assert expected == original == nodes[ref]['explanation']
            assert item['deep_insight'] == dict(question_text=q, answer_text=expected)
            saved_question = call('deep_insight_question_by_id', p_question_id=item['id'])
            assert saved_question.get('question', saved_question)['answer_text'] == expected


@pytest.mark.parametrize('answer,topic', [
    ('作業内容です。', '作業内容'),
    ('相手に締め切りを確認しておきたいです。', '締め切り'),
    ('いつまでに必要か聞いておきたいです。', 'いつまでに必要か'),
    ('どんな手伝いが必要かを確かめたい。', 'どんな手伝いが必要か'),
    ('急ぎかどうかです。', '急ぎかどうか'),
])
def test_a_topic_to_check_is_not_a_claim_that_the_owner_checked_it(answer, topic):
    for q in (_THEME_Q, _OLD_THEME_Q):
        assert short._theme(_THEME, q, answer) == ('人から頼み事を受けたとき', '返事の前に相手に確認したいこと', topic)
        assert not short._theme(_THEME, '先月、' + q, answer)
        assert not short._theme('仕事・学び', q, answer)
        assert not short._theme(_THEME, q, '友人は' + answer)
    assert not short._theme(_THEME, _THEME_Q, '締め切りを確認しました。')
    assert not short._theme(_THEME, _THEME_Q, '締め切りは聞きたくありません。')


def test_reply_cannot_lend_its_reason_to_an_earlier_or_later_decision():
    start = _RECORD.index(_HOLD)
    end = start + len(_HOLD)
    link = dict(start=start, end=end)
    proof = [('RECORDED', '友人から写真撮影を頼まれた。'), ('RECORDED', _HOLD)]
    assert short._reply_evidence(_RECORD, _FIRST_Q, link, proof) == ('友人', '写真撮影', '返事を保留した', '')
    assert not short._reply_evidence(_RECORD, _FIRST_Q, link, proof[1:])
    assert not short._reply_evidence(_RECORD, _FIRST_Q, link, proof[:1])
    for other in (_LAST_Q, _OLD_LAST_Q, _FIRST_Q.replace('友人', '同僚')):
        assert not short._reply_evidence(_RECORD, other, link, proof)
    assert not short._decision(_RECORD, _FIRST_Q, _RECORD.index(_LATER), len(_RECORD) - 1)
    assert not short._decision(_RECORD, _FIRST_Q, start + 1, end)
    assert not short._record_reasons(_FIRST_Q, '先約があったからです。')
    assert not short._record_reasons(_LAST_Q, _REASON)
    assert not short._record_reasons(_OLD_LAST_Q, _REASON)
    assert short._record_reasons(_FIRST_Q, _REASON + '訂正、少し考えたかったからです。') == ('少し考えたかった',)
    for unknown in ('同僚は' + _REASON, '家族の予定を確認したかったかもしれません。', '予定は確認していません。', _REASON + '訂正。'):
        assert not short._record_reasons(_FIRST_Q, unknown)
