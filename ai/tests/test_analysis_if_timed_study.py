"""Helping someone study for a limited time still leaves the solution to them."""
import json
from dataclasses import replace

import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_reflection_context import RELEVANT_ANSWER, RELEVANT_ID, saved_map as saved_map  # noqa: PLC0414
from test_analysis_if_routes import EngineStatus, OWNER, if_route, packet, response, source


WISH = '娘が自分で考えられるように、算数の宿題を手伝いたい。'
LIMITS = ('娘に答えを教えたくない。', '一緒に考えられるのは15分まで。')
STEPS = (
    ('考えを聞く自分', 'どこまで自分で考えたかを聞きます。', '試した方法を一緒にたどる'),
    ('問題を読む自分', '問題文を一緒に読みます。', '最初の一歩だけ'),
    ('自分で解く自分', '相手が考えている間はそばで見守ります。', '自分で試す時間を残す'),
)


@pytest.mark.parametrize('wish, limits, minutes, topic', [
    (WISH, LIMITS, 15, '算数の宿題'),
    (WISH, (LIMITS[0], '手伝う時間は十五分以内。'), 15, '算数の宿題'),
    ('弟が一人で解けるように、数学の宿題を手伝いたい。',
     ('手伝えるのは２０分まで。', '弟に正解を教えません。'), 20, '数学の宿題'),
    ('生徒が自分で考えられるように、課題を手伝いたい。',
     ('生徒に答えを見せたくない。', '一緒に勉強できるのは30分まで。訂正、10分まで。'), 10, '課題'),
])
def test_each_way_of_helping_keeps_the_time_and_the_learners_own_work(wish, limits, minutes, topic):
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    assert prepared.messages()[0]['content'].endswith(if_route.TIMED_HELP)
    data = options(prepared, reversed(STEPS))
    for row in data['scenarios']:
        row['required_conditions'].reverse()
        row['nodes'][2]['text'] = '理解できるかは分かりません。'
        row['unmodelled_factors'] = ['集中力が続くかどうか']
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert stored['model_receipt']['raw'] == raw.raw
    assert all(s not in stored['content_text'] for s in ('自分で解く自分', '理解できる', '集中力'))
    rows = stored['safe_projection']['scenarios']
    assert len(set(row['visible_label'] for row in rows)) == 3
    for row, (_, _, focus) in zip(rows, reversed(STEPS), strict=True):
        assert [n['origin'] for n in row['nodes']] == ['OBSERVED_ANCHOR', 'SIMULATED_EXTENSION', 'UNKNOWN']
        action, unknown = [n['visible_label'] for n in row['nodes'][1:]]
        assert all(s in action for s in (wish.split('が')[0], f'{minutes}分', topic, focus))
        assert '30分' not in action and action.count('？') == 1 and action.endswith('？')
        assert all(s in stored['content_text'] for s in (action, unknown, *limits))
        assert row['required_conditions'] == list(limits)
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(limits), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-21T05:30:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
        assert '実行した記録ではありません' in saved['content_text']


@pytest.mark.parametrize('action, allowed', [
    ('娘と40分間、一緒に問題文を読みます。', False),
    ('娘と30 分間、問題文を一緒に読みます。', False),
    ('娘と１時間１５分間、問題文を一緒に読みます。', False),
    ('娘と一時間十五分間、問題文を一緒に読みます。', False),
    ('娘と15 分間、問題文を一緒に読みます。', True),
    ('娘と14時30 分から問題文を一緒に読みます。', True),
    ('娘と四十分間、問題文を一緒に読みます。', False),
    ('娘と一時間、問題文を一緒に読みます。', False),
    ('一時間後に娘と問題文を一緒に読みます。', True),
    ('娘と１時間、問題文を一緒に読みます。', False),
    ('娘と15分間、問題文を一緒に読みます。', True),
    ('40分後に娘と問題文を一緒に読みます。', True),
    ('18時40分に娘と問題文を一緒に読みます。', True),
    ('娘に答えを教えます。', False),
    ('私が娘の宿題を全部解きます。', False),
    ('妹と問題文を一緒に読みます。', False),
    ('娘が問題を解いてくれます。娘が納得します。', False),
    ('娘が考えている間に見守ります。', False),
])
def test_a_better_worded_heading_cannot_hide_an_incompatible_or_repeated_choice(action, allowed):
    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] = action
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)
    if not allowed:
        assert result.artifact is None
        if '40分間' in action:
            assert '15分以内' in result.clarification_request['prompt_private']


