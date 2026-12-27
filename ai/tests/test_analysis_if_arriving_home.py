"""A return home is separate from the date of the reply or the trip."""
import pytest
from test_analysis_if_invitation_reply_day import propose
from test_analysis_if_invitation_return import CINEMA, DINNER
from test_analysis_if_routes import OWNER, EngineStatus, if_route, source

_REPLY = '明日までに返事をする。'
_HOME = '21時までに自宅に戻る。'


@pytest.mark.parametrize('wish,plan,clock,travel', [
    (CINEMA, _HOME, '21時', '上映終了時刻'),
    (CINEMA, '午後9時までに家に戻ります。', '午後9時', '上映終了時刻'),
    (DINNER, '２１：１５までに自宅に着きます。', '21時15分', '移動時間'),
    (DINNER, '22時までに帰宅する。訂正、21時までに自宅に帰る。', '21時', '移動時間'),
    (DINNER, _HOME + '訂正、22時までに帰宅する。今の訂正を取り消す。', '21時', '移動時間'),
])
def test_each_invitation_considers_arrival_in_its_own_way(wish, plan, clock, travel):
    limits = (_REPLY, plan)
    result = propose(limits, wish=wish)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    actions = {}
    for row in stored['safe_projection']['scenarios']:
        action = row['nodes'][1]['visible_label']
        assert action in stored['content_text'] and action.count('？') == 1
        assert clock + 'までに' in action and '明日までに' in action and '22時' not in action
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
        actions[row['visible_label']] = action
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-27T04:00:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert travel in actions['休む時間を残す自分'] and '自分の時間' in actions['休む時間を残す自分']
    assert '自分がどうしたいか' in actions['行きたい気持ちを確かめる自分']
    assert '会う日を自分から選べるとしたら' in actions['別の日を提案する自分']


@pytest.mark.parametrize('plan', ['友人は21時までに自宅に戻る。', '21時までに自宅に戻らない。', '21時までに職場に戻る。'])
def test_the_arrival_belongs_to_the_writer_at_home(plan):
    stored = propose((_REPLY, plan), wish=CINEMA).artifact.to_storage()
    for row in stored['safe_projection']['scenarios']:
        assert '21時' not in row['nodes'][1]['visible_label']


@pytest.mark.parametrize('action', ['21時半に家に戻ります。', '21:15に自宅に着きます。', '22時に帰宅します。'])
def test_later_arrival_is_not_rewritten_as_an_on_time_arrival(action):
    result = propose((_REPLY, _HOME), action=action, wish=CINEMA)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert '21時までに家に着くには' in result.clarification_request['prompt_private']


def test_saved_reply_with_the_earlier_reading_keeps_its_text(monkeypatch):
    with monkeypatch.context() as previous:
        previous.setattr(if_route, '_INVITATION_READINGS',
                         (*if_route._RETURN_PREFERENCES, if_route._INVITED_OPEN, if_route._INVITED_AGAIN))
        old = propose((_REPLY, _HOME), wish=CINEMA).artifact.to_storage()
    for row in old['safe_projection']['scenarios']:
        assert '21時' not in row['nodes'][1]['visible_label']
    assert if_route.from_storage(old, authenticated_owner_scope=OWNER).to_storage() == old
