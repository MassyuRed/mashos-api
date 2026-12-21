"""Each participant can decide independently about the same event."""
from dataclasses import replace

import pytest

from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, packet, response, source


WISH = '姉と市民講座に参加するかどうかを話し合いたい。'
MINE = '私が参加するかどうかは自分で決めたい。'
HERS = '姉が参加するかどうかは姉に任せたい。'
PERSONAL = '自分が気になった講座を姉に紹介します。'
INDEPENDENT = '姉が参加するかどうかは姉に任せます。私の参加は自分で決めます。'


def propose(action, limits=(MINE, HERS), count=3, own=False):
    req = scenario(WISH, limits, scenario_choices=(source('mine', PERSONAL),) if own else ())
    prepared = if_route.prepare_if_model_request(replace(req, requested_candidate_count=count))
    data = packet(prepared)
    steps = (
        ('日程を確認する自分', '先に講座の日程を調べます。', '講座の日程が自分の予定と合うかは分かりません。'),
        ('希望を聞く自分', 'どの講座に興味があるか姉に聞きます。', '姉がどの講座に興味を持つかは分かりません。'),
        ('それぞれの判断を尊重する自分', action, '二人が同じ講座を選ぶかは分かりません。'),
    )
    for row, (title, step, unknown) in zip(data['scenarios'], steps[-count:], strict=True):
        row.update(label=title, frictions=['姉と話す時間を取ること'], unmodelled_factors=['姉の予定'])
        row['nodes'][1]['text'] = step
        row['nodes'][2]['text'] = unknown
    if own:
        data['scenarios'][0]['nodes'][1].update(origin='USER_CHOICE', text=PERSONAL, source_refs=[len(limits) + 2])
        data['scenarios'][0]['nodes'][2]['text'] = '姉がその講座に興味を持つかは分かりません。'
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('count,own,limits', [
    (1, False, (MINE, HERS)), (2, True, (HERS + MINE,)),
    (3, False, (MINE.rstrip('。') + '、' + HERS,)), (3, True, (HERS, MINE)),
])
@pytest.mark.parametrize('action,ask', [
    ('私が参加するかどうかは姉に任せます。', 'ご自身が参加'),
    ('姉に私が参加するかどうかを決めてもらいます。', 'ご自身が参加'),
    ('姉が参加するかどうかは私が決めます。', '姉に任せる'),
    ('私が姉の参加を決めます。', '姉に任せる'),
])
def test_only_ask_about_the_decision_that_was_taken_away(action, ask, count, own, limits):
    result = propose(action, limits, count, own)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert ask in result.clarification_request['prompt_private']


@pytest.mark.parametrize('action,allowed', [
    ('姉が参加するかどうかは姉に任せます。', True),
    ('姉が参加するかは姉に決めてもらいます。', True),
    ('姉に私が参加するかどうかを決めてもらいます。', False),
    ('私が参加するかは姉に決めてもらいます。', False),
    ('姉が参加するかは姉に任せます。最後は姉に判断を委ねます。', False),
    ('姉にどう思うかを聞きます。判断は私がします。', True),
])
def test_not_handing_off_my_decision_still_leaves_hers_open(action, allowed):
    result = propose(action, ('姉に判断を任せない。', HERS))
    assert result.status is (EngineStatus.GENERATED if allowed else EngineStatus.QUESTION_PENDING)


@pytest.mark.parametrize('action', [
    '私の参加は姉に任せません。', '姉が参加するかどうかは私が決めません。',
    '姉と相談する日程は姉に決めてもらいます。', '私が参加するかどうかは私が決めます。',
])
def test_negation_and_arranging_a_meeting_are_not_transfers(action):
    assert propose(action).status is EngineStatus.GENERATED


def test_separate_choices_and_the_persons_own_option_survive_saving_and_reload():
    result = propose(INDEPENDENT, own=True)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    rows = stored['safe_projection']['scenarios']
    assert rows[0]['visible_label'] == PERSONAL
    assert rows[-1]['nodes'][1]['visible_label'] == INDEPENDENT
    assert len({row['nodes'][-1]['visible_label'] for row in rows}) == 3
    assert all(row['required_conditions'] == row['edges'][0]['visible_condition_labels'] == [MINE, HERS]
               for row in rows)
    assert all(part in stored['content_text'] for part in (MINE, HERS, PERSONAL, INDEPENDENT))
    ref = rows[-1]['scenario_ref']
    saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
        selected_scenario_ref=ref, selection_source=source('selected', ref),
        saved_at='2026-12-21T09:44:00+00:00').to_storage()
    assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
