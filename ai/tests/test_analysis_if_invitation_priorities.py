"""An invitation has a date, a reply deadline, a time to get home and a personal priority."""
import pytest

from test_analysis_if_invitation_reply_day import propose
from test_analysis_if_invited_again import _choices
from test_analysis_if_multiple_limits import scenario
from test_analysis_if_routes import EngineStatus, OWNER, if_route, source


_REST = ('友人から来週の夕食に誘われた。友人に会いたい気持ちも、一人で休む時間も大切にしたい。'
         'どう返事をするか考えたい。')
_MOVIE = ('友達から今週末の映画に誘われました。友達に会いたい気持ちも、ひとりで休む時間も大切にしたいです。'
          'どんなふうに返事をするか考えたいです。')
_OWN = ('同僚から来週の食事に誘われた。誘ってくれたから行くと決めずに、'
        '自分が行きたいかどうかを考えて返事をしたい。')
_LIMITS = ('今日中に返事をする。', '21時までに帰宅する。')


@pytest.mark.parametrize('wish,limits,outing,deadline,home,priority', [
    (_REST, _LIMITS, '来週の夕食', '今日中に', '21時', '会いたい気持ち'),
    (_MOVIE, ('明日までに返事をする。', '午後8時半までに家に帰る。'),
     '今週末の映画', '明日までに', '午後8時半', '会いたい気持ち'),
    (_OWN, ('２２時までに帰宅する。訂正、２０時までに帰宅する。', '今日中に返事をする。'),
     '来週の食事', '今日中に', '20時', '自分の希望'),
])
def test_wishes_remain_distinct_alongside_both_limits(wish, limits, outing, deadline, home, priority):
    result = propose(limits, wish=wish)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    assert if_route.from_storage(stored, authenticated_owner_scope=OWNER).to_storage() == stored
    texts = {}
    for row in stored['safe_projection']['scenarios']:
        action, unknown = [n['visible_label'] for n in row['nodes'][-2:]]
        assert action in stored['content_text'] and action.count('？') == 1
        assert outing in action and deadline in action and home + 'までに' in action
        assert '22時' not in action and '２２時' not in action and unknown.endswith('分かりません。')
        texts[row['visible_label']] = action
        assert row['edges'][0]['visible_condition_labels'] == list(limits)
        ref = row['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-26T08:00:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert len(set(texts.values())) == 3
    assert priority in texts['行きたい気持ちを確かめる自分']
    assert ('上映終了時刻' if wish == _MOVIE else '移動時間') in texts['休む時間を残す自分']
    assert '別の日を提案' in texts['別の日を提案する自分']
    if wish == _OWN:
        assert all('会いたい気持ち' not in text for text in texts.values())


@pytest.mark.parametrize('limits', [
    ('今日中に返事をする。',), ('21時までに帰宅する。',),
    ('今日中に返事をする。', '21時までに出発する。'),
    (*_LIMITS, '20時までに帰宅する。'), (*_LIMITS, '明日までに返事をする。'),
])
def test_both_deadlines_must_be_explicit_and_unambiguous(limits):
    prepared = if_route.prepare_if_model_request(scenario(_REST, limits))
    assert if_route._multiple_limits_view(_choices(prepared), if_route._INVITED_BOUNDED, intent=_REST) is None


def test_older_saved_text_does_not_change_when_read_again(monkeypatch):
    with monkeypatch.context() as previous:
        previous.setattr(if_route, '_INVITATION_READINGS', (if_route._INVITED_OPEN, if_route._INVITED_AGAIN))
        old = propose(_LIMITS, wish=_REST).artifact.to_storage()
    old_text = old['safe_projection']['scenarios'][0]['nodes'][1]['visible_label']
    assert '21時' not in old_text
    assert if_route.from_storage(old, authenticated_owner_scope=OWNER).to_storage() == old
    assert propose(_LIMITS, wish=_REST).artifact.to_storage()['content_text'] != old['content_text']


@pytest.mark.parametrize('forbidden', ['明日返事をします。', '22時に帰宅します。'])
def test_a_proposal_exceeding_either_limit_is_never_rewritten_as_permitted(forbidden):
    result = propose(_LIMITS, action=forbidden, wish=_REST)
    assert result.artifact is None
