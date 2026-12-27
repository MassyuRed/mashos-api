"""The reply date and the time to be home constrain different decisions."""
import pytest

from test_analysis_if_invitation_reply_day import EARLIER, propose
from test_analysis_if_invited_again import _choices
from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, response, source


CINEMA = '同僚から今週末の映画に誘われた。先約がなくなって行けるようになった。自分が行きたいかどうかを考えて返事をしたい。'
DINNER = '友人から来週の夕食に誘われた。予定が空いて行けるようになった。自分が行きたいかどうかを考えて返事をしたい。'
SING = '仲間から土曜日のカラオケに誘われた。予定が変わって行けるようになりました。私が行きたいかどうかを考えて返事をしたいです。'
LIMITS = ('今日中に返事をする。', '20時までに帰宅する。')
REVISED = ('明日までに返事をする。', '22時までに帰宅する。訂正、21時半までに帰宅する。')


@pytest.mark.parametrize('wish,limits,event,reply,home,check', [
    (CINEMA, LIMITS, '今週末の映画', '今日中に', '20時', '上映終了時刻'),
    (CINEMA, (LIMITS[0], '２１：３０までに帰宅する。'), '今週末の映画', '今日中に', '21時30分', '上映終了時刻'),
    (DINNER, ('20:05までに家に着きます。',), '来週の夕食', '', '20時05分', '移動時間'),
    (DINNER, ('20:05までに家に帰る。訂正、22時までに帰宅する。今の訂正を取り消す。',),
     '来週の夕食', '', '20時05分', '移動時間'),
    (DINNER, REVISED, '来週の夕食', '明日までに', '21時半', '移動時間'),
    (SING, (EARLIER, '午後8時までに家に帰る。'), '土曜日のカラオケ', '今日中に', '午後8時', '切り上げ'),
    (DINNER, (REVISED[0], REVISED[1] + '今の訂正を取り消す。'), '来週の夕食', '明日までに', '22時', '移動時間'),
    (CINEMA, ('２０時までに帰宅する。',), '今週末の映画', '', '20時', '上映終了時刻'),
])
def test_return_plan_in_each_choice_and_saved_direction(wish, limits, event, reply, home, check):
    result = propose(limits, wish=wish)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    choices = stored['safe_projection']['scenarios']
    assert len(choices) == 3
    actions = {}
    for row in choices:
        action, unknown = [n['visible_label'] for n in row['nodes'][-2:]]
        assert action in stored['content_text'] and unknown.endswith('分かりません。')
        assert action.count('？') == 1 and action.endswith('？')
        assert event in action and reply in action and home + 'までに' in action
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(limits), []]
        actions[row['visible_label']] = action
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-21T04:00:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert check in actions['休む時間を残す自分']
    assert '時間の都合と行きたい気持ち' in actions['行きたい気持ちを確かめる自分']
    assert '難しそうなら' in actions['別の日を提案する自分']
    assert len({text.split('。')[-1] for text in actions.values()}) == 3
    if limits == REVISED:
        assert all('22時' not in text for text in actions.values())


@pytest.mark.parametrize('proposal,allowed', [
    ('23時に帰宅します。', False),
    ('午後10時半に家に帰ります。', False),
    ('夜11時に帰宅します。', False),
    ('２１時３１分に家に着きます。', False),
    ('２１：３１に家に着きます。', False),
    ('21:30に帰宅します。', True),
    ('友人は21:31に帰宅します。', True),
    ('友人は、21:31に帰宅します。', True),
    ('私は、21:31に帰宅します。', False),
    ('午後9時半に帰宅します。', True),
    ('21時29分に帰宅します。', True),
    ('22時に帰宅することはありません。', True),
    ('友人は23時に帰宅します。', True),
    ('22時に家に着くかどうか、帰りの時間を調べます。', True),
])
def test_compare_only_proposed_home_arrival_with_the_revised_limit(proposal, allowed):
    result = propose(REVISED, action=proposal, wish=DINNER)
    if allowed:
        assert result.status is EngineStatus.GENERATED
    else:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        assert result.clarification_request['prompt_private'].startswith('21時半までに')


@pytest.mark.parametrize('other', [
    '弟が20時までに帰宅する。', '友人は「20時までに帰宅する。」と言った。', '20時までに会場を出る。',
    '21時75分までに帰宅する。', '20時までに帰宅しない。', '20時までに帰宅するかはまだわからない。',
    '21:60までに帰宅する。', '24:00までに帰宅する。', '21:30までに会場を出る。', '友人は21:30までに帰宅する。',
    '友人は「21:30までに帰宅する。」と言った。', '21:30までに帰宅しない。', '21:30までに帰宅するかは分からない。',
])
def test_do_not_turn_a_departure_or_someone_elses_plan_into_my_arrival(other):
    result = propose((LIMITS[0], other), wish=CINEMA)
    assert result.status is EngineStatus.GENERATED
    assert '上映終了時刻' not in result.artifact.to_storage()['content_text']


