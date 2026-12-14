"""Direct support attribution in the existing relation author and inverse.

The scenarios extend the existing public synthetic plant fixture. No private
case or expectation is used. Historical full-text assertions remain intact.
"""

from helpers.retained_assertions import continue_assertions, retained_assertion
from dataclasses import replace
from unittest.mock import patch

import pytest

from test_cmee_emlis_shared_change_context import (
    _actual, _independent_passes, CONTINUATIONS,
)
import emlis_ai_grounded_human_reception as reception

BASE = CONTINUATIONS[0]
SCENARIOS = (
    BASE,
    BASE.replace('窓辺の鉢を棚へ移した', '机の本を本棚へ移した')
        .replace('机の上が広くなってうれしかった', '机の上が使いやすくなってうれしかった'),
    BASE.replace('窓辺の鉢を棚へ移した', '玄関の椅子を廊下へ移した')
        .replace('机の上が広くなってうれしかった', '玄関が広くなって気分は落ち着いた'),
    BASE.replace('机の上が広くなってうれしかった', '机の上が広くなって気分は落ち着いたように感じた'),
    BASE.replace('窓辺の鉢を棚へ移したら', '窓辺の鉢を棚へ移してみたら'),
)


def _explicit_support(memo, follow):
    """Render the older, independently readable wording from the two source spans."""
    action, following = memo.split('ら、', 1)
    change = following.split('。', 1)[0]
    return (action + 'ことが支えている、' + change + 'という変化を見過ごさず、大切に思っています。'
            + follow.split('。', 1)[1])


@pytest.mark.parametrize('memo', SCENARIOS)
@pytest.mark.parametrize('premium', [False, True])
@pytest.mark.parametrize('ending', ['まだ配置は見つかっていない。', 'まだ配置は見つかっていません。'])
@continue_assertions
def test_support_is_attributed_without_three_nominal_layers(memo, premium, ending):
    context = _actual(memo, premium=premium, ending=ending)
    result, plan, *_ = context
    first, second, last, empty = result.artifact.reception.split('。')
    action, following = memo.split('ら、', 1)
    change = following.split('。', 1)[0]
    retained_assertion(lambda: (not empty), 'not empty')
    # Keep the source's completed action, connector, feeling and point
    # of view. The compact form does not assert an unwritten cause.
    assert first == action + 'ら、' + change + 'のですね'
    assert 'ことを支えていること' not in first and 'こと' not in first
    first_move = plan.response_plan.human_reception_plan.moves[0]
    # A source-order hint across fields cannot replace the user's
    # explicit action/change relation within this one sentence.
    edges = [r for r in plan.relations if r.type == 'action_supports_change'
             and r.retention == 'required' and r.grounding_kind == 'user_stated_relation']
    assert len(edges) == 1
    assert first_move.target_nucleus_ids == (edges[0].from_nucleus_id,)
    assert first_move.support_nucleus_ids == (edges[0].to_nucleus_id,)
    legacy = _explicit_support(memo, result.artifact.reception)
    assert legacy != result.artifact.reception and legacy.split('。')[0].count('こと') == 1
    assert _independent_passes(context, legacy)
    retained_assertion(lambda: (second.startswith('その一方で、')), "second.startswith('その一方で、')")
    retained_assertion(lambda: (second.count(memo.split('一方で、', 1)[1].rstrip('。')) == 1), "second.count(memo.split('一方で、', 1)[1].rstrip('。')) == 1")
    retained_assertion(lambda: (last.startswith(ending.rstrip('。'))), "last.startswith(ending.rstrip('。'))")
    retained_assertion(lambda: (result.artifact.reception.count(change) == 1), 'result.artifact.reception.count(change) == 1')
    retained_assertion(lambda: (len(plan.response_plan.human_reception_plan.moves) == 3), 'len(plan.response_plan.human_reception_plan.moves) == 3')
    retained_assertion(lambda: (_independent_passes(context, result.artifact.reception)), '_independent_passes(context, result.artifact.reception)')


@pytest.fixture
def subjective_support():
    return _actual(SCENARIOS[3])


