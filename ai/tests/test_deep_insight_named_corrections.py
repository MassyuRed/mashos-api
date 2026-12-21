"""Correct one explicitly named answer component, retaining the other and its evidence."""
import asyncio
from uuid import UUID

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


_MIGRATION = '20261221153000_analysis_named_answer_correction.sql'
_RECORD = '私は絵本の朗読を断った'
_LEAD = f'「{_RECORD}」と書いていましたが、'
_OLD_RECORD_Q = _LEAD + '断る決め手になったのは何でしたか？'
_RECORD_Q = _LEAD + 'そのとき、何が決め手になりましたか？'
_THEME = '日々の過ごし方'
_SCENE = 'その日の予定が急に変わったとき、'
_OLD_BODY = '用事を全部はこなせないとしたら、何を基準に優先する用事を決めますか？'
_THEME_Q = _SCENE + 'すべてを済ませる時間がなければ、どの用事を優先するかはどう決めますか？'
_REASONS = '先約があったし、準備する時間もなかったからです。'
_CHANGE = '「先約があった」ではなく「体調が悪かった」です。'
_CRITERIA = '重要度と期限です。'
_CRITERIA_CHANGE = '「期限」ではなく「相手の都合」です。'


def _exercise_length_extension(db, qid, context):
    # Test the RPC directly, before the application's answer parser. A
    # substring such as わたし must not stand in for two complete reasons.
    corrected = _REASONS + '訂正します、' + _CHANGE
    second = corrected.replace('「先約があった」', '「準備する時間もなかった」')
    allowed = [
        'あ' * 48,  # The old bound is unchanged, including non-reason text.
        _REASONS + ' ' + _CHANGE,
        second,
        second.replace('「準備する時間も', '「準備する時間が'),
        _REASONS + ' ' * 48 + _CHANGE,
    ]
    excluded = [
        'わたしは朗読を断る事情をここに書きます。訂正します、「朗読を断る事情」ではなく「体調が悪かった」です。',
        'わたし、準備する時間もなかったからです。訂正します、「準備する時間もなかった」ではなく「体調が悪かった」です。',
        '先約があったし、先約もなかったからです。訂正します、「先約があった」ではなく「準備する時間がなかった」です。',
        corrected.replace('「先約があった」', '「約束があった」'),
        corrected.replace('「先約があった」', '「先約」'),
        corrected.replace('体調が悪かった', '先約があった'),
        corrected.replace('体調が悪かった', '準備する時間があった'),
        corrected.replace('体調が悪かった', '同僚は体調が悪かった'),
        corrected.replace('体調が悪かった', '調子が悪かったかもしれない'),
        corrected.replace('準備する時間も', '同僚は準備する時間も'),
        corrected.replace('たし、', 'たし、経験がなかったし、'),
        corrected + '訂正、取り消します。',
    ]
    assert [len(allowed[i]) for i in (0, 1, -1)] == [48, 49, 96]
    assert all(49 <= len(text) <= 96 for text in excluded)
    _execute(db, 'begin')
    try:
        for text in allowed + excluded:
            _execute(db, 'update public.deep_insight_questions set answer_text=$2 where id=$1', qid, text)
            got = context()
            if text in allowed:
                assert [row['answer_text'] for row in got['prior']] == [text]
                if len(text) > 48:
                    assert short._answer_reasons(text)
            else:
                assert got == dict(prior=[], records=[]), text
    finally:
        _execute(db, 'rollback')


