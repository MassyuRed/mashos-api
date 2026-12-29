"""A deadline behind a reply is different from a preferred order of use."""
import asyncio

import analysis_cumulative_service as maps
import api_deep_insight as insight
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_decisions import display_check
from test_analysis_cumulative_model_source import sql_source as sql_source  # noqa: PLC0414
from test_analysis_if_routes import OWNER
from test_analysis_merge_scoped_commitments import (
    choice_sql_source as choice_sql_source,  # noqa: PLC0414
)
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import (
    ask,
    material,
    run,
    select_theme_angle,
    source,
    theme_run,
)
from test_deep_insight_reply_changes import _save_deep_answers, sql_script

_THEME = '仕事・学び'
_INTRO = '仕事や勉強で使う道具を人と共有するとき、'
_OLD = '使う順番を決めるうえで、何を一番大切にしますか？'
_NEW = '誰が先に使うかを決めるうえで、いちばん大切なのは何ですか？'
_INPUT = '先輩から原稿の確認を頼まれた。原稿の文字数と入稿日を確認してから断った。'
_FORMER = '先輩から原稿の確認を頼まれ、原稿の文字数と入稿日を確認したあと、断る決め手になったのは何でしたか？'
_ASK = '先輩から原稿の確認を頼まれ、文字数と入稿日を確かめたあと、断ったのはなぜですか？'
_REASON = '自分の原稿の締め切りが近かったからです。'
_CUE = '締め切りと所要時間です。訂正、「所要時間」ではなく「待ち時間」です。'


def test_both_answers_are_bound_to_their_questions_and_not_interchanged(choice_sql_source, monkeypatch):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        db, monkeypatch, quote='断った', record_text=_INPUT, record_target=_ASK,
        scene='tools', theme_name=_THEME, theme_angle='priority', theme_body=_OLD,
        answers_by_lane=[('records', _REASON), ('theme', _CUE)])
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['map_subscription_tier'] == tier and view['report_id'] == saved['report_id']
        decision, preference = view['meta']['overview']['primary_structures']
        assert decision['description'] == '文字数と入稿日を確かめたあと、原稿の確認を断りました。' + _REASON
        assert preference['description'] == '誰が先に使うかを決めるときに大切にしたいのは「締め切りと待ち時間」です。'
        assert decision['scope'] == 'in_this_record' and preference['scope'] == 'self_report'
        assert all(s['description'] in view['content_text'] for s in (decision, preference))
        edge, = view['meta']['edges']
        ref, = preference['node_refs']
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        assert edge['explanation'] == decision['description']
        assert '待ち時間' in nodes[ref]['title'] and '所要時間' not in view['content_text']
        for node, expected in ((edge['from_ref'], (_ASK, _REASON)), (ref, (_INTRO + _NEW, _CUE))):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node)
            item, = maps._project_evidence(OWNER, raw)
            assert answers[item['id']] == expected
            assert item['deep_insight'] == {'question_text': expected[0], 'answer_text': expected[1]}


@pytest.mark.parametrize('draft', [_OLD, _NEW])
def test_use_order_is_a_preference_not_a_fact_or_time_limit(draft):
    result, _ = theme_run(_THEME, draft, choose_theme=select_theme_angle('tools', 'priority'))
    assert result.candidate.text == _INTRO + _NEW
    issued = _INTRO + draft
    old = insight.Question.model_construct(theme=_THEME, lane='theme', question_text=issued)
    assert old.display_question_text(issued) == _INTRO + _NEW
    for answer, cue in [(_CUE, '締め切りと待ち時間'), ('お互いの予定を大切にしたいです。', 'お互いの予定'),
                        ('作業にかかる時間を優先します。', '作業にかかる時間')]:
        assert short._theme(_THEME, issued, answer)[2] == cue
        assert not short._theme(_THEME, _INTRO + 'どんな事情があれば、自分の順番を人に譲りますか？', answer)
    for answer in ('30分です。', '弟は公平さを優先します。', '所要時間と所要時間です。', _REASON,
                   '締め切り。訂正、「予定」ではなく「待ち時間」です。'):
        assert not short._theme(_THEME, issued, answer)


@pytest.mark.parametrize('doc', ['資料', '発表資料', '原稿'])
def test_review_question_names_the_document_once_but_accepts_earlier_evidence(doc):
    record = _INPUT.replace('原稿', doc)
    result, _ = run(material(source(record)), ask(quote='断った'), 'そうしたのはなぜですか？')
    q = result.candidate
    assert q.text == _ASK.replace('原稿', doc)
    start, end = q.receipt['start'], q.receipt['end']
    assert record[start:end] == doc + 'の文字数と入稿日を確認してから断った'
    for prompt in (q.text, _FORMER.replace('原稿', doc)):
        assert short._decision(record, prompt, start, end) == ('先輩', doc + 'の確認', '断った')
        assert not short._decision(record, prompt.replace('先輩', '後輩'), start, end)
        assert not short._decision(record, prompt, start + 1, end)
        assert short._record_reasons(prompt, _REASON) == ('自分の原稿の締め切りが近かった',)
        assert not short._record_reasons(prompt.replace(doc + 'の確認を頼まれ', '掃除を頼まれ'), _REASON)


def test_check_about_another_document_is_not_shortened():
    for detail in ('会議資料の枚数を確認した', '自分の資料の文字数を確認した'):
        assert display_check('資料の確認', detail) == detail
