"""An issued prompt may disambiguate an answer but is never a source of action."""
import asyncio

import pytest

import analysis_cumulative_service as maps
from analysis_semantic_map import prepare_semantic_map
from cocolon_meaning_experience_engine.cores.analysis import short_answers as short
from cocolon_meaning_experience_engine.cores.analysis.semantic_admission import SEMANTIC_MAP_OCCURRENCE_V24_PROFILE
from cocolon_meaning_experience_engine.deep_insight_theme import THEME_EDITING_FORMS, THEME_SCENES
from test_analysis_cumulative import OWNER
from test_analysis_cumulative_model_source import sql_source  # noqa: F401
from test_analysis_merge_scoped_commitments import choice_sql_source  # noqa: F401
from test_deep_insight_reply_changes import _save_deep_answers, sql_script
from test_deep_insight_three_requests import _BOUNDARY, _QUESTION, _RECORD, _REPLY, _SAME_JOB


def _saved_short_map(choice_sql_source, monkeypatch):
    sql_script(choice_sql_source, "20261121194000_deep_insight_question_by_id.sql")
    return _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_REPLY, record_text=_RECORD, record_target=_QUESTION,
        theme_name='仕事・学び', scene='collaboration', theme_angle='boundary', theme_body=_BOUNDARY,
        answers_by_lane=[('records', '時間がなかったからです。'), ('theme', '受付までです。')])


def test_raw_decision_and_two_short_answers_retain_separate_author_evidence(choice_sql_source, monkeypatch):
    premium, call, answers = _saved_short_map(choice_sql_source, monkeypatch)
    for qid, (question, reply) in answers.items():
        result = call('deep_insight_question_by_id', p_question_id=qid)
        item = result.get('question', result)
        assert (item['question_text'], item['answer_text']) == (question, reply)
    for plan in ('premium', 'plus', 'premium'):
        assert 'code' not in choice_sql_source.query(
            'update public.profiles set subscription_tier=$2 where id=$1', [OWNER, plan])
        view = maps.map_response_for_renderer(asyncio.run(maps.ensure_map(OWNER, ensure=False)), 'semantic.v3')
        assert view['report_id'] == premium['report_id']
        assert view['content_text'] == premium['content_text']
        assert view['map_subscription_tier'] == plan
        decision, limit = view['meta']['overview']['primary_structures']
        assert decision['scope'] == 'in_this_record' and limit['scope'] == 'self_report'
        assert all(word in decision['description'] for word in ('発表', '断り', '時間がなかった'))
        assert '受付' not in decision['description'] and '時間がなかった' not in limit['description']
        assert '受付まで' in limit['description'] and '引き受けた' not in limit['description']
        nodes = {n['node_ref']: n for n in view['meta']['nodes']}
        edge, = view['meta']['edges']
        assert edge['relation_kind'] == 'CRITERION_EXPRESSION'
        assert nodes[edge['from_ref']]['title'] == '時間がなかった'
        assert nodes[edge['to_ref']]['title'] == '発表を断った'
        assert edge['explanation'] == decision['description']
        assert nodes[limit['node_refs'][0]]['node_kind'] == 'SELF_POSITION'
        remaining = answers.copy()
        for ref, node in nodes.items():
            raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=ref)
            item, = maps._project_evidence(OWNER, raw)
            assert item['version_state'] == 'CURRENT' and item['memo'] == node['explanation']
            if 'deep_insight' in item:
                question, reply = remaining.pop(item['id'])
                assert item['deep_insight'] == dict(question_text=question, answer_text=reply)
                assert question not in view['content_text']
            else:
                assert item['memo'] == _RECORD
        assert not remaining


def test_source_with_a_thought_and_explicit_action_only_uses_the_answered_action(choice_sql_source, monkeypatch):
    decision = '私は発表を断った'
    view, call, _ = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=decision, record_text='同僚から発表を頼まれた。',
        record_action=decision + '。', record_field='action',
        record_target='そのとき、何が決め手になりましたか？', theme_name='仕事・学び', scene='collaboration',
        theme_angle='boundary', theme_body=_BOUNDARY,
        answers_by_lane=[('records', '先約があったからです。'), ('theme', '相手によります。')])
    axis, = view['meta']['overview']['primary_structures']
    assert '先約があった' in axis['description'] and '発表を断り' in axis['description']
    assert '相手によります' not in view['content_text']
    edge, = view['meta']['edges']
    raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=edge['to_ref'])
    item, = maps._project_evidence(OWNER, raw)
    assert item['memo_action'] == decision + '。'
    assert item['memo'] == '同僚から発表を頼まれた。'