@pytest.mark.parametrize('old,new', [
    ('窓辺の鉢を棚へ移したこと', 'その行動'),
    ('窓辺の鉢を棚へ移したこと', '弟が窓辺の鉢を棚へ移したこと'),
    ('移したこと', '移すこと'),
    ('移したこと', '移さなかったこと'),
    ('ことが支えている、', 'ことを支えている、'),
    ('ことが支えている、', 'ことが引き起こした、'),
    ('ことが支えている、', 'ことが必ず支えている、'),
    ('ことが支えている、', 'ことが支えていない、'),
    ('ことが支えている、', 'ことに支えられている、'),
    ('ことが支えている、', 'ことが支えていた、'),
    ('気分は落ち着いたように感じた', '気分は落ち着いた'),
    ('気分は落ち着いたように感じた', '気分は落ち着くように感じた'),
    ('という変化を見過ごさず、', 'という変化を'),
    ('大切に思っています', '大切には思っていません'),
    ('その一方で、', 'そのため、'),
    ('手元に緑がない寂しさも残っている', '手元に緑がない寂しさはなくなった'),
    ('まだ配置は見つかっていない', '配置は見つかった'),
])
@continue_assertions
def test_independent_inverse_rejects_actual_changed_relation_or_source(subjective_support, old, new):
    original = _explicit_support(SCENARIOS[3], subjective_support[0].artifact.reception)
    assert _independent_passes(subjective_support, original)
    changed = original.replace(old, new, 1)
    retained_assertion(lambda: (changed != original), 'changed != original')
    retained_assertion(lambda: (not _independent_passes(subjective_support, changed)), 'not _independent_passes(subjective_support, changed)')


@pytest.mark.parametrize('axis,value', [
    ('actor_kind', 'OTHER'), ('quoted_boundary', True),
    ('future_action', True), ('performed_action', False), ('modality', 'uncertain'),
])
def test_attribution_is_not_extended_to_unproven_action_profiles(axis, value):
    captured = []
    original = reception._source_grounded_argument_surface
    def capture(move, **kwargs):
        value_out = original(move, **kwargs)
        if (len(move.relations) == 1
            and move.relations[0].relation_kind == 'action_supports_change'):
            captured.append((move, kwargs, value_out))
        return value_out
    with patch.object(reception, '_source_grounded_argument_surface', side_effect=capture):
        _actual()
    assert captured
    move, kwargs, full = next(row for row in captured if 'ことが支えている、' in row[2][0])
    profiles = list(move.semantic_profiles)
    profiles[0] = replace(profiles[0], **{axis: value})
    changed = replace(move, semantic_profiles=tuple(profiles))
    # This isolates the existing grammar boundary, not an accepted forged plan.
    # End-to-end validation still requires the original source/projection.
    try:
        text, *_ = original(changed, **kwargs)
    except reception.GroundedHumanReceptionSurfaceError:
        return
    assert 'ことが支えている、' not in text


@continue_assertions
def test_existing_alternative_attention_case_remains_independently_readable():
    context = _actual(SCENARIOS[3].replace('ずっと見ていた', 'いつも見ていた'))
    follow = context[0].artifact.reception
    retained_assertion(lambda: ('その一方で、' not in follow), "'その一方で、' not in follow")
    follow = _explicit_support(SCENARIOS[3], follow)
    assert _independent_passes(context, follow)
    # Same object, source and act, using the already supported second attention
    # construction. This does not license arbitrary attention-word insertion.
    changed = follow.replace('という変化を見過ごさず、', 'という変化に目が留まり、それを', 1)
    retained_assertion(lambda: (changed != follow), 'changed != follow')
    retained_assertion(lambda: (_independent_passes(context, changed)), '_independent_passes(context, changed)')
    retained_assertion(lambda: (not _independent_passes(context, changed.replace('に目が留まり、それを', 'に目が留まり、', 1))), "not _independent_passes(context, changed.replace('に目が留まり、それを', 'に目が留まり、', 1))")


@pytest.mark.parametrize('old,new', [
    ('窓辺の鉢を棚へ移したら、', ''),
    ('窓辺の鉢を棚へ移したら、', '弟が窓辺の鉢を棚へ移したら、'),
    ('移したら、', '移すと、'),
    ('移したら、', '移さなかったら、'),
    ('移したら、', '移したため、'),
    ('移したら、', '移さなければ、'),
    ('移したら、', '移したら、必ず'),
    ('気分は落ち着いたように感じた', '気分は落ち着いた'),
    ('気分は落ち着いたように感じた', '気分は落ち着くように感じた'),
    ('のですね。', 'とは思いません。'),
    ('その一方で、', 'そのため、'),
    ('手元に緑がない寂しさも残っている', '手元に緑がない寂しさはなくなった'),
    ('まだ配置は見つかっていない', '配置は見つかった'),
])
def test_compact_episode_retains_owner_time_and_qualified_feeling(subjective_support, old, new):
    follow = subjective_support[0].artifact.reception
    assert _independent_passes(subjective_support, follow)
    changed = follow.replace(old, new, 1)
    assert changed != follow
    assert not _independent_passes(subjective_support, changed)
