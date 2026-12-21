"""A later unmarked choice belongs only to an unbroken authored sequence."""
import pytest

from cocolon_meaning_experience_engine.piece_semantic_admission import PieceSemanticUnsupported
from test_piece_later_replies import (
    BACKGROUND, PROFILE, PieceContractError, _candidate, _request, check_blocks,
    long_piece_memo_span, prepare_piece_model_request,
)


SCENES = (
    '私は兄と妹に音楽会について相談した。兄は「午前がいい」と言った。妹が「夕方なら行ける」と答えた。私は開始時刻を十時に決めた。開始時刻を五時に変えた。開始時刻を十時に戻した。',
    '僕は父と姉に遠足について相談した。父が「駅はどう？」と聞いた。姉は「広場なら近いよ」と言った。\n僕は集合場所を広場にした。集合場所を広場から駅に変更した。',
    'わたしは同僚と後輩に納涼会について相談した。同僚は「当日なら手伝える」と言った。「準備はどうする？」と後輩が聞いた。わたしは受付を引き受けると決めた。受付を断ることにした。',
    '私は母と弟に餅つきについて相談した。母は「早く集まろう」と言った。弟は「朝は寒いよ」と答えた。\n私は集合時間を七時にした。集合時間を八時に決め直した。集合時間を九時に変えた。',
    '僕は祖父と祖母に新年会について相談した。祖母は「近くがいい」と言った。「駅前はどう？」と祖父が聞いた。僕は会場を公民館に決めた。会場を公民館から駅前に変えた。会場を公民館に戻した。',
    'わたしは友人と先輩に朗読会について相談した。「夕方ならどう？」と友人が聞いた。先輩は「夜なら空いてる」と答えた。わたしは参加することにした。\n参加を見送ることにした。参加すると決めた。',
    '私は弟に商店街のお祭りについて相談した。私は会計を断ると決めた。売り子を引き受けると決めた。\n訂正、会計を引き受けると決めた。目覚ましが鳴った。再訂正、会計を断ると決めた。',
    '僕は友人に文化祭について相談した。僕は音響を引き受けることにした。照明を断ることにした。窓を開けた。訂正、照明を引き受けることにした。再訂正、照明を断ることにした。',
    'わたしは姉に発表会について相談した。わたしは進行を引き受けると決めた。記録を断ると決めた。\n雨が止んだ。訂正、進行を断ると決めた。訂正、記録を引き受けると決めた。',
    '私は母に地域の運動会について相談した。私は審判を断ることにした。放送を引き受けることにした。食器を洗った。私は審判を引き受けることにした。放送を断ることにした。',
    '僕は先生に卒業式について相談した。僕は伴奏を引き受けると決めた。司会を断ると決めた。\nお茶を飲んだ。僕は司会を引き受けると決めた。伴奏を断ると決めた。',
    'わたしは祖母に町内の催しについて相談した。わたしは受付を断ることにした。案内を引き受けることにした。夕飯を食べた。わたしは受付を引き受けることにした。案内を断ることにした。',
)
(CONCERT, TRIP, PARTY, MORNING, NEW_YEAR, READING, FAIR, SCHOOL, RECITAL,
 RACE, GRADUATION, DISTRICT) = SCENES


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('scene', SCENES)
def test_keep_all_turns_and_unmarked_updates_without_writing_a_subject(tier, scene):
    check_blocks(tier, scene)


@pytest.mark.parametrize('scene', [
    '音楽会の相談で、' + CONCERT.split('。', 1)[1],
    '新年会の相談で、' + NEW_YEAR.split('。', 1)[1],
    '朗読会の相談で、' + READING.split('。', 1)[1],
    '餅つきの相談で、' + MORNING.split('。', 1)[1],
])
def test_first_person_in_the_middle_of_a_dialogue(scene):
    check_blocks('plus', scene)


@pytest.mark.parametrize('scene, changed', [
    (CONCERT, CONCERT.replace('開始時刻を五時', '私は開始時刻を五時')),
    (TRIP, TRIP.replace('広場から駅', '駅から広場')),
    (PARTY, PARTY.replace('受付を断る', '後輩は受付を断る')),
    (MORNING, MORNING.replace('集合時間を八時に決め直した。', '')),
    (NEW_YEAR, NEW_YEAR.replace('会場を公民館に戻した。', '')),
    (READING, READING.replace('参加を見送ることにした。', '')),
    (FAIR, FAIR.replace('目覚ましが鳴った。', '目覚ましが鳴ったので、')),
    (SCHOOL, SCHOOL.replace('再訂正、照明', '再訂正、音響')),
    (RECITAL, RECITAL.replace('訂正、進行', '訂正、わたしは進行')),
    (RACE, RACE.replace('放送を断ることにした。', '放送を断った。')),
    (GRADUATION, GRADUATION.replace('お茶を飲んだ。', '')),
    (DISTRICT, DISTRICT.replace('案内を断る', '案内を引き受ける')),
])
def test_no_supplying_pronouns_or_changed_outcomes(scene, changed):
    with pytest.raises(PieceContractError):
        _candidate(scene, changed.splitlines())


