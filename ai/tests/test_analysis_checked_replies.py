"""Only compare a completed check with its own request and later reply."""
import json

import pytest

import test_analysis_consultation_turns as turns
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.deferred_replies import comparison, deferred_choice
from cocolon_meaning_experience_engine.cores.analysis.if_choice_commitments import work_reply_stage
from test_analysis_if_routes import EngineStatus, if_route, response, source
from test_analysis_if_two_requests import options
from test_analysis_named_contacts import OWNER, core, maps, source_snapshot

_HELD = '同僚から写真撮影を頼まれた。予定を確認したかったので、いったん返事を保留した。'
_ONE = _HELD + '翌日、予定を確認した。時間が取れたので、引き受けた。'
_TWO = _HELD + '翌日、予定を確認した。先約と重なっていたので、断った。'
_INTENT = '上司から司会を頼まれた。予定を確認したかったので、返事を保留した。翌日、予定を確認してから引き受けた。司会の準備をどう進めるか考えたい。'


@pytest.mark.parametrize('reverse', [False, True])
def test_what_was_checked_and_what_changed_in_each_setting(monkeypatch, reverse):
    rows = [(_ONE, ['仕事', '人間関係']), (_TWO, ['趣味', '人間関係'])]
    if reverse:
        rows.reverse()

    def prepare(records):
        snapshot = source_snapshot(len(records), tier='plus')
        for row, (memo, categories) in zip(snapshot['members'], rows, strict=True):
            row['original'].update(memo=memo, memo_action='', category=categories, emotions=['平穏'],
                                   emotion_details=[dict(type='平穏', strength='medium')])
        return maps.prepare_semantic_map(OWNER, snapshot, prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
                                         primary_structures='karen.v3')

    monkeypatch.setattr(turns, '_prepare', prepare)
    stored = turns._save([(text, '') for text, _ in rows], reading='deferred_replies')
    original = json.dumps(stored)
    plus, summary = map_projection_for_plan(stored, 'plus')
    premium, full = map_projection_for_plan(json.loads(original), 'premium')
    assert summary != full and json.dumps(stored) == original
    assert '仕事では、時間が取れたので引き受けました。' in summary
    assert '趣味では、先約と重なっていたので断りました。' in summary
    assert '予定を確認したかったからです。' in full
    assert '翌日、予定を確認したあと、' in full
    assert '引き受けたのは時間が取れたから' in full
    assert '断ったのは先約と重なっていたから' in full
    for graph in (plus, premium):
        assert len(graph['edges']) == 1
        for node, (memo, topics) in zip(graph['nodes'], rows, strict=True):
            assert node['title'].startswith(topics[0] + 'では')
            assert node['summary'].count('翌日、予定を確認しました。') == 1
            assert node['explanation'] == memo
    assert all(n['context'][-1] == n['summary'] for n in premium['nodes'])


def test_compact_confirmation_and_split_fields_do_not_turn_wishes_into_actions():
    first = '私は友人から受付を頼まれた。返事を保留した。翌日、勤務表を確認してから、引き受けた。'
    second = first.replace('勤務表を確認してから、引き受けた', '断った')
    pair = comparison([first, second], categories=[['仕事', '学校'], ['趣味']])
    assert pair and '勤務表を確認' in pair['flow_summaries'][0]
    assert '勤務表' not in pair['flow_summaries'][1]
    assert not any(c in str(pair) for c in ('仕事', '趣味', '学校'))
    prompt = '同僚から当番を頼まれた。勤務表を確認したかったので、返事を保留した。'
    cases = [(prompt, '翌日、勤務表を確認した。先約があったので、断った。'),
             (prompt, '翌日、勤務表を確認した。時間が取れたので、引き受けた。')]
    prepared = turns._prepare(cases)
    instructions = core.semantic_node_local_v4_wire_messages(prepared, 'PLAN')[0]['content']
    assert '同じ文でも記録番号が違えば別の依頼です。' in instructions
    saved = turns._save(cases, reading='deferred_replies')
    graph, text = map_projection_for_plan(saved, 'premium')
    assert '翌日、勤務表を確認したあと' in text
    assert [n['explanation'] for n in graph['nodes']] == [a + b for a, b in cases]


@pytest.mark.parametrize('invalid', [
    '予定を確認するつもりだった', '予定を確認したかった', '予定を確認できなかった', '同僚が予定を確認した',
    '私は予定を確認したと書いたのは誤りだった', '同僚が相談してきた', '予定を確認した。家族から別の依頼を受けた',
])
def test_check_requires_an_explicit_completed_step(invalid):
    assert not comparison([_ONE.replace('予定を確認した。', invalid + '。'), _TWO])
    field = dict(field=1, source_role='ORIGINAL_INPUT', text=_ONE)
    origins = {1: [('RECORDED', line) for line in _ONE.rstrip('。').split('。') if line != '翌日、予定を確認した']}
    assert not deferred_choice(1, {'memo': (field, _ONE)}, origins)


