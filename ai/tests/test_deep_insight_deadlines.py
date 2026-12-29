"""Distinguish a deadline for this one reply from the usual way of choosing what goes first."""
import asyncio
from uuid import UUID

import analysis_cumulative_service as maps
import api_deep_insight as insight
import pytest
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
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
_LEAD = '締め切りの近い作業がいくつか重なったとき、'
_OLD = '何を目安に、最初に取りかかる作業を選びますか？'
_NEW = 'どの作業から始めるか、何を基準に決めますか？'
_CHANGE = 'どんなことが起きたら、作業に取りかかる順番を変えますか？'
_ORDER = 'どんな事情があれば、作業の順番を変えますか？'
_RECORD = '後輩から会議資料の確認を頼まれた。会議資料の枚数と提出期限を確認してから引き受けた。'
_QUESTION = '後輩から会議資料の確認を頼まれ、枚数と提出期限を確かめたあと、引き受けたのはなぜですか？'
_BEFORE = '後輩から会議資料の確認を頼まれ、枚数と提出期限を確かめたあと、引き受ける決め手になったのは何でしたか？'
_REASON = '自分の作業が早く終わったからです。訂正、「自分の作業が早く終わった」ではなく「提出期限までに確認できそうだった」です。'
_BRIEF = '自分の作業が早く終わったからです。訂正、提出期限までに確認できそうだったからです。'
_CRITERIA = '提出期限と作業量です。訂正、「作業量」ではなく「作業にかかる時間」です。'
_CONDITION = '締め切りが延びたときです。訂正、「締め切りが延びたとき」ではなく「締め切りが早まったとき」です。'


_MIGRATION = '20261229103800_analysis_review_answer_correction.sql'


def _verify_correction_migration(db, call, answers):
    qid, = [qid for qid, (_, answer) in answers.items() if answer == _REASON]
    empty = {'prior': [], 'records': []}

    def context():
        return call('analysis_deep_insight_answer_context', p_question_ids=[qid])

    sql_script(db, '20261221153000_analysis_named_answer_correction.sql')
    assert context() == empty
    sql_script(db, _MIGRATION)
    migrated = context()
    assert len(migrated['records']) == 1 and migrated['prior'][0]['answer_text'] == _REASON
    sql_script(db, _MIGRATION)
    assert context() == migrated
    sql_script(db, '../rollback/' + _MIGRATION)
    assert context() == empty
    sql_script(db, _MIGRATION)
    query = 'select public.analysis_deep_insight_answer_context($1,$2) as result'
    for role in ('anon', 'authenticated'):
        assert db.query(query, [OWNER, [qid]], role)['code'] == '42501'
    assert db.query(query, [str(UUID(int=241)), [qid]], 'service_role')['rows'] == [{'result': empty}]
    assert call('analysis_deep_insight_answer_context', p_question_ids=[qid]*41) == empty
    for query, params in [
        ("update public.profiles set subscription_tier='free' where id=$1", [OWNER]),
        ('update public.emotions set is_secret=true where user_id=$1', [OWNER]),
        ("update public.emotions set memo='別の記録です。' where user_id=$1", [OWNER]),
        ('update public.deep_insight_questions set question_text=$2 where id=$1',
         [qid, _QUESTION.replace('会議資料の確認', '掃除')]),
    ]:
        _execute(db, 'begin')
        try:
            _execute(db, query, *params)
            assert context() == empty
        finally:
            _execute(db, 'rollback')

    first = '自分の作業が早く終わった'
    last = '提出期限までに確認できそうだった'
    limit = _REASON.replace('訂正、', ' '*(96-len(_REASON))+'訂正、')
    invalid = [
        _REASON.replace(f'「{first}」', '「自分の仕事が終わっていた」'),
        _REASON.replace(last, first),
        _REASON.replace(last, '後輩が' + last),
        _REASON.replace(last, '提出期限までに確認できるかもしれない'),
        _REASON.replace('。訂正、', '。取り消し。訂正、'),
        _REASON + '訂正、やはり違います。',
        limit.replace('訂正、', ' 訂正、'),
    ]
    assert len(limit) == 96 and len(invalid[-1]) == 97
    assert all(len(text) > 48 for text in invalid)
    _execute(db, 'begin')
    try:
        for text in [limit, *invalid]:
            _execute(db, 'update public.deep_insight_questions set answer_text=$2 where id=$1', qid, text)
            if text == limit:
                assert context()['prior'][0]['answer_text'] == text
            else:
                assert context() == empty
    finally:
        _execute(db, 'rollback')
    assert context() == migrated


