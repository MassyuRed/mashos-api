"""Shared framing belongs to all choices. The evidence stays on each edge."""
from copy import deepcopy

import pytest
from cocolon_meaning_experience_engine.cores.analysis.source_adapter import commitment
from test_analysis_if_invitation_reply_day import propose
from test_analysis_if_invitation_return import DINNER
from test_analysis_if_routes import OWNER, if_route, source

_LIMITS = ('今日中に返信する。', '午後9時半までに自宅に着きます。')


def test_read_the_scene_once_without_detaching_any_graph_from_its_conditions():
    stored = propose(_LIMITS, wish=DINNER).artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    body = stored['content_text']
    assert all(body.count(term) == 1 for term in _LIMITS)
    assert 'この想定に含めていないこと' not in body
    rows = stored['safe_projection']['scenarios']
    assert len(rows) == 3
    for row in rows:
        anchor, choice, unknown = [n['visible_label'] for n in row['nodes']]
        assert body.count(anchor) == 1 and choice in body and unknown in body
        assert '午後9時半' in choice and '今日中' in choice and choice.count('？') == 1
        assert 'まだ分かりません。' in unknown and row['unmodelled_factors'][0] in unknown
        assert row['unmodelled_factors'][0] not in body.splitlines()
        assert row['edges'][0]['visible_condition_labels'] == list(_LIMITS)
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result_from(stored), authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-27T04:00:00+00:00').to_storage()
        assert result_from(saved).to_storage() == saved


def result_from(payload):
    return if_route.from_storage(payload, authenticated_owner_scope=OWNER)


def test_a_different_condition_stays_with_its_own_choice():
    projection = deepcopy(propose(_LIMITS, wish=DINNER).artifact.to_storage()['safe_projection'])
    rows = projection['scenarios']
    rows[1]['required_conditions'] = ['別の日に会う。']
    body = if_route._if_text(projection)
    assert 'どの選び方でも大切にしたいこと' not in body
    assert body.index(rows[1]['visible_label']) < body.index('別の日に会う。') < body.index(rows[2]['visible_label'])


def test_keep_prior_layout_and_verify_each_displayed_unknown():
    stored = propose(_LIMITS, wish=DINNER).artifact.to_storage()
    reverse = {value: old for (old, _), value in if_route._INVITATION_UNKNOWNS.items()}
    previous = deepcopy(stored)
    rows = previous['safe_projection']['scenarios']
    for row in rows:
        node = row['nodes'][-1]
        node['visible_label'] = reverse[node['visible_label']]
    previous['content_text'] = if_route._earlier_if_text(previous['safe_projection'])
    previous['integrity'] = commitment({k: v for k, v in previous.items() if k != 'integrity'})
    assert result_from(previous).to_storage() == previous
    assert previous['model_receipt'] == stored['model_receipt']
    previous['content_text'] = if_route._if_text(previous['safe_projection'])
    previous['integrity'] = commitment({k: v for k, v in previous.items() if k != 'integrity'})
    with pytest.raises(if_route.AnalysisIfRouteError):
        result_from(previous)
