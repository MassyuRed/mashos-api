"""Agreement to attend and permission to spend are independent."""
from dataclasses import replace

import pytest

from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, packet, response, source


WISH = '姉を週末の演奏会に誘いたい。'
LIMITS = ('一緒に行くかどうかは姉に任せたい。', '予算は二人で3,000円まで。')
PERSONAL = '姉に演奏会の案内を手渡します。'
AT_LIMIT = '姉が行くと答えたら、一人1,500円のチケットを二枚予約します。'


def booking(action, count=3, own=False, limits=LIMITS):
    req = scenario(WISH, limits, scenario_choices=(source('mine', PERSONAL),) if own else ())
    prepared = if_route.prepare_if_model_request(replace(req, requested_candidate_count=count))
    data = packet(prepared)
    steps = (
        ('返事を待つ自分', '姉を週末の演奏会に誘い、返事を待ちます。'),
        ('都合を聞く自分', '日程の候補を挙げ、姉の都合を聞きます。'),
        ('席を取る自分', action),
    )
    for row, (title, text) in zip(data['scenarios'], steps[-count:], strict=True):
        row.update(label=title, frictions=['姉に声をかけるタイミング'], unmodelled_factors=['演奏会の空席状況'])
        row['nodes'][1]['text'] = text
    if own:
        data['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=PERSONAL, source_refs=[4])
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('count,own', [(1, False), (2, True), (3, False), (3, True)])
@pytest.mark.parametrize('action,ask', [
    ('姉が行くと答えたら、一人1,600円のチケットを二枚予約します。', '3,000円'),
    ('姉の返事を待たずに、一人1,400円のチケットを二枚予約します。', '姉が参加するかどうか'),
])
def test_the_price_and_the_invitees_decision_apply_to_every_ai_option(count, own, action, ask):
    result = booking(action, count, own)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert ask in result.clarification_request['prompt_private']


@pytest.mark.parametrize('action,allowed', [
    ('姉が「行く」と答えたら、一人１，４０１円の席を２席予約します。交通費は200円です。', False),
    ('姉が参加するなら、一人1,400円で二人分の席を予約します。交通費は200円です。', True),
    ('姉が同意したら、定価1,800円の券が1,300円になったら二枚買います。', True),
    ('姉に確認せずに、１人１，３００円の入場券を２枚買います。', False),
    ('姉の返事を待たずに、1,300円の入場券を自分の分だけ買います。', True),
    ('姉の返事を待たずに、1,300円の入場券を二枚買うことは避けます。', True),
])
def test_corrected_total_including_travel_leaves_hypothetical_prices_and_own_seats_open(action, allowed):
    limits = (LIMITS[0] + '予算は二人で4,000円まで。訂正、交通費も含めて二人で3,000円まで。',)
    result = booking(action, limits=limits)
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)
    if not allowed:
        assert ('3,000円' if '交通費' in action else '姉が参加するかどうか') in result.clarification_request['prompt_private']


def test_booking_at_the_ceiling_keeps_the_persons_alternative_and_selected_direction():
    result = booking(AT_LIMIT, own=True)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    assert rows[0]['visible_label'] == PERSONAL
    assert rows[-1]['nodes'][1]['visible_label'] == AT_LIMIT
    assert all(row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == list(LIMITS)
               for row in rows)
    assert all(part in stored['content_text'] for part in (*LIMITS, PERSONAL, AT_LIMIT))
    ref = rows[-1]['scenario_ref']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref, selection_source=source('selected', ref),
        saved_at='2026-12-21T09:20:00+00:00').to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
