"""Preserve uncredited speech and intervening events without attributing them."""
import pytest

from cocolon_meaning_experience_engine.piece_semantic_admission import PieceSemanticUnsupported
from test_piece_later_replies import (
    BACKGROUND, PROFILE, PieceContractError, _candidate, _request,
    check_blocks, long_piece_memo_span, prepare_piece_model_request,
)


SCENES = (
    '私は父と姉に年賀状の写真について相談した。父は「雪の日の写真がいい」と言った。「顔がよく見えるほうがいいよ」という声もあった。姉は「猫と一緒に写ってるのはどう？」と聞いた。私は猫と写った写真を選んだ。',
    '僕は叔母といとこに祖父のお祝いについて相談した。「花はどう？」と叔母が聞いた。\n「食べ物もいいね」と声がした。いとこは「果物なら一緒に食べられるよ」と言った。僕はみかんを買った。',
    'わたしは夫と息子と夕飯について話した。息子は「グラタンがいい」と言った。「牛乳が残ってないよ」と返事があった。夫は「僕が買ってくるよ」と答えた。\nわたしはグラタンを作った。',
    '私は妹と兄に夏休みの集まりについて相談した。妹は「海岸はどう？」と聞いた。「波が高いかも」。兄は「屋内のほうが安心だよ」と言った。私は水族館に決めた。',
    '僕は先輩と同期に演奏会について相談した。先輩は「朝から集まろう」と言った。僕は集合時刻を八時に決めた。\n「始発でも間に合わないよ」という声があった。同期が「九時なら大丈夫」と答えた。僕は集合時刻を九時に変えた。',
    '私は祖母と母に週末の朝市について相談した。\n母が「散歩がてら行こう」と言った。「足元が凍ってるよ」と聞こえた。祖母は「私は家で待ってる」と言った。私は家に残ることにした。',
    '私は遠足の集合場所を時計台に決めた。台所でお湯が沸いた。私は集合場所を時計台から駅前に変えた。私は集合場所を駅前から公園に変更した。',
    '僕は知人を招く日の献立をカレーに決めた。\n宅配便が届いた。僕は献立をシチューに変更した。玄関のチャイムが鳴った。僕は献立をシチューからカレーに戻した。',
    '私は弟に町内の清掃について相談した。私は参加することにした。洗濯物を干した。私は参加を見送ることにした。\n昼ご飯を食べた。私は参加すると決めた。',
    '私は同級生に同窓会について相談した。私は会計を断ることにした。\n雨が止んだ。私は会計を引き受けることにした。私は会計を断ると決めた。',
    '僕は上映会の会場を講堂に決めた。僕は開始時刻を二時にした。コーヒーを飲んだ。僕は会場を小ホールに変えた。\n窓を閉めた。僕は開始時刻を三時に決め直した。',
    'わたしは日帰り旅行の行き先を港に決めた。わたしは行き先を港から高原に変えた。\n食器を洗った。わたしは行き先を高原から湖に変更した。わたしは行き先を湖から港に戻した。',
)
(PHOTO, BIRTHDAY, DINNER, BEACH, CONCERT, MARKET, OUTING, MENU, CLEANUP,
 REUNION, CINEMA, JOURNEY) = SCENES
RETURN = ('私は父と姉に年賀状の写真について相談した。父は「雪の日の写真がいい」と言った。'
          '姉は「猫はどう？」と聞いた。「どちらも入れようよ」と言った。'
          '父は「二枚なら入るよ」と答えた。私は二枚を選んだ。')


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('scene', SCENES + (RETURN,))
def test_keep_all_turns_events_and_decisions_in_their_own_paragraphs(tier, scene):
    check_blocks(tier, scene)


@pytest.mark.parametrize('scene,changed', [
    (PHOTO, PHOTO.replace('という声もあった', 'と父が言った')),
    (BIRTHDAY, BIRTHDAY.replace('と声がした', 'といとこが答えた')),
    (DINNER, DINNER.replace('「牛乳が残ってないよ」と返事があった。', '')),
    (BEACH, BEACH.replace('「波が高いかも」。', '兄が「波が高いかも」と言った。')),
    (CONCERT, CONCERT.replace('間に合わないよ', '間に合うよ')),
    (MARKET, MARKET.replace('「私は家で待ってる」', '「祖母は家で待ってる」')),
    (OUTING, OUTING.replace('お湯が沸いた。', 'お湯が沸いたので、')),
    (MENU, MENU.replace('僕は献立をシチューに変更した。', '')),
    (CLEANUP, CLEANUP.replace('私は参加を見送ることにした。', '')),
    (REUNION, REUNION.replace('雨が止んだ。', '雨が止んだから、')),
    (CINEMA, CINEMA.replace('小ホール', '講堂')),
    (JOURNEY, JOURNEY.replace('行き先を湖から港に戻した', '行き先を高原から港に戻した')),
])
def test_reject_implied_speakers_invented_causes_and_truncated_history(scene, changed):
    with pytest.raises(PieceContractError):
        _candidate(scene, changed.splitlines())


@pytest.mark.parametrize('scene', [
    PHOTO.replace('姉は「猫', '父は「猫'),
    BIRTHDAY.replace('と叔母が聞いた', 'と声がした'),
    DINNER.replace('と答えた', 'と言い直した'),
    RETURN.replace('父は「二枚なら入るよ」と答えた。', ''),
    CONCERT.replace('同期が「九時', '先生が「九時'),
    MARKET.replace('私は家に残る', '祖母は家に残る'),
    OUTING.replace('駅前から公園', '時計台から公園'),
    MENU.replace('宅配便が届いた。', '母から返事が届いた。'),
    CLEANUP.replace('洗濯物を干した。', '兄が洗濯物を干した。'),
    REUNION.replace('私は会計を引き受ける', '同級生は会計を引き受ける'),
    CINEMA.replace('窓を閉めた。', '予定を白紙に戻して窓を閉めた。'),
    JOURNEY.replace('湖から港に戻した', '湖から海に戻した'),
])
def test_do_not_choose_a_shorter_part_of_an_unresolved_account(scene):
    assert long_piece_memo_span(BACKGROUND + scene) is None


@pytest.mark.parametrize('scene,addendum', [
    (PHOTO, 'あの声の主は姉だった。'),
    (BIRTHDAY, '途中の声は叔母だった。'),
    (DINNER, '牛乳が残っていないと言ったのは息子だ。'),
    (BEACH, '波のことは私の言葉だ。'),
    (CONCERT, '最終的に十一時に変えた。'),
    (MARKET, '訂正、朝市に行った。'),
    (OUTING, '駅前に戻した。'),
    (MENU, '最後はハンバーグにした。'),
    (CLEANUP, '本当は参加しなかった。'),
    (REUNION, '雨が止んだことが理由だった。'),
    (CINEMA, '開始時刻は元に戻した。'),
    (JOURNEY, '行き先を変えた。'),
])
def test_reopened_decision_or_recovered_voice_requires_the_whole_account(scene, addendum):
    assert long_piece_memo_span(BACKGROUND + scene + '\n' + addendum) is None
    assert long_piece_memo_span(BACKGROUND + scene, action=addendum) is None
    with pytest.raises(PieceSemanticUnsupported, match='unresolved_revision'):
        prepare_piece_model_request(_request(scene, addendum, 'free'), realization_profile=PROFILE)


def test_putting_a_wallet_back_does_not_revise_the_destination():
    memo = BACKGROUND + JOURNEY
    span = long_piece_memo_span(memo, action='財布をかばんに戻した。')
    assert memo[slice(*span)] == JOURNEY