def test_a_guess_or_someone_elses_explanation_never_becomes_the_reason_in_the_map(choice_sql_source, monkeypatch):
    view, _, _ = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_REPLY, record_text=_RECORD, record_target=_QUESTION,
        theme_name='仕事・学び', scene='collaboration', theme_angle='boundary', theme_body=_BOUNDARY,
        answers_by_lane=[('records', '同僚の時間がなかったからかもしれません。'), ('theme', '一時間までです。')])
    axis, = view['meta']['overview']['primary_structures']
    assert axis['scope'] == 'self_report' and '一時間まで' in axis['description']
    assert '発表' not in view['content_text'] and '時間がなかった' not in view['content_text']
    assert not view['meta']['edges']


def test_exact_sources_and_answer_versions_must_still_match(choice_sql_source, monkeypatch):
    _, call, _ = _saved_short_map(choice_sql_source, monkeypatch)
    snapshot = call('analysis_cumulative_source_snapshot')
    context = call('deep_insight_candidate_context')['material']
    question, = [q for q in context['prior'] if q['lane'] == 'records']
    target, = context['records']
    answer = next(r for r in snapshot['members'] if r['original']['id'] == question['id'])
    original = next(r['original'] for r in snapshot['members'] if r['original']['id'] == target['id'])
    links = short.verified_targets(OWNER, snapshot, context)
    assert set(links) == {question['id']} and links[question['id']]['source'] == target['id']
    assert not short.verified_targets('other-owner', snapshot, context)
    receipt = question['grounding_receipt']
    for row, changes in [
        (answer['deep_insight'], dict(question_text='受付を断った理由は何でしたか？', lane='theme')),
        (answer['original'], dict(memo='先約があった。', created_at='2026-11-21T14:00:00Z')),
        (original, dict(memo=_RECORD.replace('断った', '引き受けた'), memo_action='発表を引き受けました。')),
        (target, dict(source_version='a' * 64, emlis_corrections=[{}], emlis_answered_questions=[{}],
                      action='私は発表を引き受けた。')),
        (receipt, dict(source_id=question['id'], source_version='b' * 64, start=0, end=1,
                       literal_sha256='c' * 64, field='action', focus='CONDITION', lane='theme')),
    ]:
        for key, value in changes.items():
            with monkeypatch.context() as patch:
                patch.setitem(row, key, value)
                assert not short.verified_targets(OWNER, snapshot, context), key
    for sibling, accept in [('予定表を確認した。', True), ('私は発表を引き受けた。', False),
                            ('時間に余裕があったからです。', False), ('訂正、受付は断った。', False)]:
        with monkeypatch.context() as patch:
            patch.setitem(original, 'memo_action', sibling)
            patch.setitem(target, 'action', sibling)
            assert bool(short.verified_targets(OWNER, snapshot, context)) == accept
    prepared = prepare_semantic_map(OWNER, dict(snapshot, decision_targets=links),
        prompt_version=SEMANTIC_MAP_OCCURRENCE_V24_PROFILE, primary_structures='karen.v3')
    assert 'decision_source' in prepared.material_json
    assert all(key not in prepared.material_json for key in (question['id'], target['id'], receipt['literal_sha256']))
    assert 'code' not in choice_sql_source.query('delete from public.emotions where id=$1', [target['id']])
    assert not short.verified_targets(OWNER, snapshot, call('deep_insight_candidate_context')['material'])
    assert not short.verified_targets(OWNER, call('analysis_cumulative_source_snapshot'), context)


@pytest.mark.parametrize('reason', [
    '時間がなかったかもしれません。', 'たぶん時間がなかったからです。', '私の話ではありません。',
    '人によります。', 'それです。', '受付のほうです。', '先輩は時間がなかったからです。',
    '時間がなかったからです。これは仮の話です。', '時間がなかったからではありません。',
    '「時間がなかったからです」と聞いた。', '予定が空いたからです。訂正、違います。',
])
def test_uncertain_answers_are_not_a_reason(reason):
    assert not short._reason(reason)


