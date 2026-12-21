"""A change to one term cannot silently change a different part of a joint budget."""
import pytest

from test_analysis_if_outing_budget import CHOICE, STEPS, WISH
from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import if_route, EngineStatus, response, source, OWNER

INCLUDED = '交通費も予算に含める。'
EXCLUDED = '交通費は予算に含めない。'
TOTAL = '二人で3,000円まで。'
OLD = '交通費も含めて二人で4,000円まで。'
ACTIONS = (
    ('先に費用を調べる自分', '弟を週末の映画に誘う前に、二人分の費用を調べます。', '無理のない金額'),
    ('一緒に行きたい気持ちを伝える自分', '弟に、都合が合えば一緒に週末の映画に行きたいと伝えます。', '気持ちを伝える'),
    ('日程の候補を出して相談する自分', '週末の映画に行ける日程の候補を挙げ、弟の都合を聞きます。', '候補を用意'),
)


@pytest.mark.parametrize('conditions, fare', [
    ((OLD + '訂正、３，０００円まで。', CHOICE), '交通費も含めた'),
    ((CHOICE, OLD + '訂正、二人で3,000円まで。'), '交通費も含めた'),
    ((CHOICE, OLD + '訂正、予算は全部で三千円まで。'), '交通費も含めた'),
    ((CHOICE, TOTAL, EXCLUDED + '訂正、' + INCLUDED), '交通費も含めた'),
    (('二人で2,500円まで。', INCLUDED, CHOICE, '訂正、' + TOTAL), '交通費も含めた'),
    ((CHOICE, OLD + '修正、3,000円まで。', '訂正、' + EXCLUDED), '交通費を除いた'),
])
def test_only_the_corrected_term_changes_in_all_three_steps(conditions, fare):
    prepared = if_route.prepare_if_model_request(scenario(WISH, conditions))
    assert prepared.messages()[0]['content'].endswith(if_route._IF_ASK_ALONG)
    data = options(prepared, ACTIONS)
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    store = result.artifact.to_storage()
    assert if_route.from_storage(store, authenticated_owner_scope=OWNER).to_storage() == store
    for row, (_, _, focus) in zip(store['safe_projection']['scenarios'], ACTIONS, strict=True):
        step = row['nodes'][1]['visible_label']
        assert focus in step and fare + '二人分の費用が3,000円以内' in step and step.endswith('？')
        assert '4,000円' not in step and '2,500円' not in step
        assert step in store['content_text']
        assert row['required_conditions'] == list(conditions)
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(conditions), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-21T04:40:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    for action, allowed in (('一人1,500円のチケットを二枚買います。', True),
                            ('一人1,600円のチケットを二枚買います。', False),
                            ('弟の返事を待たずに、二人分のチケットを買います。', False)):
        data['scenarios'][0]['nodes'][1]['text'] = action
        result = if_route.admit_if_model_response(prepared, response(prepared, data))
        assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)
        if not allowed:
            assert ('3,000円' if '円' in action else '弟') in result.clarification_request['prompt_private']


@pytest.mark.parametrize('action', [
    '一人1,400円のチケットを二枚買います。交通費は500円です。',
    '一人1,400円のチケットを二枚買います。交通費に500円払います。',
    '交通費500円と2,800円のチケットを買います。',
    '交通費を除いて、二人で3,000円にします。',
])
def test_total_counts_only_the_costs_the_person_included(action):
    for first, last in ((INCLUDED, EXCLUDED), (EXCLUDED, INCLUDED)):
        prepared = if_route.prepare_if_model_request(scenario(WISH, (TOTAL, CHOICE, first + '訂正、' + last)))
        data = options(prepared, STEPS)
        data['scenarios'][0]['nodes'][1]['text'] = action
        result = if_route.admit_if_model_response(prepared, response(prepared, data))
        if last == INCLUDED:
            assert result.status is EngineStatus.QUESTION_PENDING
            assert '交通費も含めて合計で3,000円' in result.clarification_request['prompt_private']
        else:
            assert result.status is EngineStatus.GENERATED, result.reason_codes


