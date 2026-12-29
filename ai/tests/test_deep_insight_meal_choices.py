"""What matters on a busy day is distinct from a particular reply to a parent."""

import asyncio

import analysis_cumulative_service as maps
import api_deep_insight as insight
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.deep_insight_decisions import task_replies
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

_THEME = '日々の過ごし方'
_INTRO = '家で食事を用意する時間が少ないとき、'
_OLD = '短時間で作れそうな料理から、何を目安にその日の献立を選びますか？'
_DRAFT = '短時間で用意する食事の候補の中から、その日に作るものを選ぶ決め手は何ですか？'
_NEW = '何を基準に献立を決めますか？'
_CUE = '献立を決める前に、手元の食材について何を確かめますか？'
_CHECK = '献立を決める前に、手元の食材のどんな点を確かめますか？'
_RECORD = '母から夕食作りを頼まれた。冷蔵庫の中身と食べる人数を確認してから引き受けた。'
_QUESTION = '母から夕食作りを頼まれ、冷蔵庫の中身と食べる人数を確認したあと、引き受けたのはなぜですか？'
_REASON = '材料がそろっていたからです。訂正、家にある食材だけで作れそうだったからです。'
_ANSWER = (
    '調理時間と家族の好みです。訂正、「家族の好み」ではなく「栄養のバランス」です。'
)
_STOCK = '賞味期限と量です。訂正、「賞味期限」ではなく「消費期限」です。'


@pytest.mark.parametrize(
    'angle, draft, prompt, answer, description, removed',
    [
        (
            'priority',
            _OLD,
            _NEW,
            _ANSWER,
            '献立を決めるときに大切にしているのは「調理時間と栄養のバランス」です。',
            '家族の好み',
        ),
        (
            'cue',
            _CUE,
            _CHECK,
            _STOCK,
            '献立を決める前に食材について確かめるのは「消費期限と量」です。',
            '賞味期限',
        ),
    ],
)
def test_a_past_reply_and_a_personal_priority_have_separate_sources(
    choice_sql_source, monkeypatch, angle, draft, prompt, answer, description, removed
):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    saved, call, answers = _save_deep_answers(
        db,
        monkeypatch,
        quote='引き受けた',
        record_text=_RECORD,
        record_target=_QUESTION,
        scene='meal',
        theme_name=_THEME,
        theme_angle=angle,
        theme_body=draft,
        answers_by_lane=[('records', _REASON), ('theme', answer)],
    )
    for tier in ('plus', 'premium'):
        _execute(
            db,
            'update public.profiles set subscription_tier=$2 where id=$1',
            OWNER,
            tier,
        )
        view = maps.map_response_for_renderer(
            asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3'
        )
        assert (
            view['map_subscription_tier'] == tier
            and view['report_id'] == saved['report_id']
        )
        reply, theme = view['meta']['overview']['primary_structures']
        assert (
            reply['description']
            == '冷蔵庫の中身と食べる人数を確認したあと、夕食作りを引き受けました。家にある食材だけで作れそうだったからです。'
        )
        assert theme['description'] == description
        assert reply['scope'] == 'in_this_record' and theme['scope'] == 'self_report'
        assert all(s['description'] in view['content_text'] for s in (reply, theme))
        (edge,) = view['meta']['edges']
        (ref,) = theme['node_refs']
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        assert edge['explanation'] == reply['description']
        assert '作れそうだった' in nodes[edge['from_ref']]['title']
        assert description.split('「')[1].split('」')[0] in nodes[ref]['title']
        assert not any(
            s in view['content_text'] for s in (removed, 'そろっていた', '作れました')
        )
        for node, qa in (
            (edge['from_ref'], (_QUESTION, _REASON)),
            (ref, (_INTRO + prompt, answer)),
        ):
            raw = call(
                'analysis_cumulative_evidence', p_id=view['report_id'], p_node=node
            )
            (item,) = maps._project_evidence(OWNER, raw)
            assert answers[item['id']] == qa
            assert item['deep_insight'] == {
                'question_text': qa[0],
                'answer_text': qa[1],
            }


