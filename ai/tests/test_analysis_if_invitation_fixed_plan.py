"""Keep the earlier plan, the invitation day and the reply deadline distinct."""
import pytest

from test_analysis_if_invitation_reply_day import propose
from test_analysis_if_routes import EngineStatus, OWNER, if_route, source


_OUTING = '仲間から来週末のカラオケに誘われた。自分の予定も大切にしながら、どう返事をするか考えたい。'
_LUNCH = '友だちから今週末のランチに誘われました。私の予定も大切にしながら、どんなふうに返事をするか考えたいです。'
_FIXED = '土曜日の予定は変えない。'
_REPLY = '明日までに返事をする。'


@pytest.mark.parametrize('wish, limits, outing, kept, by', [
    (_OUTING, (_FIXED, _REPLY), '来週末のカラオケ', '土曜日の予定', '明日までに'),
    (_LUNCH, ('先約は変えません。', _REPLY + '訂正、今日中に返事をする。'), '今週末のランチ', '先約', '今日中に'),
    (_LUNCH, (_REPLY, '先に入れた予定は変えない。'), '今週末のランチ', '先に入れた予定', '明日までに'),
])
def test_protect_prior_plan_without_assuming_a_conflict(wish, limits, outing, kept, by):
    result = propose(limits, wish=wish)
    assert result.status is EngineStatus.GENERATED
    raw = result.artifact.to_storage()
    assert if_route.from_storage(raw, authenticated_owner_scope=OWNER).to_storage() == raw
    actions = []
    for row in raw['safe_projection']['scenarios']:
        action = row['nodes'][1]['visible_label']
        actions.append(action)
        assert all(term in action for term in (outing, kept, by))
        assert action in raw['content_text'] and action.count('？') == 1
        if by == '今日中に':
            assert '明日までに' not in action
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-26T09:00:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert len(set(actions)) == 3
    assert sum('重なるなら' in line for line in actions) == 1
    assert not any('重なっている' in line for line in actions)


def test_before_this_change_and_a_late_proposal():
    previous = if_route._INVITATION_READINGS
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(if_route, '_INVITATION_READINGS', (if_route._INVITED_OPEN, if_route._INVITED_AGAIN))
        earlier = propose((_FIXED, _REPLY), wish=_OUTING).artifact.to_storage()
    assert previous == if_route._INVITATION_READINGS
    assert if_route.from_storage(earlier, authenticated_owner_scope=OWNER).to_storage() == earlier
    latest = propose((_FIXED, _REPLY), wish=_OUTING).artifact.to_storage()
    assert latest['content_text'] != earlier['content_text']
    assert propose((_FIXED, '今日中に返事をする。'), action='明日、仲間に返事をします。', wish=_OUTING).artifact is None
