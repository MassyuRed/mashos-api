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


@pytest.mark.parametrize('phrase,rest', [
    ('散歩には行きたい。でも、帰宅後は一人で少なくとも1時間は休みたい', '帰ってから一人で少なくとも1時間は休む'),
    ('帰ったら家で最低でも一時間半ゆっくりしたいです。\nそれでも、散歩には行きたいです', '帰ってから家で最低でも一時間半ゆっくりする'),
    ('行きたいです。帰ってからひとりで二十分のんびりしたいです', '帰ってからひとりで二十分のんびりする'),
    ('散歩には行きたいです。けど、帰ったら少なくとも一時間は一人で休みたい', '帰ってから少なくとも一時間は一人で休む'),
    ('帰宅後は、二十分ほどひとりでのんびりしたい。散歩にも行きたい', '帰ってから二十分ほどひとりでのんびりする'),
    ('行きたいけど、帰ってから一人で30分は休みたい', '帰ってから一人で30分は休む'),
    ('一人で30分休みたいけど、散歩には行きたい', '一人で30分休む'),
    ('帰宅後に家で１時間ほどゆっくりしたいけれど、行きたい', '帰ってから家で１時間ほどゆっくりする'),
    ('行きたいけれども、帰ったらひとりで十五分のんびりしたい', '帰ってからひとりで十五分のんびりする'),
])
def test_rest_length_is_neither_a_reply_deadline_nor_a_walk_length(phrase, rest, monkeypatch):
    intent = WALK.replace('行きたいけど、一人で休む時間もほしい', phrase)
    current = propose(PLANS, wish=intent).artifact.to_storage()
    view = if_route.from_storage(current, authenticated_owner_scope=OWNER).safe_projection(authenticated_owner_scope=OWNER)
    service._display_shared_conditions(view, current['content_text'])
    questions = []
    for card in view['scenarios']:
        step = card['nodes'][1]['visible_label']
        expected = rest
        if card['visible_label'] != '二つの過ごし方を思い描く自分':
            expected = rest.replace('休む', '休めそう').replace('する', 'できそう')
        assert step in current['content_text'] and step.count(expected) == 1
        assert all(word in step for word in ('来週末の散歩', '17時までに', '今日中に'))
        assert '行きたいかどうか' not in step and '明日' not in step
        assert card['required_conditions'] == card['edges'][0]['visible_condition_labels'] == [
            '17時までに帰宅する。', '返事は今日中にする。']
        questions.append(step.split('。')[-1])
    assert len(set(questions)) == 3
    with monkeypatch.context() as old:
        old.setattr(if_route, '_INVITATION_READINGS', tuple(
            k for k in if_route._INVITATION_READINGS if k != if_route._INVITED_REST))
        earlier = propose(PLANS, wish=intent).artifact.to_storage()
    assert earlier != current
    assert if_route.from_storage(earlier, authenticated_owner_scope=OWNER).to_storage() == earlier


@pytest.mark.parametrize('phrase', [
    '一人で30分休みたいけど、映画には行きたい', '行きたいけど、妹が一人で30分休みたい',
    '行きたいけど、一人で30分は休みたくない', '行きたいけど、一人で30分は休みたいかもしれない',
    '行きたい。でも、妹が一人で最低でも1時間は休みたい', '行きたい。昨日は一人で1時間休んだ',
    '散歩には行きたい。帰宅後は家で少なくとも1時間くらい休みたい', '映画には行きたい。ただ、一人で20分休みたい',
    '行きたい。一人で1時間休みたいとは思わない', '行きたい。先に食事をしたい。一人で1時間休みたい',
    '30分歩きたいけど、一人で休みたい', '行きたいけど、一人で0分休みたい',
])
def test_rest_does_not_move_between_actors_events_and_activities(phrase):
    from cocolon_meaning_experience_engine.cores.analysis.if_invitation_reply import _balance_rest
    assert not _balance_rest(WALK.replace('行きたいけど、一人で休む時間もほしい', phrase), PLANS)


@pytest.mark.parametrize('phrase,rest', [
    ('行きたい。でも、帰宅後は一人で休む時間を30分は取りたい', '帰ってから一人で30分は休'),
    ('行きたいけど、一人で休む時間も30分ほしい', '一人で30分休'),
    ('行きたいけど、帰ったら30分は休みたい', '帰ってから30分は休'),
    ('散歩には行きたいけど、帰ってから家で1時間30分休みたい', '帰ってから家で1時間30分休'),
    ('帰宅後に休む時間が最低でも三十分はほしい。ただ、散歩には行きたい', '帰ってから最低でも三十分は休'),
    ('帰ってから一人で休む時間を一時間十五分ほど確保したいけど、散歩には行きたい', '帰ってから一人で一時間十五分ほど休'),
])
def test_time_to_set_aside_for_rest_is_not_time_spent_walking(phrase, rest):
    wish = WALK.replace('行きたいけど、一人で休む時間もほしい', phrase)
    data = propose(PLANS, wish=wish).artifact.to_storage()
    restored = if_route.from_storage(data, authenticated_owner_scope=OWNER)
    assert restored.to_storage() == data
    cards = restored.safe_projection(authenticated_owner_scope=OWNER)['scenarios']
    assert len(cards) == 3
    for card in cards:
        question = card['nodes'][1]['visible_label']
        assert question.count(rest) == 1 and '行きたいかどうか' not in question
        assert '今日中に' in question and '17時までに' in question and '来週末の散歩' in question
        assert question in data['content_text'] and '明日' not in question


@pytest.mark.parametrize('phrase', [
    '行きたいけど、姉が帰ったら30分は休みたい', '行きたいけど、帰ったら休む時間を30分取りたくない',
    '行きたいけど、帰ったら最低でも30分ほど休みたい', '行きたいけど、帰ったら1時間60分休みたい',
    '行きたいけど、帰宅後は食事の時間を30分ほしい', '休む時間も30分取れた。散歩には行きたい',
])
def test_only_a_complete_rest_preference_can_be_used(phrase):
    from cocolon_meaning_experience_engine.cores.analysis.if_invitation_reply import _balance_rest
    assert not _balance_rest(WALK.replace('行きたいけど、一人で休む時間もほしい', phrase), PLANS)
