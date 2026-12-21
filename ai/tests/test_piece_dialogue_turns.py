"""A scene remains a single account across changes of speaker and decision."""
import pytest

from cocolon_meaning_experience_engine.piece_semantic_admission import PieceSemanticUnsupported
from test_piece_later_replies import (
    BACKGROUND, PROFILE, PieceContractError, _candidate, _request,
    check_blocks, long_piece_memo_span, prepare_piece_model_request,
)


SCENES = (
    '私は父と母に写真を飾る場所について相談した。父は「玄関がいい」と言った。母は「階段の横がいい」と答えた。父は「やっぱり居間かな」と言い直した。母は「廊下の突き当たりにしよう」と言い直した。私は居間を選んだ。',
    '僕は先輩と後輩に練習場所について相談した。「音楽室が空いてるよ」と先輩が言った。後輩は「体育館に行こう」と答えた。\n「ごめん、空いてるのは講堂だ」と先輩が言い直した。後輩は「体育館の裏にしよう」と言い直した。僕は講堂に決めた。',
    'わたしは夫と娘とお弁当のおかずについて話した。娘が「卵がいい」と言った。「魚はどう？」と夫が聞いた。娘は「甘い卵焼きがいい」と言い換えた。「鮭はどう？」と夫が言い直した。\nわたしは卵焼きを作った。',
    '私は姉と妹と弟に祖母への贈り物について相談した。妹は「花がいい」と言った。弟は「写真をあげよう」と言った。「私も花がいい」と姉が答えた。妹は「花束にしよう」と言い直した。私は花束を注文した。',
    '僕は先生と先輩と同級生に合宿の日程について相談した。\n先生は「連休にしよう」と言った。「週末なら行けます」と同級生が答えた。先輩は「木曜からならどう？」と聞いた。先生は「金曜からでもいいよ」と答えた。僕は金曜に決めた。',
    '私は父と母と兄と冬の旅行について話した。兄は「雪を見たい」と言った。父は「温泉はどう？」と聞いた。母は「海の近くがいい」と答えた。\n私は海辺の温泉を選んだ。',
    '私は兄と妹に帰省について相談した。兄は「木曜に出よう」と言った。私は出発日を木曜に決めた。妹は「金曜まで授業があるよ」と言った。私は出発日を木曜から土曜に変えた。',
    '僕は先輩と後輩に地域のお祭りについて相談した。\n「司会をお願いできる？」と先輩が聞いた。僕は司会を引き受けることにした。後輩は「準備と時間が重なるよ」と言った。僕は司会を断ることにした。',
    '私は姉と弟に週末のバザーについて相談した。姉は「一緒に出ようよ」と言った。私は参加すると決めた。\n弟は「当日は大雨の予報だよ」と言った。私は参加しないことにした。',
    'お花見の相談で、弟は「橋の下にしよう」と言った。私は集合場所を橋の下に決めた。姉は「川沿いの道が工事中だよ」と言った。私は集合場所を駅前に変えた。弟は「駅前は混むよ」と答えた。私は集合場所を図書館の前に決め直した。',
    '発表会の相談で、先輩は「出てみたら？」と言った。僕は参加することにした。同期が「研修と重なるよ」と言った。僕は参加を見送ることにした。\n「研修は別の日だよ」と先輩が答えた。僕は参加すると決めた。',
    '引っ越しの相談で、母が「土曜なら手伝えるよ」と言った。わたしは日程を土曜にした。父が「日曜はどう？」と聞いた。わたしは日程を土曜から日曜に変更した。\n母は「日曜は仕事だよ」と言った。わたしは日程を日曜から土曜に戻した。',
)
(ROOM, MUSIC, LUNCH, BOUQUET, CAMP, TRIP, HOME, FESTIVAL, BAZAAR,
 PICNIC, RECITAL, MOVE) = SCENES
PARALLEL = (
    '音読会の相談で、先輩は「図書室がいいね」と言った。私は会場を図書室に決めた。後輩は「十時なら空いてるよ」と言った。私は開始時刻を十時にした。私は会場を図書室から中庭に変えた。私は開始時刻を十時から午後一時に変更した。',
    '町内の夏祭りの相談で、姉は「司会をお願い」と言った。僕は司会を引き受けることにした。兄は「受付もどう？」と聞いた。僕は受付を断ることにした。\n僕は司会を断ることにした。僕は受付を引き受けることにした。',
    '私は同僚と同期に忘年会について相談した。同期が「一緒に行かない？」と聞いた。私は参加することにした。同僚は「幹事は私がやるよ」と言った。私は幹事を断ることにした。私は参加を見送ることにした。',
    '私は先輩と同期に合唱祭について相談した。同期は「体育館がいいかも」と言った。私は会場を体育館に決めた。\n先輩が「金曜にしよう」と言った。私は曜日を金曜にした。私は会場を体育館から講堂に変えた。',
    '春の旅行の相談で、父は「桜を見に行こうよ」と言った。僕は行き先を京都に決めた。母は「宿はどこにする？」と聞いた。僕は宿泊先を駅前の旅館にした。僕は行き先を京都から奈良に変えた。僕は行き先を奈良から京都に戻した。',
    '山登りの相談で、弟は「日曜なら空いてる」と言った。わたしは曜日を日曜にした。姉は「駅まで迎えに行くよ」と言った。わたしは集合場所を駅前にした。わたしは曜日を日曜から土曜に変えた。\nわたしは集合場所を駅前から公園に変更した。',
)
(READING, DUTIES, PARTY, CHOIR, SPRING, HIKE) = PARALLEL


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('scene', SCENES + PARALLEL)
def test_keep_complete_scene_and_every_intermediate_choice(tier, scene):
    check_blocks(tier, scene)