@pytest.mark.parametrize('scene', [
    CONCERT.replace('私は開始時刻', '開始時刻'),
    TRIP.replace('広場から駅', '庭から駅'),
    TRIP.replace('集合場所を広場から', '兄は集合場所を広場から'),
    PARTY.replace('受付を断る', '誰かが受付を断る'),
    PARTY.replace('受付を断る', '「わかった」。受付を断る'),
    PARTY.replace('受付を断る', '同僚が「はい」と答えた。受付を断る'),
    PARTY.replace('わたしは受付', '受付'),
    PARTY.replace('受付を断る', '音響を断る'),
    MORNING.replace('弟は', '母は'),
    MORNING.replace('集合時間を八時', '開始時間を八時'),
    NEW_YEAR.replace('会場を公民館に戻した', '会場を公園に戻した'),
    READING.replace('参加を見送る', '先生は参加を見送る'),
    FAIR.replace('私は会計', '会計'),
    FAIR.replace('目覚ましが鳴った', '弟が目覚ましを止めた'),
    FAIR.replace('目覚ましが鳴った', '電話が鳴った'),
    FAIR.replace('売り子', '弟の役'), FAIR.replace('売り子', '後輩'),
    FAIR.replace('売り子', '佐藤'), FAIR.replace('売り子', '非公開'),
    FAIR.replace('売り子', '訂正'), FAIR.replace('売り子', '会計'),
    FAIR.replace('再訂正、会計', '再訂正、売り子'),
    SCHOOL.replace('窓を開けた', '父が窓を開けた'),
    SCHOOL.replace('窓を開けた', '母と窓を開けた'),
    SCHOOL.replace('照明を断ることにした。窓', '同僚は照明を断ることにした。窓'),
    SCHOOL.replace('訂正、照明を引き', '訂正、音響を引き'),
    RECITAL.replace('訂正、進行', '訂正、司会'),
    RECITAL.replace('訂正、進行', '訂正、妹は進行'),
    RECITAL.replace('訂正、進行', '再訂正、進行'),
    RECITAL.replace('雨が止んだ', '姉が食器を洗った'),
    RACE.replace('私は審判を引き', '審判を引き'),
    RACE.replace('放送を引き', '友人は放送を引き'),
    GRADUATION.replace('お茶を飲んだ', '田中が紅茶を飲んだ'),
    GRADUATION.replace('司会を断る', '別の先生は司会を断る'),
    GRADUATION.replace('伴奏を断る', '母は伴奏を断る'),
    DISTRICT.replace('夕飯を食べた', '弟が夕飯を食べた'),
    DISTRICT.replace('案内を断る', '案内をするのを断る'),
    DISTRICT.replace('受付を引き受ける', '案内を引き受ける'),
])
def test_a_new_speaker_or_untracked_decision_breaks_continuity(scene):
    assert long_piece_memo_span(BACKGROUND + scene + '\n' + BACKGROUND) is None


@pytest.mark.parametrize('scene,update', [
    (CONCERT, '五時に変えたのは妹だった。'),
    (CONCERT, '決めたのは父だった。'),
    (TRIP, '集合場所を港に変更したのは姉だった。'),
    (PARTY, '受付を引き受けるのは後輩だった。'),
    (FAIR, '会計を引き受けるのは弟だった。'),
    (FAIR, '会計は弟の担当だった。'),
    (FAIR, '担当者は妹だった。'),
    (FAIR, '会計から司会へ変えた。'),
    (FAIR, '最終的に会計は弟に任せた。'),
    (FAIR, '決定は兄に任せた。'),
    (SCHOOL, '音響も取りやめた。'),
    (RECITAL, '実は創作だった。'),
    (GRADUATION, '最後の判断を取り消した。'),
])
def test_never_drop_a_later_change_in_either_field(scene, update):
    assert long_piece_memo_span(BACKGROUND + scene, action=update) is None
    assert long_piece_memo_span(BACKGROUND + scene + '\n' + update) is None
    with pytest.raises(PieceSemanticUnsupported, match='unresolved_revision'):
        prepare_piece_model_request(_request(scene, update, 'free'), realization_profile=PROFILE)


def test_keep_a_complete_additional_change_but_never_drop_the_same_action():
    update = '集合場所を港に変更した。'
    check_blocks('premium', TRIP + '\n' + update)
    assert long_piece_memo_span(BACKGROUND + TRIP, action=update) is None