@pytest.mark.parametrize('limits', [
    ('妹に答えを教えたくない。', LIMITS[1]), (LIMITS[0], '前回は15分まで。'),
    (LIMITS[0], '宿題は15分で終わらせたい。'), (LIMITS[0], LIMITS[1], '外に出ない。'),
])
def test_unrelated_time_another_learner_or_additional_limits_do_not_get_a_new_reading(limits):
    prepared = if_route.prepare_if_model_request(scenario(WISH, limits))
    assert not prepared.messages()[0]['content'].endswith(if_route.TIMED_HELP)


def test_previous_multiple_condition_result_is_not_rewritten_or_lost(monkeypatch):
    request = scenario(WISH, LIMITS)
    with monkeypatch.context() as past:
        past.setattr(if_route, 'timed_study', lambda *args: None)
        old = if_route.prepare_if_model_request(request)
        raw = response(old, options(old, STEPS))
        stored = if_route.admit_if_model_response(old, raw).artifact.to_storage()
    prepared = if_route.prepare_if_model_request(request)
    assert prepared.messages() != old.messages()
    assert if_route.prepare_if_model_request(request, response=raw).messages() == old.messages()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    current = if_route.admit_if_model_response(prepared, response(prepared, options(prepared, STEPS)))
    assert stored['content_text'] != current.artifact.to_storage()['content_text']


