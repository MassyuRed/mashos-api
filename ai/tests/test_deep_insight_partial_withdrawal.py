"""A reason for declining one task and a usual preference have distinct sources."""

import asyncio

import pytest

import analysis_cumulative_service as maps
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source as sql_source
from test_analysis_merge_scoped_commitments import choice_sql_source as choice_sql_source
from test_deep_insight_answer_history import _execute
from test_deep_insight_question_generation import ask, material, run, source
from test_deep_insight_reply_changes import _save_deep_answers


_JOINT = '私は先輩から司会と受付を頼まれた。どちらも引き受けた。翌日、受付だけ辞退した。'
_SEPARATE = (
    '私は同僚から司会を頼まれた。先輩から受付を頼まれた。同僚からの依頼は引き受けた。先輩からの依頼は断った。'
)
_WHY = '先輩から頼まれた司会と受付をいったん引き受けたあと、翌日に受付だけ辞退したのはなぜですか？'
_REASON = '家族との約束を守りたかったからです。'
_GENERAL = '自分が経験を積めるかどうかです。'
_THEME = '人から頼み事を受けたとき、引き受けるかどうかの決め手は何ですか？'


@pytest.mark.parametrize(
    'text,quote,prompt,actual',
    [
        (
            _JOINT,
            '翌日、受付だけ辞退した',
            _WHY,
            '司会と受付をいったん引き受けましたが、翌日、受付だけ辞退しました。返事を変えたのは、' + _REASON,
        ),
        (
            _SEPARATE,
            '先輩からの依頼は断った',
            '先輩から受付を頼まれたとき、断ったのはなぜですか？',
            '先輩から頼まれた受付を断りました。' + _REASON,
        ),
    ],
)
def test_saved_why_belongs_only_to_reception(choice_sql_source, monkeypatch, text, quote, prompt, actual):
    db = choice_sql_source
    saved, call, answers = _save_deep_answers(
        db,
        monkeypatch,
        quote=quote,
        record_text=text,
        record_target=prompt,
        scene='favors',
        theme_body='引き受けるかどうか、何を一番重視して決めますか？',
        answers_by_lane=[('records', _REASON), ('theme', _GENERAL)],
    )
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(
            asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3'
        )
        assert view['report_id'] == saved['report_id'] and view['map_subscription_tier'] == tier
        past, preference = view['meta']['overview']['primary_structures']
        assert past['scope'] == 'in_this_record' and preference['scope'] == 'self_report'
        assert past['description'] == actual
        assert preference['description'] == '引き受けるかどうかの決め手は「自分が経験を積めるかどうか」です。'
        assert all(row['description'] in view['content_text'] for row in (past, preference))
        (edge,) = view['meta']['edges']
        assert edge['explanation'] == actual
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        assert nodes[edge['to_ref']]['explanation'] == text
        assert '受付' in nodes[edge['to_ref']]['title']
        for ref, pair in [
            (edge['from_ref'], (prompt, _REASON)),
            (preference['node_refs'][0], (_THEME, _GENERAL)),
        ]:
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            (item,) = maps._project_evidence(OWNER, raw)
            assert answers[item['id']] == pair


@pytest.mark.parametrize(
    'text,quote,who,task,act',
    [
        (_JOINT, '受付だけ辞退した', '先輩', '受付', '翌日に辞退した'),
        (_SEPARATE, '先輩からの依頼は断った', '先輩', '受付', '断った'),
        (_SEPARATE, '同僚からの依頼は引き受けた', '同僚', '司会', '引き受けた'),
    ],
)
def test_read_the_last_change_and_use_only_its_literal_citation(text, quote, who, task, act):
    q = run(material(source(text)), ask(quote=quote), 'そうしたのはなぜですか？')[0].candidate
    start, end = q.receipt['start'], q.receipt['end']
    assert short._decision(text, q.text, start, end) == (who, task, act)
    assert short._record_reasons(q.text, _REASON) == ('家族との約束を守りたかった',)
    assert not short._record_reasons(q.text, _GENERAL)
    assert not short._decision(text, q.text.replace(who, '部長'), start, end)
    assert not short._decision(text, q.text, start + 1, end)


def test_the_echo_of_a_named_request_must_still_name_the_selected_person():
    rows = material(source(_SEPARATE))
    selection = ask(quote='先輩からの依頼は断った')
    question = '先輩からの依頼を断ったのは、どんな理由からですか？'
    assert (
        run(rows, selection, question)[0].candidate.text
        == '先輩から受付を頼まれたとき、断ったのはなぜですか？'
    )
    for wrong in ('同僚からの依頼を断った', '先輩からの依頼を引き受けた'):
        assert not run(rows, selection, wrong + 'のは、どんな理由からですか？')[0].candidate


def test_a_partial_withdrawal_does_not_mean_every_task_was_agreed():
    text = _JOINT.replace('どちらも引き受けた', '司会は断った。受付は引き受けた')
    q = run(material(source(text)), ask(quote='受付だけ辞退した'), 'そうしたのはなぜですか？')[0].candidate
    assert q.text == '先輩から頼まれた受付をいったん引き受けたあと、翌日に辞退したのはなぜですか？'
