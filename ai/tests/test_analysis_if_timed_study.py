"""Helping someone study for a limited time still leaves the solution to them."""
import pytest

from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, response, source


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
