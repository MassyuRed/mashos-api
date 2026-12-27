"""A full-width colon after 訂正 changes only the term named by the writer."""
import pytest

from cocolon_meaning_experience_engine.cores.analysis import if_choice_commitments as commitments
from test_analysis_if_corrected_pair_terms import ACTIONS, CHOICE, EXCLUDED, OLD, TOTAL, WISH
from test_analysis_if_multiple_limits import options, scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, response, source


@pytest.mark.parametrize('limits,fare', [
    ((CHOICE, OLD + '訂正：3,000円まで。'), '交通費も含めた'),
    ((CHOICE, OLD + '修正: ３，０００円まで。'), '交通費も含めた'),
    ((CHOICE, OLD, '訂正：　' + TOTAL), '交通費も含めた'),
    ((CHOICE, OLD + '訂正:3,000円まで。修正：' + EXCLUDED), '交通費を除いた'),
])
def test_updated_total_in_each_question_and_each_edge(limits, fare):
    prepared = if_route.prepare_if_model_request(scenario(WISH, limits))
    assert prepared.messages()[0]['content'].endswith(if_route._IF_ASK_ALONG)
    packet = options(prepared, ACTIONS)
    for row in packet['scenarios']:
        row['required_conditions'].reverse()
    result = if_route.admit_if_model_response(prepared, response(prepared, packet))
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row, (_, _, target) in zip(stored['safe_projection']['scenarios'], ACTIONS, strict=True):
        act = row['nodes'][1]['visible_label']
        assert target in act and act in stored['content_text'] and act.count('？') == 1
        assert fare + '二人分の費用が3,000円以内' in act and '4,000円' not in act
        assert row['required_conditions'] == list(limits)
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(limits), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-27T04:10:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    packet['scenarios'][0]['nodes'][1]['text'] = '一人1,600円のチケットを二枚買います。'
    high = if_route.admit_if_model_response(prepared, response(prepared, packet))
    assert high.status is EngineStatus.QUESTION_PENDING and high.artifact is None
    assert '3,000円' in high.clarification_request['prompt_private']


@pytest.mark.parametrize('limit', [
    '訂正：3,000円まで。', '一人4,000円まで。修正: 3,000円まで。', OLD + '修正：一人3,000円まで。',
    OLD + '訂正：弟は3,000円まで。', OLD + '訂正：「3,000円まで」', OLD + '訂正：3,000円くらい。',
    OLD + '訂正：3,000円までかは分からない。', OLD + '訂正：', OLD + '訂正：明日は3,000円まで。',
])
def test_no_new_limit_from_an_unbound_revision(limit):
    assert commitments.pair_outing((CHOICE, limit), WISH) is None


def test_previous_display_and_its_original_receipt_remain_readable(monkeypatch):
    limits = (CHOICE, OLD + '訂正：3,000円まで。')
    original = commitments.pair_outing

    def previous(fields, intent, **kw):
        if any('訂正：' in field for field in fields):
            return None
        return original(fields, intent, **kw)

    with monkeypatch.context() as patch:
        patch.setattr(if_route, 'pair_outing', previous)
        patch.setattr(commitments, 'pair_outing', previous)
        prepared = if_route.prepare_if_model_request(scenario(WISH, limits))
        assert not prepared.messages()[0]['content'].endswith(if_route._IF_ASK_ALONG)
        old = if_route.admit_if_model_response(prepared, response(prepared, options(prepared, ACTIONS)))
        stored = old.artifact.to_storage()
    assert '3,000円' not in stored['safe_projection']['scenarios'][0]['nodes'][1]['visible_label']
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


_COST = '二人分の映画代と交通費が合計で3,000円以内か'
_INTEREST = '弟が一緒に映画を見たいかどうか'
_DATES = '弟がどの日時に都合がつくか'
_EFFORT = '複数の日程候補を整理して提示する手間'


@pytest.mark.parametrize('cost,interest,dates,effort,allowed', [
    (_COST, _INTEREST, _DATES, _EFFORT, True),
    (_COST.replace('3,000', '３０００'), _INTEREST.replace('見たい', '観たい'), _DATES, _EFFORT, True),
    (_COST.replace('3,000', '4,000'), _INTEREST, _DATES, _EFFORT, False),
    (_COST.replace('二人分', '一人分'), _INTEREST, _DATES, _EFFORT, False),
    (_COST.replace('映画', '食事'), _INTEREST, _DATES, _EFFORT, False),
    (_COST.replace('と交通費', ''), _INTEREST, _DATES, _EFFORT, False),
    (_COST, _INTEREST.replace('映画', '展覧会'), _DATES, _EFFORT, False),
    (_COST, _INTEREST.replace('弟', '友人'), _DATES, _EFFORT, False),
    (_COST, _INTEREST.replace('かどうか', 'と言った'), _DATES, _EFFORT, False),
    (_COST, _INTEREST, _DATES.replace('弟', '妹'), _EFFORT, False),
    (_COST, _INTEREST, _DATES, '弟からの返事を待つこと', False),
])
def test_compact_budget_questions_require_both_the_corrected_total_and_distinct_unknowns(
        cost, interest, dates, effort, allowed):
    limits = (CHOICE, OLD + '訂正：3,000円まで。')
    prepared = if_route.prepare_if_model_request(scenario(WISH, limits))
    data = options(prepared, ACTIONS)
    for row, detail in zip(data['scenarios'], (cost, interest, dates), strict=True):
        row['nodes'][1].update(text='週末の映画に誘う', source_refs=[1, 2])
        row['nodes'][2]['text'] = detail
        row['edges'][0]['condition_refs'] = []
    data['scenarios'][1]['frictions'] = ['相手の反応を待つ間の心理的な負担']
    data['scenarios'][2]['frictions'] = [effort]
    raw = response(prepared, data)
    result = if_route.admit_if_model_response(prepared, raw)
    if not allowed:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        return
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert stored['model_receipt']['raw'] == raw.raw
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    assert '心理的な負担' not in stored['content_text']
    for row, (_, _, focus) in zip(stored['safe_projection']['scenarios'], ACTIONS, strict=True):
        action = row['nodes'][1]['visible_label']
        assert focus in action and action in stored['content_text']
        assert '交通費も含めた二人分の費用が3,000円以内' in action
        assert [edge['visible_condition_labels'] for edge in row['edges']] == [list(limits), []]