@pytest.mark.parametrize(
    'angle,old,new,yes,no',
    [
        ('priority', _OLD, _NEW, _ANSWER, _STOCK),
        ('priority', _DRAFT, _NEW, _ANSWER, _STOCK),
        ('cue', _CUE, _CHECK, _STOCK, _ANSWER),
    ],
)
def test_earlier_theme_questions_keep_their_intent(angle, old, new, yes, no):
    for body in (old, new):
        result, _ = theme_run(
            _THEME, body, choose_theme=select_theme_angle('meal', angle)
        )
        assert result.candidate.text == _INTRO + new
        prompt = _INTRO + body
        previous = insight.Question.model_construct(
            theme=_THEME, lane='theme', question_text=prompt
        )
        assert previous.display_question_text(prompt) == _INTRO + new
        assert short._theme(_THEME, prompt, yes)
        for wrong in (
            no,
            _REASON,
            '母は調理時間を重視します。',
            '消費期限と消費期限です。',
            '調理時間です。訂正、「食費」ではなく「作りやすさ」です。',
        ):
            assert not short._theme(_THEME, prompt, wrong)


@pytest.mark.parametrize(
    'check', ['予定', '作業時間', '冷蔵庫の中身と食べる人数', '残っている食材']
)
def test_review_questions_keep_their_record_and_original_span(check):
    detail = '冷蔵庫の中身と食べる人数'
    text = _RECORD.replace(detail, check)
    item, _ = run(
        material(source(text)), ask(quote='引き受けた'), 'そうしたのはなぜですか？'
    )
    prompt = item.candidate.text
    assert prompt == _QUESTION.replace(detail, check)
    start, end = item.candidate.receipt['start'], item.candidate.receipt['end']
    if check in ('予定', '作業時間'):
        old = prompt.replace(
            '引き受けたのはなぜですか？', '引き受ける決め手になったのは何でしたか？'
        )
        assert short._decision(text, old, start, end) == (
            '母',
            '夕食作り',
            '引き受けた',
        )
    if check == '予定':
        citation = f'「{text[start:end]}」と書いていましたが、予定を確認したあと、引き受ける決め手になったのは何でしたか？'
        assert short._decision(text, citation, start, end) == ('母', '夕食作り', '引き受けた')
        assert not short._decision(text, citation.replace('予定', '食材', 1), start, end)
    assert short._decision(text, prompt, start, end) == ('母', '夕食作り', '引き受けた')
    assert not short._decision(text, prompt.replace('母', '父'), start, end)
    assert not short._decision(text, prompt, start + 1, end)
    assert short._record_reasons(prompt, _REASON) == (
        '家にある食材だけで作れそうだった',
    )
    assert not short._record_reasons(prompt.replace('夕食作り', '掃除'), _REASON)
    assert not short._record_reasons(
        prompt, '母は家にある食材だけで作れそうだったからです。'
    )


@pytest.mark.parametrize('quote', ['引き受けた', '冷蔵庫の中身と食べる人数を確認してから'])
def test_an_uninterrupted_request_and_reply_need_the_whole_decision(quote):
    text = _RECORD.replace('た。冷蔵庫', '、冷蔵庫')
    item, calls = run(material(source(text)), ask(quote=quote), 'そうしたのはなぜですか？')
    fields = calls[-1][1]['出力形式']
    assert '依頼の冒頭から返事まで' in fields['返事を含む原文']
    assert '確認した行動は動機に書きません' in fields['動機']
    assert item.candidate.text == _QUESTION
    receipt = item.candidate.receipt
    start, end = receipt['start'], receipt['end']
    assert text[start:end] == text.removesuffix('。')
    assert short._decision(text, _QUESTION, start, end) == ('母', '夕食作り', '引き受けた')
    assert not task_replies(text.replace('夕食作り', '食器洗い'))
    assert not task_replies(text.replace('食べる人数', '冷蔵庫の中身'))
    assert not task_replies(text.replace('引き受けた', '弟が引き受けた'))
