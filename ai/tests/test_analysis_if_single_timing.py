"""An outing, a deadline to reply and a time to be home are distinct."""
import pytest

from test_analysis_if_invitation_reply_day import propose
from test_analysis_if_invited_again import _choices
from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, source


_WALK = ('友達から土曜日の散歩に誘われた。友達に会いたい気持ちも、一人で休む時間も大切にしたい。'
         'どう返事をするか考えたい。')
_MOVIE = ('家族から来週の映画に誘われました。家族に会いたい気持ちも、ひとりで休む時間も大切にしたいです。'
          'どんなふうに返事をするか考えたいです。')
_OWN = ('仲間から来週末のお花見に誘われた。誘ってくれたから行くと決めずに、'
        '自分が行きたいかどうかを考えて返事をしたい。')


@pytest.mark.parametrize('wish,limit,outing,when,avoid', [
    (_WALK, '明日までに返事をする。訂正、今日中に返事をする。', '土曜日の散歩', '今日中に', '明日までに'),
    (_MOVIE, '午後7時半までに家に帰る。', '来週の映画', '午後7時半までに', '今日中に'),
    (_OWN, '明日までに返信します。', '来週末のお花見', '明日までに', '会いたい気持ち'),
    (_OWN, '２１時までに帰宅します。', '来週末のお花見', '21時までに', '明日までに'),
    (_WALK, '22時までに帰宅する。訂正、20:45までに帰宅する。', '土曜日の散歩', '20時45分までに', '22時までに'),
    (_MOVIE, '21:00までに帰宅する。訂正、友人は20:45までに帰宅する。', '来週の映画', '21時までに', '20時45分までに'),
])
def test_one_limit_travels_with_each_action_and_reflection(wish, limit, outing, when, avoid):
    result = propose((limit,), wish=wish)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    choices = stored['safe_projection']['scenarios']
    assert len(choices) == 3
    questions = set()
    for row in choices:
        action = row['nodes'][1]['visible_label']
        assert action in stored['content_text'] and action.count('？') == 1
        assert outing in action and when in action and avoid not in action
        assert row['required_conditions'] == [limit]
        questions.add(action.split('。')[-1])
        ref = row['scenario_ref']
        selected = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-26T05:00:00+00:00').to_storage()
        assert if_route.from_storage(selected, authenticated_owner_scope=OWNER).to_storage() == selected
    assert len(questions) == 3


@pytest.mark.parametrize('limits', [
    ('友人は明日までに返事をする。',), ('21時までに出発する。',),
    ('今日中に返事をする。', '21時までに帰宅する。'),
    ('21時までに帰宅する。20時までに帰宅する。',),
    ('今日中に返事をする。明日までに返事をする。',),
])
def test_single_limit_cannot_infer_a_time_or_drop_another_condition(limits):
    prepared = if_route.prepare_if_model_request(scenario(_WALK, limits))
    assert if_route._multiple_limits_view(_choices(prepared), if_route._INVITED_SINGLE, intent=_WALK) is None


@pytest.mark.parametrize('limits,reading', [
    (('22時までに帰宅する。訂正、20:45までに帰宅する。',), if_route._INVITED_SINGLE),
    (('今日中に返事をする。', '22時までに帰宅する。訂正、20:45までに帰宅する。'), if_route._INVITED_BOUNDED),
])
def test_correction_with_a_digital_clock_does_not_rewrite_a_saved_choice(monkeypatch, limits, reading):
    with monkeypatch.context() as previous:
        previous.setattr(if_route, '_INVITATION_READINGS', (reading,))
        past = propose(limits, wish=_WALK).artifact
        stored = past.to_storage()
        ref = stored['safe_projection']['scenarios'][0]['scenario_ref']
        saved = if_route.save_route_intent(past, authenticated_owner_scope=OWNER, selected_scenario_ref=ref,
            selection_source=source('selected', ref), saved_at='2026-12-26T05:00:00+00:00').to_storage()
    current = propose(limits, wish=_WALK).artifact.to_storage()
    for view, clock in ((stored, '22時'), (current, '20時45分')):
        for row in view['safe_projection']['scenarios']:
            assert clock + 'までに' in row['nodes'][1]['visible_label']
            assert row['required_conditions'] == list(limits)
    for view in (stored, saved):
        assert if_route.from_storage(view, authenticated_owner_scope=OWNER).to_storage() == view