def test_if_prepares_the_agreed_role_with_no_new_decision_to_make():
    assert work_reply_stage(_INTENT) == 'prepare'
    compact = _INTENT.replace('返事を保留', '返事をいったん保留')
    assert work_reply_stage(compact.replace('をどう進めるか', 'の進め方を')) == 'prepare'
    assert work_reply_stage(compact.replace('司会の準備', '受付の準備')) is None
    prepared, rows = options(_INTENT, 'prepare')
    output = if_route.admit_if_model_response(prepared, response(prepared, rows))
    assert output.status is EngineStatus.GENERATED
    saved = output.artifact.to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    for row in saved['safe_projection']['scenarios']:
        ref = row['scenario_ref']
        assert row['nodes'][1]['visible_label'].count('？') == 1
        selected = if_route.save_route_intent(output.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-29T10:00:00+00:00').to_storage()
        assert if_route.from_storage(selected, authenticated_owner_scope=OWNER).to_storage() == selected
    rows['scenarios'][0]['nodes'][1]['text'] += '今回は司会を断ります。'
    assert if_route.admit_if_model_response(prepared, response(prepared, rows)).status is EngineStatus.QUESTION_PENDING
    for bad in ('引き受けたかった', '断った', '先輩が引き受けた', '引き受けた。訂正、断った'):
        assert work_reply_stage(_INTENT.replace('引き受けた', bad)) is None


def test_if_repairs_only_verified_details_and_removes_exact_copies_of_effort():
    prepared, rows = options(_INTENT, 'prepare')
    cases = (
        ('上司に「司会業務の具体的な範囲（進行時間、質疑応答の有無、資料配布など）を明確に確認する準備をする。',
         'どこまでが担当かは分かりません。', '担当の範囲を尋ねること'),
        ('必要な準備を一つずつ書き出し、木曜日の午前の予定を動かさずに取り組める隙間時間を探して準備を進める。',
         '準備にかかる時間は分かりません。', '作業ごとの時間を見積もること'),
        ('当日の流れを想像し、一度自分で通して練習する時間を見つけて準備を進める。',
         '通して練習できる時間があるかは分かりません。', '一度練習する時間'),
    )
    for row, (step, unknown, effort) in zip(rows['scenarios'], cases, strict=True):
        row['nodes'][1]['text'] = step
        row['nodes'][2]['text'] = unknown + effort + '。'
        row['frictions'] = [effort]
    factors = ['担当する範囲', '準備に必要な時間', '練習に使える時間']
    for row, factor in zip(rows['scenarios'], factors, strict=True):
        row['unmodelled_factors'] = row['nodes'][2]['unknown_reasons'] = [factor]
    rows['scenarios'].reverse()
    raw = response(prepared, rows)
    generated = if_route.admit_if_model_response(prepared, raw)
    assert generated.status is EngineStatus.GENERATED
    stored = generated.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    graph = stored['safe_projection']
    assert [row['unmodelled_factors'] for row in graph['scenarios']] == [[f] for f in reversed(factors)]
    prior = if_route._if_text(graph, original_conditions=True)
    for name in factors:
        assert name in prior.splitlines() and name not in stored['content_text'].splitlines()
    separate = json.loads(json.dumps(graph))
    separate['scenarios'][0]['unmodelled_factors'].append('担当する範囲')
    assert '担当する範囲' in if_route._if_text(separate).splitlines()
    for row, (_, unknown, effort) in zip(stored['safe_projection']['scenarios'], reversed(cases), strict=True):
        shown = row['nodes'][1]['visible_label']
        assert '「' not in shown and '司会' in shown and shown.count('？') == 1
        assert row['nodes'][2]['visible_label'] == unknown
        assert stored['content_text'].count(effort) == 1
        ref = row['scenario_ref']
        selected = if_route.save_route_intent(generated.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-29T10:00:00+00:00').to_storage()
        assert if_route.from_storage(selected, authenticated_owner_scope=OWNER).to_storage() == selected
    for wrong in ('同僚に「司会', '上司に「受付'):
        rows['scenarios'][-1]['nodes'][1]['text'] = cases[0][0].replace('上司に「司会', wrong)
        result = if_route.admit_if_model_response(prepared, response(prepared, rows))
        assert result.status is EngineStatus.QUESTION_PENDING