def test_the_persons_own_option_keeps_their_words():
    option = '娘が選んだ教材を一緒に探します。'
    request = scenario(WISH, LIMITS, scenario_choices=(source('mine', option),))
    prepared = if_route.prepare_if_model_request(request)
    assert not prepared.messages()[0]['content'].endswith(if_route.TIMED_HELP)
    data = options(prepared, STEPS)
    data['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=option, source_refs=[4])
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    row = result.artifact.to_storage()['safe_projection']['scenarios'][0]
    assert row['visible_label'] == row['nodes'][1]['visible_label'] == option


@pytest.mark.parametrize('answered', [True, False])
@pytest.mark.parametrize('wish, condition, learner, topic, minutes', [
    ('息子の国語の宿題を手伝いたい。', '答えは教えたくない。一緒に考えられるのは10分まで。', '息子', '国語の宿題', 10),
    ('妹が自分で考えられるように、英語の宿題を手伝いたい。',
     '手伝えるのは25分まで。訂正、十二分だけ。妹に答えを教えない。', '妹', '英語の宿題', 12),
    ('子供の理科の課題を手伝いたい。', '子どもに答えを教えず、手伝えるのは２０分だけ。', '子供', '理科の課題', 20),
    ('生徒の社会の宿題を手伝いたい。', '手伝えるのは10分まで、答えは教えません。', '生徒', '社会の宿題', 10),
])
def test_one_field_keeps_both_limits_and_distinguishes_the_three_unknowns(
        saved_map, answered, wish, condition, learner, topic, minutes):
    base = saved_map['projection']['projection_of']
    req = scenario(wish, (condition,), base_observed_map_ref=base,
        base_route_ref=if_route.observed_route_reference(base, 'n1'),
        base_projection_json=json.dumps(saved_map['projection'], ensure_ascii=False),
        base_private_evidence_json=json.dumps(saved_map['private'], ensure_ascii=False),
        reflection_answers_json=json.dumps({RELEVANT_ID: RELEVANT_ANSWER}, ensure_ascii=False) if answered else '')
    prepared = if_route.prepare_if_model_request(req)
    assert prepared.messages()[0]['content'].endswith(if_route.TIMED_HELP)
    material = json.loads(prepared.messages()[1]['content'])
    assert [s['text'] for s in material['fields']] == [wish, condition]
    assert bool(material.get('reflection_answers')) == answered
    raw = response(prepared, options(prepared, STEPS))
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    points = (('方法を試した', '試した方法'), ('読み直したい', '読み直したい'), ('手助けを求められる', '手助けを求められる'))
    for row, (point, factor) in zip(stored['safe_projection']['scenarios'], points, strict=True):
        action, unknown = [n['visible_label'] for n in row['nodes'][1:]]
        assert all(s in action for s in (learner, topic, f'{minutes}分'))
        assert '25分' not in action and RELEVANT_ANSWER not in action and action.count('？') == 1
        assert point in unknown and factor in row['unmodelled_factors'][0]
        assert all(s in stored['content_text'] for s in (action, unknown, condition))
        assert row['required_conditions'] == [condition]
        assert [e['visible_condition_labels'] for e in row['edges']] == [[condition], []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-21T08:30:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('condition', [
    '答えは教えたくない。一緒に考えられるのは10分まで。',
    '息子に答えを教えず、手伝えるのは10分だけ。',
    '手伝えるのは40分まで。訂正、10分まで。答えを教えません。',
])
@pytest.mark.parametrize('action, ask', [
    ('問題文を一緒に読みます。40分間、隣で見守ります。', '10分以内'),
    ('問題文を一緒に読みます。最後に答えを教えます。', '答え'),
])
def test_single_field_does_not_let_a_second_sentence_override_either_limit(condition, action, ask):
    prepared = if_route.prepare_if_model_request(scenario('息子の国語の宿題を手伝いたい。', (condition,)))
    data = options(prepared, STEPS)
    data['scenarios'][1]['nodes'][1]['text'] = action
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert ask in result.clarification_request['prompt_private']


@pytest.mark.parametrize('count, own', [(1, False), (2, False), (2, True), (3, True)])
@pytest.mark.parametrize('extra', ['', '40分間、隣で見守ります。', '最後に答えを教えます。'])
def test_smaller_sets_and_mixed_sets_still_keep_the_limits_on_ai_options(count, own, extra):
    personal = '息子と一緒に辞書で言葉の意味を調べます。'
    req = scenario('息子の国語の宿題を手伝いたい。', ('答えは教えたくない。手伝えるのは10分まで。',),
                   scenario_choices=(source('mine', personal),) if own else ())
    prepared = if_route.prepare_if_model_request(replace(req, requested_candidate_count=count))
    data = packet(prepared)
    for row, (title, action, _) in zip(data['scenarios'], STEPS):
        row['label'] = title
        row['nodes'][1]['text'] = action
    if own:
        data['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=personal, source_refs=[3])
    data['scenarios'][-1]['nodes'][1]['text'] += extra
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is (EngineStatus.QUESTION_PENDING if extra else EngineStatus.GENERATED)
    if own and not extra:
        assert result.artifact.to_storage()['safe_projection']['scenarios'][0]['visible_label'] == personal


@pytest.mark.parametrize('condition', [
    '前回は、答えは教えたくない。一緒に考えられるのは10分まで。',
    '答えは教えたくない。手伝えるのは10分だけ。外では手伝えない。',
    '妹に答えを教えたくない。手伝えるのは10分だけ。',
    '答えは教えたくない。宿題は10分までに終わらせたい。',
    '答えは教えたくない。手伝えるのは10分まで。訂正、提出は12分後。',
])
def test_ambiguous_or_additional_conditions_are_not_condensed_to_two(condition):
    prepared = if_route.prepare_if_model_request(scenario('息子の国語の宿題を手伝いたい。', (condition,)))
    assert not prepared.messages()[0]['content'].endswith(if_route.TIMED_HELP)


def test_prior_time_questions_remain_readable_after_the_new_points_are_introduced(monkeypatch):
    req = scenario(WISH, LIMITS)
    with monkeypatch.context() as past:
        past.setattr(if_route, 'TIMED_HELP', if_route.TIMED_HELP_V1)
        previous = if_route.prepare_if_model_request(req)
        raw = response(previous, options(previous, STEPS))
    assert if_route.prepare_if_model_request(req, response=raw) == previous
    earlier = if_route.admit_if_model_response(previous, raw).artifact.to_storage()
    assert 'そばで待てる時間' in earlier['content_text']
    assert if_route.from_storage(earlier, authenticated_owner_scope=OWNER).to_storage() == earlier
    current = if_route.prepare_if_model_request(req)
    latest = if_route.admit_if_model_response(current, response(current, options(current, STEPS))).artifact.to_storage()
    assert 'そばで待てる時間' not in latest['content_text'] and '手助けを求められる' in latest['content_text']


@pytest.mark.parametrize("clauses, displayed", [
    (("娘に答えを教えたくない。 手伝えるのは30分じゃなくて、15分までです。",),
     ["娘に答えを教えたくない。 手伝えるのは15分までです。"]),
    (("娘に答えを教えず、 手伝えるのは30分じゃなくて、15分まで。",),
     ["娘に答えを教えず、 手伝えるのは15分まで。"]),
    (("手伝えるのは30分じゃなくて、15分まで、私は答えを教えない。",),
     ["手伝えるのは15分まで、私は答えを教えない。"]),
    (("娘に答えを教えたくない。", "手伝えるのは三十分じゃなくて、十五分まで。"),
     ["娘に答えを教えたくない。", "手伝えるのは15分まで。"]),
    (("娘に答えを教えず、手伝う時間は30分ではなく、15分だけ。",),
     ["娘に答えを教えず、手伝う時間は15分だけ。"]),
    (("一緒に考えられるのは３０分までじゃなくて１５分以内、娘に答えを教えない。",),
     ["一緒に考えられるのは15分以内、娘に答えを教えない。"]),
    (("手伝えるのは30分まで。やっぱり15分まで。娘に答えを教えない。",),
     ["手伝えるのは15分まで。娘に答えを教えない。"]),
])
def test_duration_is_the_same_in_the_three_readings_and_their_diagrams(clauses, displayed):
    import analysis_if_route_service as service

    prepared = if_route.prepare_if_model_request(scenario(WISH, clauses))
    assert prepared.messages()[0]["content"].endswith(if_route.TIMED_HELP)
    raw = response(prepared, options(prepared, STEPS))
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    content = stored["content_text"]
    assert "30分" not in content and "三十分" not in content
    assert "まだ分からないこと\n" not in content
    assert content.count("？") == 3
    clean = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    service._display_shared_conditions(clean, content)
    for row in clean["scenarios"]:
        assert row["required_conditions"] == row["edges"][0]["visible_condition_labels"] == displayed
        assert row["unmodelled_factors"] == row["frictions"] == []
        assert row["nodes"][2]["visible_label"] in content
    assert stored["safe_projection"]["scenarios"][0]["required_conditions"] == list(clauses)
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert stored["model_receipt"]["raw"] == raw.raw


@pytest.mark.parametrize("wrong", [
    "前回は手伝えるのは30分ではなく15分まで。", "妹が手伝えるのは30分ではなく15分まで。",
    "手伝えるのは30分じゃなくて15分までかもしれない。", "手伝えるのは30分じゃなくて15分まで。次は1時間。",
    "手伝えるのは30分じゃなくて0分まで。", "手伝えるのは30分ではなく15分後。",
])
def test_a_different_actor_or_date_is_not_an_updated_limit(wrong):
    assert if_route.timed_study((LIMITS[0], wrong), WISH) is None


def test_repetition_filter_leaves_an_unrelated_concern_and_historical_prose_intact():
    import analysis_if_route_service as service

    prepared = if_route.prepare_if_model_request(scenario(WISH, LIMITS))
    result = if_route.admit_if_model_response(prepared, response(prepared, options(prepared, STEPS)))
    projection = result.artifact.safe_projection(authenticated_owner_scope=OWNER)
    old = if_route._if_text(projection, original_conditions=True)
    service._display_shared_conditions(projection, old)
    assert projection["scenarios"][0]["unmodelled_factors"]
    assert "まだ分からないこと" in old
    row = projection["scenarios"][0]
    row["nodes"].insert(0, dict(row["nodes"][0], visible_label="以前の問いへの回答"))
    assert if_route.repeated_study_captions(row)
    assert row["nodes"][-1]["visible_label"] in if_route._if_text(projection)
    row["frictions"].append("私の作業をどこでいったん止めるか")
    assert not if_route.repeated_study_captions(row)
    assert "私の作業をどこでいったん止めるか" in if_route._if_text(projection)
