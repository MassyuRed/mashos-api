"""Read an explicitly wished-for time separately from a completed activity."""
from dataclasses import replace

import pytest

from cocolon_meaning_experience_engine.diary_moments import receive
from test_emlis_diary_attribution import _request


def receipt(memo):
    return f'「{memo.removesuffix("。")}」と書いてくださったのですね。Emlisはその言葉を大切に受け止めています。'


SCENE = 'いつもの誘い、今日は断ってうちでうどんを食べた。'
WISH = '一人で黙ってすする時間がほしかった。落ち着くなあ。'


@pytest.mark.parametrize('event,memo,part', [
    (SCENE, WISH, 'いつものお誘いを断って、うちでうどんを食べた'),
    ('図書館で小説を読んだ。', 'ひとりで静かに読む時間が欲しかった。ほっとした。', '図書館で小説を読んだ'),
    ('帰宅後に音楽を聴いた。', '一人の時間がほしかった。ちょっと落ち着いた。', '帰宅後に音楽を聴いた'),
    ('公園で散歩した。', 'ひとりきりでのんびり過ごす時間がほしかった。気が楽になった。', '公園で散歩した'),
    ('夕食の誘いを断って、家で絵を描いた。', '一人で絵を描く時間がほしかった。落ち着いた。', '夕食のお誘いを断って、家で絵を描いた'),
])
def test_scene_wish_and_reaction_remain_separate(event, memo, part):
    req = _request(memo, event, '平穏')
    reply = receive(req, receipt(memo), bare=True)
    assert reply and part in reply and memo.split('時間')[0] + '時間がほしかった' in reply
    assert memo.split('。')[1] in reply and not any(x in reply for x in ('からこそ', 'つなが', 'できた', '大切', 'おかげ'))
    assert not receive(req, reply, bare=True)
    assert not receive(req, receipt(memo))
    assert not receive(req, receipt(memo) + 'あと一つお聞きしたいです。', bare=True)
    assert not receive(replace(req, eius_reread=True), receipt(memo), bare=True)
    assert not receive(_request(memo, event, '平穏', past_user_records=[{}]), receipt(memo), bare=True)


@pytest.mark.parametrize('event,memo,mood', [
    (SCENE, WISH.replace('ほしかった', 'ほしくなかった'), '平穏'),
    (SCENE, WISH.replace('落ち着くなあ', '落ち着かない'), '平穏'),
    (SCENE, '「' + WISH + '」と妹が言った。', '平穏'),
    (SCENE, '実は' + WISH, '平穏'),
    (SCENE, WISH + 'でも嘘。', '平穏'),
    (SCENE, WISH, '不安'),
    ('友人と家でうどんを食べた。', WISH, '平穏'),
    ('姉は家でうどんを食べた。', WISH, '平穏'),
    ('葵と小説を読んだ。', WISH, '平穏'),
    ('誘いを断られて家でうどんを食べた。', WISH, '平穏'),
    ('いつか家でうどんを食べたい。', WISH, '平穏'),
    ('うどんは食べなかった。', WISH, '平穏'),
    ('うどんを食べた。友達も来た。', WISH, '平穏'),
])
def test_skip_different_actors_uncertainty_or_contradictions(event, memo, mood):
    assert not receive(_request(memo, event, mood), receipt(memo), bare=True)


def _focused_req(memo, event, mood='平穏'):
    import json
    from cocolon_meaning_experience_engine.natural_reply import INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION

    req = _request(memo, event, mood)
    writer = json.loads(req.writer_material_json)
    writer.update(source_context_version=INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION,
                  initial_observation_follow=dict(kind='気持ち', excerpt='ほっとした。', anchor=None, feeling='ほっとした'))
    return replace(req, writer_material_json=json.dumps(writer, ensure_ascii=False))


def test_scene_can_supply_solo_activity_but_a_feeling_cannot_supply_its_duration():
    from cocolon_meaning_experience_engine.diary_attribution import review
    from cocolon_meaning_experience_engine.natural_reply import (
        INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION, _validate_initial_observation_follow)
    import json

    memo = '今日はひとりで描きたかったから、ちょうどよかった。ほっとした。'
    event = '午後は家の机で、ひとりで窓辺の鉢植えをスケッチした。'
    prefix = '「ほっとした。」\n\n'
    draft = prefix + 'ようやく、ほっとできましたね。'
    req = _focused_req(memo, event)
    response = review(req, draft)
    assert response and response.startswith(prefix) and '鉢植え' in response and '描きたかった' in response
    assert 'ようやく' not in response and '待' not in response
    _validate_initial_observation_follow(response[len(prefix):],
        json.loads(req.writer_material_json)['initial_observation_follow'], INITIAL_OBSERVATION_FOLLOW_CONTEXT_VERSION)
    assert not review(req, response)
    assert not review(req, prefix + '窓辺の鉢植えをスケッチしたのですね。')
    assert not review(_focused_req(memo, event.replace('ひとりで', '姉が')), draft)
    assert not review(_focused_req(memo, event.replace('ひとりで', '')), draft)
    assert not review(_focused_req(memo, event, '喜び'), draft)