@pytest.mark.parametrize('earlier,marker', [(False, ''), (True, '訂正、')])
def test_both_named_corrections_survive_saving_and_switching_plans(choice_sql_source, monkeypatch, earlier, marker):
    sql_script(choice_sql_source, '20261121194000_deep_insight_question_by_id.sql')

    def migrate(db, call, answers):
        qid, = [key for key, (_, reply) in answers.items() if reply == explanation]

        def context():
            return call('analysis_deep_insight_answer_context', p_question_ids=[qid])

        before = context()
        assert bool(before['prior']) == (len(explanation) <= 48)
        sql_script(db, _MIGRATION)
        migrated = context()
        assert migrated['prior'][0]['answer_text'] == explanation
        sql_script(db, _MIGRATION)
        assert context() == migrated
        sql_script(db, '../rollback/' + _MIGRATION)
        assert context() == before
        sql_script(db, _MIGRATION)
        assert context() == migrated
        if not earlier:
            return
        _exercise_length_extension(db, qid, context)
        assert context() == migrated
        query = 'select public.analysis_deep_insight_answer_context($1,$2) as result'
        empty = dict(prior=[], records=[])
        for role in ('anon', 'authenticated'):
            assert db.query(query, [OWNER, [qid]], role)['code'] == '42501'
        assert db.query(query, [str(UUID(int=932)), [qid]], 'service_role')['rows'] == [dict(result=empty)]
        assert call('analysis_deep_insight_answer_context', p_question_ids=[qid] * 41) == empty
        for stmt, params in [
                ("update public.profiles set subscription_tier='free' where id=$1", [OWNER]),
                ('update public.emotions set is_secret=true where user_id=$1', [OWNER]),
                ("update public.emotions set memo='別の記録。' where user_id=$1", [OWNER]),
                ("update public.deep_insight_questions set answer_text=$2 where id=$1", [qid, 'あ' * 49]),
                ("update public.deep_insight_questions set answer_text=$2 where id=$1", [qid, 'あ' * 46 + explanation])]:
            _execute(db, 'begin')
            try:
                _execute(db, stmt, *params)
                assert context() == empty
            finally:
                _execute(db, 'rollback')
        assert context() == migrated
        for qid, (prompt, reply) in answers.items():
            old = {_RECORD_Q: _OLD_RECORD_Q, _THEME_Q: _SCENE + _OLD_BODY}[prompt]
            _execute(db, 'update public.deep_insight_questions set question_text=$1, text_key=$2 where user_id=$3 and id=$4',
                     old, _text_key(_normal(old)), OWNER, qid)
            answers[qid] = (old, reply)

    explanation = _REASONS + marker + _CHANGE
    priority = _CRITERIA + marker + _CRITERIA_CHANGE
    saved, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_RECORD, record_target=_RECORD_Q,
        theme_name=_THEME, scene='changed_plans', theme_body=_OLD_BODY,
        answers_by_lane=[('records', explanation), ('theme', priority)], before_map=migrate)
    assert THEME_DISPLAY_WORDING_CORRECTIONS[_THEME, _SCENE + _OLD_BODY] == _THEME_Q
    assert set(answers.values()) == {(_OLD_RECORD_Q if earlier else _RECORD_Q, explanation),
                                     (_SCENE + _OLD_BODY if earlier else _THEME_Q, priority)}
    for tier in ('plus', 'premium'):
        _execute(choice_sql_source, 'update public.profiles set subscription_tier=$2 where id=$1', OWNER, tier)
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['map_subscription_tier'] == tier and view['report_id'] == saved['report_id']
        choice, preference = view['meta']['overview']['primary_structures']
        assert choice['description'] == '絵本の朗読を断りました。理由は、体調が悪かったことと、準備する時間がなかったことです。'
        assert preference['description'] == '優先する用事を選ぶ基準は「重要度と相手の都合」です。'
        assert choice['description'] in view['content_text'] and preference['description'] in view['content_text']
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert edge['explanation'] == choice['description']
        assert nodes[edge['to_ref']]['explanation'] == _RECORD + '。'
        assert nodes[edge['from_ref']]['title'] == '体調が悪かったことと、準備する時間がなかったこと'
        labels = view['content_text'] + ''.join(n['title'] for n in nodes.values())
        assert '先約' not in labels and '期限' not in labels
        for ref, expected in ((edge['from_ref'], explanation), (preference['node_refs'][0], priority)):
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            q, original = answers[item['id']]
            assert expected == original == nodes[ref]['explanation']
            assert item['deep_insight'] == dict(question_text=q, answer_text=expected)
            saved_question = call('deep_insight_question_by_id', p_question_id=item['id'])
            assert saved_question.get('question', saved_question)['answer_text'] == expected


def test_only_the_named_fact_changes_and_a_whole_replacement_still_replaces_everything():
    another = '「準備する時間もなかった」じゃなくて、「仕事が入った」です。'
    assert short._answer_reasons(_REASONS + another) == ('先約があった', '仕事が入った')
    assert short._answer_reasons(_REASONS + _CHANGE + another) == ('体調が悪かった', '仕事が入った')
    assert short._answer_reasons(_REASONS + _CHANGE + '訂正、経験がなかったからです。') == ('経験がなかった',)
    assert short._answer_reasons('日程が合ったし、時間もあったからです。「日程が合った」ではなく「予定が空いた」です。') == (
        '予定が空いた', '時間があった')
    parts = [('RECORDED', _REASONS), ('RECORDED', _CHANGE)]
    allowed = ('RECORDED',)
    assert short._covered_answer(_REASONS + _CHANGE, parts, allowed)
    for subset in (parts[:1], parts[1:], parts[::-1]):
        assert not short._covered_answer(_REASONS + _CHANGE, subset, allowed)


@pytest.mark.parametrize('change', [
    '「予定があった」ではなく「体調が悪かった」です。',
    '「先約があった」ではなく「同僚は体調が悪かった」です。',
    '「先約があった」ではなく「体調が悪かったかもしれない」です。',
    '「先約があった」ではなく「準備する時間があった」です。',
    '「先約があった」ではなく「体調が悪かった」ではありません。',
    _CHANGE + _CHANGE,
    _CHANGE + '訂正、取り消します。',
])
def test_quoted_replacement_requires_one_current_match_and_a_new_fact(change):
    assert not short._answer_reasons(_REASONS + change)


def test_criteria_do_not_use_a_stale_term_or_a_different_question():
    edited = _CRITERIA + _CRITERIA_CHANGE
    assert short._theme(_THEME, _THEME_Q, edited)[2] == '重要度と相手の都合'
    assert not short._theme(_THEME, _THEME_Q, edited + _CRITERIA_CHANGE)
    assert not short._theme(_THEME, _THEME_Q, edited.replace('相手の都合', '重要度'))
    assert not short._theme(_THEME, _THEME_Q, edited.replace('相手の都合', '体調が悪かった'))
    assert not short._theme(_THEME, _THEME_Q, _CRITERIA_CHANGE)
    assert not short._theme(_THEME, 'たとえば、' + _THEME_Q, edited)