@pytest.mark.parametrize('theme,scene,angle,reply,expected', [
    ('仕事・学び', 'collaboration', 'boundary', '受付までです。', '受付まで'),
    ('人間関係', 'favors', 'boundary', '30分くらいです。', '30分くらい'),
    ('人間関係', 'favors', 'priority', '自分の体調です。', '自分の体調'),
    ('日々の過ごし方', 'short_day', 'boundary', '二件までです。', '二件まで'),
    ('これからのこと', 'community', 'boundary', '2回です。', '月に2回'),
])
def test_an_exact_theme_question_supplies_the_unit_never_an_accomplished_task(theme, scene, angle, reply, expected):
    question = THEME_SCENES[theme][scene] + '、' + THEME_EDITING_FORMS[theme, scene, angle]
    assert short._theme(theme, question, reply)[2] == expected
    assert not short._theme(theme, 'もしも、' + question, reply)
    for other in ('受付を引き受けた。', '場合による。', 'そのくらいです。', '相手は' + reply, reply + 'というのは違います。'):
        assert not short._theme(theme, question, other)


def test_two_people_asking_for_the_same_work_need_the_exact_question_and_span():
    quote = '会場の設営は断った'
    start, end = _SAME_JOB.index(quote), _SAME_JOB.index(quote) + len(quote)
    question = '同僚から会場の設営を頼まれたとき、断る決め手になったのは何でしたか？'
    assert short._decision(_SAME_JOB, question, start, end) == ('同僚', '会場の設営', '断った')
    for wrong in ('先輩から', '同僚からも'):
        assert not short._decision(_SAME_JOB, question.replace('同僚から', wrong), start, end)
    assert not short._decision(_SAME_JOB, question, start + 1, end)
    assert not short._decision(_SAME_JOB + '訂正、引き受けた。', question, start, end)


@pytest.mark.parametrize('reply,normalized', [
    ('時間がありませんでした。', '時間がなかった'), ('先約があって。', '先約があった'),
    ('都合が合いませんでした。', '都合が合わなかった'), ('時間がなくて', '時間がなかった'),
])
def test_reason_can_be_conversational_without_rewriting_the_answer(choice_sql_source, monkeypatch, reply, normalized):
    view, call, answers = _save_deep_answers(
        choice_sql_source, monkeypatch, quote=_REPLY, record_text=_RECORD, record_target=_QUESTION,
        theme_name='仕事・学び', scene='collaboration', theme_angle='boundary', theme_body=_BOUNDARY,
        answers_by_lane=[('records', reply), ('theme', '30分までです。')])
    decision, limit = view['meta']['overview']['primary_structures']
    assert decision['description'] == f'発表を断りました。決め手になったのは、{normalized}ことです。'
    assert limit['description'] == '無理なく引き受けられそうなのは、30分までです。'
    edge, = view['meta']['edges']
    nodes = {node['node_ref']: node for node in view['meta']['nodes']}
    source = nodes[edge['from_ref']]
    assert source['title'] == normalized and source['explanation'] == reply
    assert nodes[edge['to_ref']]['title'] == '発表を断った'
    raw = call('analysis_cumulative_evidence', p_id=view['report_id'], p_node=edge['from_ref'])
    item, = maps._project_evidence(OWNER, raw)
    assert item['memo'] == item['deep_insight']['answer_text'] == answers[item['id']][1] == reply


@pytest.mark.parametrize('reply,reason', [
    ('時間が無かったんです。', '時間がなかった'), ('時間が足りませんでした。', '時間が足りなかった'),
    ('時間が取れませんでした', '時間が取れなかった'), ('時間が取れました。', '時間が取れた'),
    ('予定がありました。', '予定があった'), ('仕事が入りました。', '仕事が入った'),
    ('予定が空きました。', '予定が空いた'), ('都合が合いました。', '都合が合った'),
    ('友達の予定が空きました。', None), ('時間がなかったからではありませんでした。', None),
    ('時間がなくて、というのは違います。', None), ('先約があっても断りませんでした。', None),
    ('たぶん時間がありませんでした。', None), ('時間がなかったんじゃなくて。', None),
    ('時間があるかもしれませんでした。', None), ('先約があって。訂正、仕事でした。', None),
])
def test_only_a_complete_explicit_short_reason_can_be_reworded(reply, reason):
    assert short._reason(reply) == reason