@pytest.mark.parametrize('condition', [
    '一人3,000円まで。訂正、2,500円まで。', '訂正、3,000円まで。',
    OLD + '二人で3,000円まで。', OLD + '訂正、一人3,000円まで。',
    TOTAL + INCLUDED + EXCLUDED, '前回は二人で3,000円まで。',
])
def test_ambiguous_or_per_person_prices_do_not_trigger_the_pair_display(condition):
    prepared = if_route.prepare_if_model_request(scenario(WISH, (CHOICE, condition)))
    assert not prepared.messages()[0]['content'].endswith(if_route._IF_ASK_ALONG)


def test_condition_order_comes_from_the_person_even_if_the_proposal_swaps_the_fields():
    conditions = ['二人で2,500円まで。', INCLUDED, CHOICE, '訂正、' + TOTAL]
    prepared = if_route.prepare_if_model_request(scenario(WISH, conditions))
    data = options(prepared, ACTIONS)
    for row in data['scenarios']:
        row['required_conditions'].reverse()
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row in stored['safe_projection']['scenarios']:
        assert row['required_conditions'] == conditions
        assert row['edges'][0]['visible_condition_labels'] == conditions
        assert '交通費も含めた二人分の費用が3,000円以内' in row['nodes'][1]['visible_label']


def test_saving_under_the_earlier_reading_does_not_rewrite_the_old_words(monkeypatch):
    prepared = if_route.prepare_if_model_request(scenario(WISH, (CHOICE, OLD + '訂正、' + TOTAL)))
    raw = response(prepared, options(prepared, ACTIONS))
    original = if_route.pair_outing
    with monkeypatch.context() as previous:
        previous.setattr(if_route, '_INVITATION_TERMS', if_route._INVITATION_TOTAL)
        previous.setattr(if_route, 'pair_outing', lambda limits, intent: original(limits, intent, legacy=True))
        earlier = if_route.admit_if_model_response(prepared, raw).artifact.to_storage()
    current = if_route.admit_if_model_response(prepared, raw).artifact.to_storage()
    assert earlier['model_receipt'] == current['model_receipt']
    assert '交通費も含めた' not in earlier['safe_projection']['scenarios'][0]['nodes'][1]['visible_label']
    assert '交通費も含めた' in current['safe_projection']['scenarios'][0]['nodes'][1]['visible_label']
    assert if_route.from_storage(earlier, authenticated_owner_scope=OWNER).to_storage() == earlier


@pytest.mark.parametrize('invitation, timing, effort, allowed', [
    ('弟が一緒に来たいかどうか', '弟がどの日程に合うか', '日程を整理する手間', True),
    ('弟が映画に行くかどうか', '弟がどの日程で映画を見られるか', '日程を提示する手間', True),
    ('弟が一緒に参加したいかどうか', '弟の都合が合うかどうか', '複数の日程候補を提示する手間', True),
    ('弟が一緒に参加したいかどうか', '弟の都合が合うかどうか', '返事を待つこと', False),
    ('弟が一緒に参加したいかどうか', '弟がどの日程で展覧会を見られるか', '日程を整理する手間', False),
    ('妹が一緒に来たいかどうか', '弟がどの日程に合うか', '日程を整理する手間', False),
    ('弟が一緒に参加したいと答えた', '弟の都合が合うかどうか', '日程を提示する手間', False),
])
def test_short_outing_names_need_matching_open_questions_and_a_distinct_basis(invitation, timing, effort, allowed):
    conditions = [CHOICE, OLD + '訂正、3,000円まで。']
    prepared = if_route.prepare_if_model_request(scenario(WISH, conditions))
    data = options(prepared, ACTIONS)
    for row, detail in zip(data['scenarios'], ('映画代と交通費が予算内か', invitation, timing), strict=True):
        row['nodes'][1]['text'] = '週末の映画に誘う'
        row['nodes'][2]['text'] = detail
        row['unmodelled_factors'] = ['弟が映画に興味があるかどうか']
    data['scenarios'][1]['frictions'] = ['反応を待つ間の不安']
    data['scenarios'][2]['frictions'] = [effort]
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    if not allowed:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        return
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert all(term not in stored['content_text'] for term in ('不安', '興味', invitation, timing))
    for row in stored['safe_projection']['scenarios']:
        assert '交通費も含めた二人分の費用が3,000円以内' in row['nodes'][1]['visible_label']
        assert row['edges'][0]['visible_condition_labels'] == conditions
