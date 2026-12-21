"""An outing can be later than the day the person promised to reply."""
import pytest

from test_analysis_if_invited_again import _choices
from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, response, source


WISH = ('家族から明後日のお花見に誘われた。予定が変わって行けるようになった。'
        '自分が行きたいかどうかを考えて返事をしたい。')
EARLIER = '明日までに返事をする。訂正、今日中に返事をする。'
LATER = '今日中に返事をする。訂正、明日までに返事をする。'


def propose(limits, action=None, wish=WISH):
    prepared = if_route.prepare_if_model_request(scenario(wish, limits))
    data = _choices(prepared)
    if action:
        data['scenarios'][0]['nodes'][1]['text'] = action
    return if_route.admit_if_model_response(prepared, response(prepared, data))


@pytest.mark.parametrize('limits,deadline', [
    ((EARLIER,), '今日中に'),
    ((LATER,), '明日までに'),
    (('今日中に自分から返事をする。', '訂正：明日までに自分から返事をする。'), '明日までに'),
    ((LATER + '再訂正：今日中に返事をします。',), '今日中に'),
    ((LATER + '今の訂正を取り消す。',), '今日中に'),
    (('今日中に返事をする。家族は「訂正、明日までに返事をする。」と言った。',), '今日中に'),
    (('今日中に返事をする。訂正、弟が明日までに返事をする。',), '今日中に'),
])
def test_current_deadline_and_outing_survive_the_graph_and_each_saved_choice(limits, deadline):
    result = propose(limits)
    assert result.status is EngineStatus.GENERATED, result.reason_codes
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    choices = stored['safe_projection']['scenarios']
    assert len(choices) == 3
    for row in choices:
        action = row['nodes'][1]['visible_label']
        assert '明後日' in action and 'お花見' in action and deadline in action
        assert action.endswith('？') and action.count('？') == 1
        assert row['required_conditions'] == list(limits)
        assert [e['visible_condition_labels'] for e in row['edges']] == [list(limits), []]
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-21T04:00:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved


@pytest.mark.parametrize('limit,action,expected', [
    (EARLIER, '明日、家族に返事をします。', '今日中に'),
    (EARLIER, '返事は明日します。', '今日中に'),
    (EARLIER, '明日の朝に家族に返信します。', '今日中に'),
    (EARLIER, '返事を明日まで待ってもらいます。', '今日中に'),
    (LATER, '明日、家族に返事をします。', None),
    (LATER, '返信は明後日にします。', '明日までに'),
    (LATER, '明後日のお花見に行くか、明日までに返事をします。', None),
    (EARLIER, '明後日なら行けると今日中に返事をします。', None),
    (EARLIER, '明日の予定を確認して、今日中に返事をします。', None),
    (EARLIER, '明日に返事を延ばさず、今日中に返事をします。', None),
])
@pytest.mark.parametrize('wish', [WISH, WISH.replace('明後日の', '')])
def test_reply_time_is_checked_in_both_word_orders(limit, action, expected, wish):
    result = propose((limit,), action, wish)
    if expected:
        assert result.status is EngineStatus.QUESTION_PENDING and result.artifact is None
        assert result.clarification_request['prompt_private'].startswith(expected)
    else:
        assert result.status is EngineStatus.GENERATED
        assert action in result.artifact.to_storage()['content_text']


def test_open_questions_retain_the_saved_wording_on_prior_sets(monkeypatch):
    # Generate a previous set with its original reader and verify it after
    # the new questions have been enabled.
    with monkeypatch.context() as patched:
        patched.setattr(if_route, '_INVITATION_READINGS', (if_route._INVITED_PRIORITY, if_route._INVITED_AGAIN))
        earlier = propose((EARLIER,)).artifact.to_storage()
    assert '自分から伝える自分' in earlier['content_text']
    assert if_route.from_storage(earlier, authenticated_owner_scope=OWNER).to_storage() == earlier
    for wish in (WISH, WISH.replace('明後日の', '')):
        new = propose((EARLIER,), wish=wish).artifact.to_storage()
        assert if_route.from_storage(new, authenticated_owner_scope=OWNER).to_storage() == new
        choices = new['safe_projection']['scenarios']
        questions = [row['nodes'][1]['visible_label'].split('。')[-1] for row in choices]
        assert len(set(questions)) == 3
        for prompt in ('どんな気持ちで返事', 'どんな返事をしたい', '別の日を提案することをどう感じ'):
            assert sum(prompt in question for question in questions) == 1
        assert '自分から伝える自分' not in new['content_text']