@pytest.mark.parametrize('event,memo', [
    ('家族が出かけたあと、居間でひとり、毛布にくるまってラジオを聴いた。', 'ずっとひとりの時間がほしかった。心底くつろげたなあ。'),
    ('夕方、公園で一人で夕日を見た。', '前から一人の時間が欲しかった。すっかり落ち着いた。'),
    ('ひとりで久々にピアノを弾いた。', 'ひとりで集中したかった。少し安心した。'),
])
def test_confirmed_moment_only_repairs_an_echo(event, memo):
    req = _request(memo, event, '平穏')
    resp = receive(req, receipt(memo), bare=True)
    assert resp and event.removesuffix('。').split('、')[-1] in resp and memo.split('。')[1] in resp
    assert not receive(req, resp, bare=True)
    assert not receive(req, receipt(memo))
    assert not receive(replace(req, eius_reread=True), receipt(memo), bare=True)


@pytest.mark.parametrize('event', [
    '叔母は家でひとり、毛布にくるまってラジオを聴いた。', '葵がひとりでラジオを聴いた。',
    'ひとりでラジオを聴きたかった。', 'ひとりでラジオを聴く予定だった。', 'ひとりでラジオを聴かなかった。',
    'ひとりでラジオを聴いた。あとで友人が来た。', '「ひとりでラジオを聴いた」と言われた。',
    'ひとりでケイがラジオを聴いた。', '居間で友達とラジオを聴いた。', '居間でひとり、ラジオを聴いたふりをした。',
])
def test_does_not_supply_an_actor_or_supply_a_result_from_a_plan(event):
    memo = 'ずっとひとりの時間がほしかった。心底くつろげたなあ。'
    assert not receive(_request(memo, event, '平穏'), receipt(memo), bare=True)


def test_a_wish_does_not_establish_that_the_activity_was_solo():
    req = _request('ひとりの時間が欲しかった。少し落ち着いた。', '図書館で小説を読んだ。', '平穏')
    draft = '図書館でゆっくり小説を読んで、ひとりの時間を持てたのですね。'
    reply = receive(req, draft, bare=True)
    assert '図書館で小説を読んだ' in reply and 'ひとりの時間がほしかった' in reply
    assert '持てた' not in reply and '過ごせた' not in reply
    assert not receive(req, reply, bare=True)
    assert not receive(req, 'ひとりの時間がほしかったと感じられたのですね。', bare=True)
    assert not receive(req, draft, bare=False)


def test_even_a_qualified_feeling_does_not_establish_a_solo_activity():
    memo = 'ひとりで過ごしたかった。少しほっとした。'
    event = '今日はカフェで日記を書いた。'
    draft = 'カフェで日記を書きながら、ひとりで過ごす時間に少しほっとしたのですね。'
    req = _request(memo, event, '平穏', degree='weak')
    reply = receive(req, draft, bare=True)
    assert reply and 'カフェで日記を書いた' in reply and 'ひとりで過ごしたかった' in reply
    assert '少しほっとした' in reply and '過ごす時間に' not in reply
    assert not receive(req, reply, bare=True)
    assert not receive(_request(memo, 'ひとりで日記を書いた。', '平穏'), draft, bare=True)
    assert not receive(_request('妹は' + memo, event, '平穏'), draft, bare=True)


def test_rejected_echo_can_return_to_the_actual_activity_without_assigning_the_wish():
    import json
    from cocolon_meaning_experience_engine.diary_alignment import separate_follow
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply, QWEN_9B_NATURAL_ALIAS, validate_reply

    memo = 'ひとりで過ごしたかった。少しほっとした。'
    event = '今日はカフェで日記を書いた。'
    draft = '「少しほっとした。」\n\n少しほっとしたのですね。'
    req = _focused_req(memo, event)
    writer = json.loads(req.writer_material_json)
    writer['initial_observation_follow'].update(excerpt='少しほっとした。', feeling='少しほっとした')
    req = replace(req, writer_material_json=json.dumps(writer))
    result = separate_follow(req, writer, draft)
    assert result and result.count('少しほっとした') == 1
    assert 'カフェで日記を書いた' in result and 'ひとりで過ごしたかった' in result
    assert 'ひとりで過ごせ' not in result
    reply = NaturalReply(result, QWEN_9B_NATURAL_ALIAS, req.source_prefix_ref)
    assert validate_reply(reply, req, check_pre_question=True).text == result
    assert not separate_follow(req, writer, draft + '何がありましたか？')
    assert not separate_follow(replace(req, eius_reread=True), writer, draft)
    assert not separate_follow(replace(req, recipient_display_name_call='小林さん'), writer, draft)
    assert not separate_follow(req, writer, result)
