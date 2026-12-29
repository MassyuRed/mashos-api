"""Explore two stated wishes together, preserving a person's earlier cards."""
import pytest

import analysis_if_route_service as service
from test_analysis_if_invitation_reply_day import propose
from test_analysis_if_routes import EngineStatus, OWNER, if_route, source


WALK = '友人から来週末の散歩に誘われた。行きたいけど、一人で休む時間もほしい。どう返事をするか考えたい。'
MEAL = ('同僚から今週末の食事に誘われました。行きたい気持ちもあるけど、家でゆっくりしたい気持ちもある。'
        'どう返事をするか考えたい。')
PLANS = ('17時までに帰宅する。', '返事は明日じゃなくて、今日中にする。')


@pytest.mark.parametrize('intent,event,rest,detail', [
    (WALK.replace('行きたいけど、一人で休む時間もほしい', '一人で休む時間もほしいけど、散歩には行きたい'),
     '来週末の散歩', '一人で休む', '歩く時間'),
    (MEAL.replace('行きたい気持ちもあるけど、家でゆっくりしたい気持ちもある',
                  '家でゆっくりしたいけど、行きたい気持ちもある'), '今週末の食事', '家でゆっくりする', '移動時間'),
    (WALK.replace('行きたいけど、一人で休む時間もほしい', '一人で休む時間は30分ほしいけど、行きたい'),
     '来週末の散歩', '一人で休む', '歩く時間'),
    (WALK, '来週末の散歩', '一人で休む', '歩く時間'),
    (MEAL, '今週末の食事', '家でゆっくりする', '移動時間'),
    (WALK.replace('散歩', '映画'), '来週末の映画', '一人で休む', '上映が終わる時刻'),
    (WALK.replace('散歩', '演奏会'), '来週末の演奏会', '一人で休む', '終演予定'),
])
@pytest.mark.parametrize('limits', [PLANS, PLANS[1:], ('17時までに家に帰りたいです。',)])
def test_competing_wishes_have_distinct_questions_and_can_all_be_reread(intent, event, rest, detail, limits):
    result = propose(limits, wish=intent)
    assert result.status is EngineStatus.GENERATED
    stored = result.artifact.to_storage()
    checked = if_route.from_storage(stored, authenticated_owner_scope=OWNER)
    assert checked.to_storage() == stored
    view = checked.safe_projection(authenticated_owner_scope=OWNER)
    service._display_shared_conditions(view, stored['content_text'])
    questions = set()
    for card in view['scenarios']:
        step = card['nodes'][1]['visible_label']
        assert event in step and rest in step and '行きたいかどうか' not in step
        assert step in stored['content_text'] and step.endswith('？') and step.count('？') == 1
        if '30分' in intent:
            assert step.count('30分') == 1 and '30分まで' not in step
        questions.add(step.split('。')[-1])
        if card['visible_label'] == '休む時間を残す自分':
            assert detail in step
        if PLANS[1] in limits:
            assert '今日中に' in step and '明日' not in str(card['required_conditions'])
        if PLANS[0] in limits:
            assert '17時までに' in step
        if '帰りたい' in limits[0]:
            assert '17時までに帰りたい' in step
        assert card['edges'][0]['visible_condition_labels'] == card['required_conditions']
        ref = card['scenario_ref']
        saved = if_route.save_route_intent(result.artifact, authenticated_owner_scope=OWNER,
            selected_scenario_ref=ref, selection_source=source('selected', ref),
            saved_at='2026-12-29T02:00:00+00:00').to_storage()
        assert if_route.from_storage(saved, authenticated_owner_scope=OWNER).to_storage() == saved
    assert len(questions) == 3
    assert '二つの過ごし方を思い描く自分' in stored['content_text']


def test_older_invitation_keeps_its_own_words(monkeypatch):
    with monkeypatch.context() as old:
        old.setattr(if_route, '_INVITATION_READINGS', tuple(
            k for k in if_route._INVITATION_READINGS if k != if_route._INVITED_REST))
        packet = propose(PLANS, wish=WALK).artifact.to_storage()
    assert if_route.from_storage(packet, authenticated_owner_scope=OWNER).to_storage() == packet
    assert packet['content_text'] != propose(PLANS, wish=WALK).artifact.to_storage()['content_text']
    assert propose(PLANS, action='明日、友人に返事をします。', wish=WALK).artifact is None


@pytest.mark.parametrize('text,allowed', [
    ('暗くなる前に帰れないので、今回は断ります。', False),
    ('日没までに帰れるから、予定を入れます。', False),
    ('暗くなる前に帰れそうにありません。', False),
    ('暗くなる前に帰れるか、出発時間を確かめます。', True),
    ('日没までに帰れないなら、別の日を提案します。', True),
])
def test_a_previous_answer_is_not_a_prediction(text, allowed):
    old = [dict(text='暗くなる前に帰れそうになかったからです。')]
    assert (if_route.invitation_conflict(old, WALK, PLANS, text, ()) is None) == allowed
