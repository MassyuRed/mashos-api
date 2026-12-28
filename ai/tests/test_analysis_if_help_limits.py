"""Duration and scope are distinct even when an event volunteer offers only a little time."""
from dataclasses import replace

import pytest

from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, packet, response, source


WISH = '公民館の古本市の準備を、無理のない範囲で手伝いたい。'
TIME = '手伝えるのは３０分まで。'
SCOPE = '受付は引き受けない。'
PERSONAL = '家にある本を寄付します。'
AT_LIMIT = '会場の設営を20分手伝います。さらに10分間、片付けを手伝います。'


def propose(action, limits=(TIME, SCOPE), count=3, own=False):
    req = scenario(WISH, limits, scenario_choices=(source('mine', PERSONAL),) if own else ())
    prepared = if_route.prepare_if_model_request(replace(req, requested_candidate_count=count))
    data = packet(prepared)
    steps = (
        ('事前に確認する自分', '会場に何時に着けばよいか主催者に聞きます。', '開場の時間は分かりません。'),
        ('分担を相談する自分', '本を並べる作業の分担を相談します。', '何人で作業するかは分かりません。'),
        ('時間を区切る自分', action, 'どのくらい人手が必要かは分かりません。'),
    )
    for row, (title, step, unknown) in zip(data['scenarios'], steps[-count:], strict=True):
        row.update(label=title, frictions=['作業時間を確保すること'], unmodelled_factors=['会場の準備状況'])
        row['nodes'][1]['text'] = step
        row['nodes'][2]['text'] = unknown
    if own:
        data['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=PERSONAL, source_refs=[len(limits) + 2])
        data['scenarios'][0]['nodes'][2]['text'] = 'どんな本を受け付けているかは分かりません。'
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('count,own,limits', [
    (1, False, (TIME, SCOPE)), (2, True, (SCOPE + TIME,)),
    (3, False, (TIME.rstrip('。') + '、' + SCOPE,)), (3, True, (SCOPE, TIME)),
])
@pytest.mark.parametrize('step,ask', [
    ('会場の設営を45分間手伝います。', '30分以内'),
    ('一時間、会場の設営を手伝います。', '30分以内'),
    ('受付を20分担当します。', '受付を担当せず'),
    ('会場の設営を20分手伝います。さらに15分、片付けを手伝います。', '30分以内'),
])
def test_short_shifts_and_excess_time_are_checked_independently(step, ask, count, own, limits):
    result = propose(step, limits, count, own)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert ask in result.clarification_request['prompt_private']


@pytest.mark.parametrize('step', [
    '1時間後に、会場の設営を20分手伝います。', '14時45分に会場の設営を手伝います。',
    '受付で集合場所を尋ねます。', '受付を担当する人に場所を聞きます。',
    '受付を20分担当するのはやめます。', '会場の設営を45分手伝うのは難しいと伝えます。',
    '45分間、同僚が設営を手伝います。私は15分だけ手伝います。',
    '同僚が設営を45分手伝います。私は本を並べる作業を15分手伝います。',
    '30分だけ会場の設営を手伝います。', '1時間の休憩を取ってから会場の設営を手伝います。',
])
def test_other_helpers_start_times_breaks_and_refusals_remain_possible(step):
    assert propose(step).status is EngineStatus.GENERATED


@pytest.mark.parametrize('limit,step,allowed', [
    ('手伝えるのは一時間半まで。', '会場の設営を90分間手伝います。', True),
    ('手伝えるのは長くても三十分です。', '会場の設営を45分間手伝います。', False),
    ('長くても30分なら手伝えそうです。', '会場の設営を31分間手伝います。', False),
    ('手伝えるのは最大で30分です。', '会場の設営を30分間手伝います。', True),
    ('手伝えるのは一時間まで。訂正、最長で三十分です。', '会場の設営を31分手伝います。', False),
    ('後輩が手伝えるのは長くても30分です。', '会場の設営を45分手伝います。', True),
    ('前回は、手伝えるのは長くても30分でした。', '会場の設営を45分手伝います。', True),
    ('手伝う時間は一時間まで。', '1時間10分、設営を手伝います。', False),
    ('手伝えるのは一時間まで。訂正、三十分まで。', '会場の設営を31分手伝います。', False),
    ('前回は、手伝えるのは30分まで。', '会場の設営を45分手伝います。', True),
    ('手伝えるのは30分まで。休憩は10分まで。訂正、60分まで。', '会場の設営を45分手伝います。', False),
    ('手伝えるのは30分まで。訂正、60分まで。', '会場の設営を45分手伝います。', True),
])
def test_corrected_time_and_past_limits(limit, step, allowed):
    result = propose(step, (limit, SCOPE))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


def test_at_the_limit_both_conditions_and_the_persons_offer_survive_saved_selection():
    result = propose(AT_LIMIT, own=True)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    assert rows[0]['visible_label'] == PERSONAL
    assert rows[-1]['nodes'][1]['visible_label'] == AT_LIMIT
    assert all(row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == [TIME, SCOPE]
               for row in rows)
    assert all(part in stored['content_text'] for part in (TIME, SCOPE, PERSONAL, AT_LIMIT))
    ref = rows[-1]['scenario_ref']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref, selection_source=source('selected', ref),
        saved_at='2026-12-21T10:35:00+00:00').to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
