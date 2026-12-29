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


_INTERLEAVED = '私は同僚から撮影を頼まれた。撮影は引き受けた。先輩から編集を頼まれた。編集は断った。'
_GROUPED = '私は先輩から案内を頼まれた。友人から受付を頼まれた。案内は引き受けた。受付は断った。'
_REASON = '準備する時間がなかったからです。'
_GENERAL = '自分の担当かどうかと、準備する時間があるかどうかです。'
_THEME = '人から頼み事を受けたとき、引き受けるかどうかの決め手は何ですか？'


@pytest.mark.parametrize(
    'text,quote,prompt,actual',
    [
        (
            _INTERLEAVED,
            '編集は断った',
            '先輩から編集を頼まれたとき、断ったのはなぜですか？',
            '先輩から頼まれた編集を断りました。' + _REASON,
        ),
        (
            _GROUPED,
            '受付は断った',
            '友人から受付を頼まれたとき、断ったのはなぜですか？',
            '友人から頼まれた受付を断りました。' + _REASON,
        ),
    ],
)
def test_saved_why_specific_reason_alongside_two_usual_criteria(choice_sql_source, monkeypatch, text, quote, prompt, actual):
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
        assert preference['description'] == '引き受けるかどうかの決め手は「自分の担当かどうかと、準備する時間があるかどうか」です。'
        assert all(row['description'] in view['content_text'] for row in (past, preference))
        (edge,) = view['meta']['edges']
        assert edge['explanation'] == actual
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        assert nodes[edge['to_ref']]['explanation'] == text
        assert quote.split('は')[0] in nodes[edge['to_ref']]['title']
        for ref, pair in [
            (edge['from_ref'], (prompt, _REASON)),
            (preference['node_refs'][0], (_THEME, _GENERAL)),
        ]:
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            (item,) = maps._project_evidence(OWNER, raw)
            assert answers[item['id']] == pair


@pytest.mark.parametrize('text,quote,who,task', [
    (_GROUPED, '案内は引き受けた', '先輩', '案内'),
    (_GROUPED, '受付は断った', '友人', '受付'),
    (_INTERLEAVED, '編集は断った', '先輩', '編集'),
    (_INTERLEAVED, '撮影は引き受けた', '同僚', '撮影'),
])
def test_name_the_person_and_task_in_the_record_question(text, quote, who, task):
    q = run(material(source(text)), ask(quote=quote), 'そうしたのはなぜですか？')[0].candidate
    start, end = q.receipt['start'], q.receipt['end']
    assert short._decision(text, q.text, start, end) == (who, task, quote.split('は')[1])
    assert not short._decision(text, q.text.replace(who, '部長'), start, end)
    assert not short._decision(text, q.text, start + 1, end)


def test_a_correction_can_replace_just_one_of_the_two_criteria():
    corrected = _GENERAL + '訂正、「自分の担当かどうか」ではなく「先約と重ならないかどうか」です。'
    result = short._theme('人間関係', _THEME, corrected)
    assert result[2] == '先約と重ならないかどうかと、準備する時間があるかどうか'
    assert not short._theme('人間関係', _THEME, corrected.replace('「自分の担当', '「自分の担当の範囲'))
    assert not short._theme('人間関係', _THEME, corrected.replace('先約と重ならない', '先約を断った'))
    assert not short._theme('人間関係', _THEME, _GENERAL.replace('自分の担当', '友人の担当'))