@pytest.mark.parametrize('scene,altered', [
    (ROOM, ROOM.replace('父は「やっぱり', '母は「やっぱり')),
    (MUSIC, MUSIC.replace('先輩が言い直した', '後輩が言い直した')),
    (LUNCH, LUNCH.replace('「魚はどう？」と夫が聞いた。', '')),
    (BOUQUET, BOUQUET.replace('姉が答えた', '妹が答えた')),
    (TRIP, TRIP.replace('父は「温泉はどう？」と聞いた。', '')),
    (HOME, HOME.replace('木曜から', '')),
    (FESTIVAL, FESTIVAL.replace('断ることにした', '断った')),
    (BAZAAR, BAZAAR.replace('参加しないことにした', '参加することにした')),
    (PICNIC, PICNIC.replace('私は集合場所を駅前に変えた。', '')),
    (RECITAL, RECITAL.replace('僕は参加を見送ることにした。', '')),
    (MOVE, MOVE.replace('日曜から土曜に戻した', '土曜から日曜に変更した')),
    (DUTIES, DUTIES.replace('僕は受付を断ることにした。', '')),
    (HIKE, HIKE.replace('駅前から公園に変更した', '公園から駅前に変更した')),
])
def test_model_cannot_change_voices_omit_turns_or_promote_intent_to_action(scene, altered):
    with pytest.raises(PieceContractError):
        _candidate(scene, altered.splitlines())


@pytest.mark.parametrize('scene', [
    ROOM.replace('母は「階段', '「階段'),
    MUSIC.replace('先輩が言い直した', '同期が言い直した'),
    LUNCH.replace('娘が「卵がいい」と言った', '娘が「卵がいい」と言い直した'),
    BOUQUET.replace('姉が答えた', '弟が答えた'),
    CAMP.replace('先輩は「', '後輩は「'),
    TRIP.replace('父と母と兄と', '父と母と父と'),
    HOME.replace('木曜から土曜に変えた', '水曜から土曜に変えた'),
    HOME.replace('出発日を木曜から', '曜日を木曜から'),
    FESTIVAL.replace('司会を断る', '受付を断る'),
    BAZAAR.replace('私は参加しない', '弟は参加しない'),
    PICNIC.replace('駅前に変えた', '駅前に戻した'),
    RECITAL.replace('僕は参加を見送る', '私は参加を見送る'),
    MOVE.replace('日曜から土曜に戻した', '日曜から月曜に戻した'),
    MOVE.replace('日曜から土曜に戻した', '金曜から土曜に戻した'),
    READING.replace('図書室から中庭', '十時から中庭'),
    DUTIES.replace('僕は受付を引き受ける', '兄は受付を引き受ける'),
    PARTY.replace('私は参加を見送る', '同期は参加を見送る'),
    CHOIR.replace('曜日を金曜にした', '場所を講堂にした'),
    SPRING.replace('奈良から京都に戻した', '京都から奈良に戻した'),
    HIKE.replace('駅前から公園に変更した', '土曜から公園に変更した'),
])
def test_no_guess_about_missing_people_prior_values_or_author(scene):
    assert long_piece_memo_span(BACKGROUND + scene) is None


@pytest.mark.parametrize('scene,continuation', [
    (MOVE, 'わたしは日程を金曜に変えた。'),
    (HOME, '私は出発日を金曜に戻した。'),
    (TRIP, '私は山の温泉を選び直した。'),
    (FESTIVAL, '僕は司会を引き受けた。'),
    (RECITAL, '僕は参加しなかった。'),
    (BAZAAR, '参加した。'),
    (BOUQUET, '追加で「菓子も贈ろう」と姉が言った。'),
    (ROOM, '夢の中の話だった。'),
])
def test_a_later_correction_or_action_must_not_be_detached(scene, continuation):
    assert long_piece_memo_span(BACKGROUND + scene + '\n' + continuation) is None
    assert long_piece_memo_span(BACKGROUND + scene, action=continuation) is None
    with pytest.raises(PieceSemanticUnsupported, match='unresolved_revision'):
        prepare_piece_model_request(_request(scene, continuation, 'free'), realization_profile=PROFILE)


def test_unrelated_action_does_not_block_the_conversation():
    memo = BACKGROUND + MOVE
    span = long_piece_memo_span(memo, action='帰りに図書館で本を返した。')
    assert memo[slice(*span)] == MOVE
