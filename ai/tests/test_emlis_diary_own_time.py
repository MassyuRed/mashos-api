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