def test_do_not_choose_between_unresolved_times():
    result = propose(('20時までに帰宅する。21時までに帰宅する。',), wish=CINEMA)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert '何時までに家に' in result.clarification_request['prompt_private']


def test_v3_with_the_same_return_limit_keeps_its_original_wording(monkeypatch):
    with monkeypatch.context() as previous:
        previous.setattr(if_route, '_INVITATION_READINGS', (if_route._INVITED_OPEN, if_route._INVITED_AGAIN))
        stored = propose(LIMITS, wish=CINEMA).artifact.to_storage()
    assert '予定が空いていることをいったん脇に置くと' in stored['content_text']
    assert '上映終了時刻' not in stored['content_text']
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


def test_corrected_digital_deadline_applies_to_the_unedited_proposal():
    limits = ('22時までに帰宅する。訂正、20:45までに帰宅する。',)
    result = propose(limits, action='20時46分に家に着きます。', wish=CINEMA)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert result.clarification_request['prompt_private'].startswith('20時45分までに')


def test_two_incompatible_deadlines_do_not_select_the_first_clock_format():
    result = propose(('20時までに帰宅する。21:30までに家に着く。',), wish=CINEMA)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert '何時までに家に' in result.clarification_request['prompt_private']


def test_digital_revision_follows_the_source_order_in_all_diagrams():
    limits = ('22時までに帰宅する。', '訂正：20:45までに帰宅する。')
    prepared = if_route.prepare_if_model_request(scenario(CINEMA, limits))
    data = _choices(prepared)
    for row in data['scenarios']:
        row['required_conditions'].reverse()
    result = if_route.admit_if_model_response(prepared, response(prepared, data))
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    for row in stored['safe_projection']['scenarios']:
        assert '20時45分までに' in row['nodes'][1]['visible_label']
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


def test_v4_mixed_clock_correction_replays_the_original_time(monkeypatch):
    limits = ('22時までに帰宅する。訂正、20:45までに帰宅する。',)
    with monkeypatch.context() as previous:
        previous.setattr(if_route, '_INVITATION_READINGS', (if_route._INVITED_HOME,))
        stored = propose(limits, wish=CINEMA).artifact.to_storage()
    current = propose(limits, wish=CINEMA).artifact.to_storage()
    assert '22時までに' in stored['safe_projection']['scenarios'][0]['nodes'][1]['visible_label']
    assert '20時45分までに' in current['safe_projection']['scenarios'][0]['nodes'][1]['visible_label']
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored


@pytest.mark.parametrize('wish,limit,clock', [
    (DINNER, '21時までに家に着きたい。', '21時'),
    (CINEMA, '私は、20:45までには自宅に戻りたいです。', '20時45分'),
    (DINNER, '22時までに帰宅する。訂正、20:45までには家に着いていたいです。', '20時45分'),
    (DINNER, '21時までに家に着きたい。訂正、22時までに帰宅する。今の訂正を取り消す。', '21時'),
])
def test_home_arrival_wish_is_not_a_fixed_deadline(wish, limit, clock):
    limits = ('明日までに返事をする。', limit)
    result = propose(limits, wish=wish)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    for row in stored['safe_projection']['scenarios']:
        text = row['nodes'][-2]['visible_label']
        assert text in stored['content_text'] and clock + 'までに' in text and '明日までに' in text
        assert '希望' in text and '必ず' not in text and '22時' not in text and text.count('？') == 1
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-27T04:00:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('other', [
    '友人は21時までに家に着きたい。', '「21時までに家に着きたい」と友人に言われた。',
    '21時までに家に着きたいわけではない。', '21時までに会場に着きたい。', '21時までに家に着きたかった。',
])
def test_only_a_current_personal_arrival_wish_can_set_the_time(other):
    result = propose((other,), wish=DINNER)
    assert result.status is EngineStatus.GENERATED
    for row in result.artifact.to_storage()['safe_projection']['scenarios']:
        assert '21時' not in row['nodes'][-2]['visible_label']


def test_later_proposal_asks_about_the_preference_without_demanding_a_departure_time():
    result = propose(('21時までに家に着きたい。',), action='21時半に帰宅します。', wish=DINNER)
    assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
    assert '21時までに家に着きたいという希望' in result.clarification_request['prompt_private']


def test_saved_digital_reading_keeps_the_original_constraint(monkeypatch):
    limits = ('22時までに帰宅する。訂正、20:45までには家に着きたいです。',)
    with monkeypatch.context() as previous:
        previous.setattr(if_route, '_INVITATION_READINGS', tuple(if_route._DIGITAL_INVITATIONS))
        old = propose(limits, wish=DINNER).artifact.to_storage()
    current = propose(limits, wish=DINNER).artifact.to_storage()
    assert '22時までに' in old['safe_projection']['scenarios'][0]['nodes'][1]['visible_label']
    assert '20時45分までに' in current['safe_projection']['scenarios'][0]['nodes'][1]['visible_label']
    assert if_route.from_storage(old, authenticated_owner_scope=OWNER).to_storage() == old