@pytest.mark.parametrize('angle, draft, prompt, answer, expected, excluded', [
    ('priority', _OLD, _NEW, _CRITERIA, 'どの作業から始めるかを決める目安は「提出期限と作業にかかる時間」です。', '作業量'),
    ('change', _CHANGE, _ORDER, _CONDITION, '作業の順番を変えるのは「締め切りが早まったとき」です。', '延びた'),
])
def test_two_corrected_answers_and_their_original_questions(choice_sql_source, monkeypatch,
                                                              angle, draft, prompt, answer, expected, excluded):
    db = choice_sql_source
    sql_script(db, '20261121194000_deep_insight_question_by_id.sql')
    explanation = _REASON if angle == 'priority' else _BRIEF
    saved, call, answers = _save_deep_answers(
        db, monkeypatch, quote='引き受けた', record_text=_RECORD, record_target=_QUESTION,
        scene='deadlines', theme_name=_THEME, theme_angle=angle, theme_body=draft,
        answers_by_lane=[('records', explanation), ('theme', answer)],
        before_map=_verify_correction_migration if explanation == _REASON else None)
    for tier in ('plus', 'premium'):
        _execute(db, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['map_subscription_tier'] == tier and view['report_id'] == saved['report_id']
        decision, preference = view['meta']['overview']['primary_structures']
        assert decision['description'] == '枚数と提出期限を確かめたあと、会議資料の確認を引き受けました。提出期限までに確認できそうだったからです。'
        assert preference['description'] == expected
        assert decision['scope'] == 'in_this_record' and preference['scope'] == 'self_report'
        assert all(s['description'] in view['content_text'] for s in (decision, preference))
        edge, = view['meta']['edges']
        ref, = preference['node_refs']
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        assert edge['explanation'] == decision['description']
        assert '確認できそうだった' in nodes[edge['from_ref']]['title']
        assert expected.split('「')[1].split('」')[0] in nodes[ref]['title']
        assert not any(s in view['content_text'] for s in (excluded, '早く終わった', '確認できました'))
        for node, qa in ((edge['from_ref'], (_QUESTION, explanation)), (ref, (_LEAD + prompt, answer))):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=node)
            item, = maps._project_evidence(OWNER, raw)
            assert answers[item['id']] == qa
            assert item['deep_insight'] == {'question_text': qa[0], 'answer_text': qa[1]}


@pytest.mark.parametrize('angle, old, new, yes, no', [
    ('priority', _OLD, _NEW, _CRITERIA, _CONDITION),
    ('change', _CHANGE, _ORDER, _CONDITION, _CRITERIA),
])
def test_old_and_new_questions_preserve_angle(angle, old, new, yes, no):
    for body in (old, new):
        q, _ = theme_run(_THEME, body, choose_theme=select_theme_angle('deadlines', angle))
        assert q.candidate.text == _LEAD + new
        prompt = _LEAD + body
        saved = insight.Question.model_construct(theme=_THEME, lane='theme', question_text=prompt)
        assert saved.display_question_text(prompt) == q.candidate.text
        assert short._theme(_THEME, prompt, yes)
        for wrong in (no, _REASON, '後輩は提出期限です。', '30分です。', '作業量と作業量です。',
                      '作業量です。訂正、「緊急度」ではなく「重要度」です。'):
            assert not short._theme(_THEME, prompt, wrong)


@pytest.mark.parametrize('doc', ['会議資料', '研修資料'])
def test_legacy_exact_reply_retains_its_owner_and_uncertain_outcome(doc):
    text = _RECORD.replace('会議資料', doc)
    issued, _ = run(material(source(text)), ask(quote='引き受けた'), 'そうしたのはなぜですか？')
    candidate = issued.candidate
    assert candidate.text == _QUESTION.replace('会議資料', doc)
    start, end = candidate.receipt['start'], candidate.receipt['end']
    for older in (_BEFORE, _BEFORE.replace('枚数と提出期限を確かめた', '会議資料の枚数と提出期限を確認した'), _QUESTION):
        prompt = older.replace('会議資料', doc)
        assert short._decision(text, prompt, start, end) == ('後輩', doc + 'の確認', '引き受けた')
        assert not short._decision(text, prompt.replace('後輩', '同僚'), start, end)
        assert not short._decision(text, prompt, start + 1, end)
        assert short._record_reasons(prompt, _REASON) == ('提出期限までに確認できそうだった',)
        assert not short._record_reasons(prompt.replace(doc + 'の確認', '掃除'), _REASON)
        assert not short._record_reasons(prompt, '後輩が提出期限までに確認できそうだったからです。')
        assert not short._record_reasons(prompt, _REASON.replace('「自分の作業が早く終わった」', '「自分の仕事が終わっていた」'))


def test_named_replacement_can_only_restate_the_whole_prior_reason_for_this_review():
    old, _, last = _REASON.partition('。')
    allowed = ('RECORDED',)
    assert short._covered_answer(_REASON, [('RECORDED', last)], allowed, _QUESTION)
    assert short._covered_answer(_REASON, [('RECORDED', old+'。'), ('RECORDED', last)], allowed, _QUESTION)
    assert not short._covered_answer(_REASON, [('RECORDED', old+'。')], allowed, _QUESTION)
    assert not short._covered_answer(_REASON, [('RECORDED', last)], allowed, _LEAD + _NEW)
    assert not short._covered_answer(_REASON, [('PERSON_WISH', last)], allowed, _QUESTION)
    changed = _REASON.replace('早く終わった', '終わっていた', 1)
    assert not short._covered_answer(changed, [('RECORDED', last)], allowed, _QUESTION)
