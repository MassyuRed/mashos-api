"""Preserve literal repeated statements, speaker gaps and corrections in order."""
import pytest

from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from piece_v2_content_policy import _count_essay_stops, _validate_text_envelope
from test_piece_linked_diary import test_exact_source_blocks_and_rejection_of_altered_reasons as check_blocks
from test_piece_model_long_memo import BACKGROUND, PieceContractError
from test_piece_multiple_interactions import _candidate


STATEMENTS = (
    '私は妹と潮干狩りについて話した。妹は「長靴がいるよ」と言った。妹は「長靴がいるよ」と言った。私は長靴を用意した。',
    '僕は父と彫刻展について話した。\n父は「音声案内がいい」と言った。父は「音声案内がいい」と言った。父は「音声案内がいい」と言った。\n僕は音声案内を借りた。',
    '私は同僚と先輩に山小屋の予約について相談した。先輩は「相部屋がいい」と言った。同僚は「個室がいい」と言った。先輩は「相部屋がいい」と言った。\n私は個室を予約した。',
    '僕は祖母に庭の木について相談した。\n「祖母：柿の木は残したい。祖母：柿の木は残したい」と言われた。僕は柿の木を残すことにした。',
    '私は友人と夕涼みについて話した。やり取りを「友人：橋の上は涼しいよ。私：公園はどう？友人：橋の上は涼しいよ」と記録した。\n私は橋に向かった。',
    '私は姉と兄に船旅について相談した。\n「姉：私は窓際がいい。兄：僕は通路側がいい。姉：私は窓際がいい」と言われた。\n私は通路側を選んだ。',
    '集合時間の相談で、弟「早い方がいい」。姉「九時にしよう」。弟「早い方がいい」。私は八時に決めた。',
    '僕は後輩と校内放送について話した。後輩は「原稿を読みたい」と言った。\n後輩は「原稿を読みたい」と言った。僕は原稿を渡した。',
    '開店日の相談で、母「土曜がいい」。父「金曜にしよう」。母「土曜がいい」。父「金曜にしよう」。\n私は日曜に決めた。',
)
DECISIONS = (
    '私は先生に野鳥観察会について相談した。私は参加すると決めた。\n訂正。私は参加を見送ることにした。再訂正。私は参加することにした。',
    '僕は上司に農園見学について相談した。僕は参加しないと決めた。訂正して、僕は参加すると決めた。\nもう一度訂正して、僕は参加を見送ることにした。',
    '私は友人に合宿の交通手段について相談した。私は電車を選んだ。\n訂正。私はバスを選んだ。再訂正。私は自転車を選んだ。',
    '私は同僚に防災訓練について相談した。私は参加すると決めた。\n訂正：私は参加しないと決めた。再訂正：私は参加すると決めた。',
    '僕は姉に焼き物市について相談した。僕は参加すると決めた。\n姉に焼き物市についてもう一度相談した。訂正。僕は参加しないと決めた。再訂正。僕は参加すると決めた。',
    '私は兄に釣り大会について相談した。私は参加を見送ると決めた。訂正。私は参加すると決めた。\n再訂正。家で休みたかったので、私は参加を見送ることにした。',
    '私は父に収穫体験について相談した。私は参加すると書いた。訂正。私は参加しないと書いた。再訂正。私は最初から参加すると決めていた。',
    '私は母に仮装行列について相談した。私は参加すると決めた。訂正して、私は参加しないと決めた。\n再訂正して、私は参加すると決めた。もう一度訂正して、私は参加しないと決めた。',
    '僕は同級生に版画展について相談した。僕は参加すると決めた。訂正。僕は参加しないと決めた。訂正。僕は参加すると決めた。',
)
UNNAMED = (
    '私は父と母に帰省の手段について相談した。\n「父：車で行こう。電車の方が楽だよ。母：座れるといいね」と言われた。\n私は電車で帰ることにした。',
    '僕は姉と妹に休日の昼食について相談した。二人の返事は「麺がいい。私はパンがいい」だった。\n僕はご飯を炊いた。',
    '私は同僚と後輩に備品について相談した。「同僚：赤がいい。私は青がいい。後輩：黒なら使える」と言われた。私は白を選んだ。',
    '私は先輩と同期に学園祭について相談した。やり取りを「先輩：模型はどう？映像にしよう。同期：写真がいい」と記録した。\n私は写真を使うことにした。',
    '私は叔母と叔父にお祝いについて相談した。二人の返事は「花がいい。お菓子にしよう」だった。私は花を注文した。',
    '僕は兄と弟に大掃除について相談した。\n「兄：窓は任せて。玄関はどうする？弟：台所をやるよ」と言われた。僕は玄関を掃除した。',
    '私は姉と弟に文化祭の展示について相談した。二人の返事は「姉：絵がいい。私は模型がいい。弟：標本がいい」だった。\n私は模型を展示した。',
    '私は夫と娘に休日の過ごし方について相談した。二人の返事は「公園で遊びたい。図書館に行きたい」だった。私は公園に決めた。',
    '私は先生と先輩に作品の搬入について相談した。やり取りを「台車がいるね。先生：入口は狭いよ。先輩：毛布を使おう」と記録した。\n私は台車を借りた。',
)
ADJACENT_AND_DUTIES = (
    '私は母と父に手土産について相談した。「母：塩せんべいがいい」「羊かんはどう？」「父：日持ちする物がいい」と言われた。\n私は最中を選んだ。',
    '僕は兄と姉に席順について相談した。二人の返事は「私は通路側がいい」「景色が見える方がいい」だった。僕は真ん中の席を選んだ。',
    '私は先輩と後輩に看板の色について相談した。やり取りを「先輩：黄色にしよう」「緑がいい」「後輩：水色なら目立つよ」「先輩：黄色にしよう」と記録した。\n私は水色に決めた。',
    '私は上司に送別会について相談した。私は幹事を引き受けると決めた。\n訂正。私は幹事を断ると決めた。再訂正。私は幹事を引き受けると決めた。',
    '僕は店長に棚卸しについて相談した。僕は集計を断ることにした。訂正：僕は集計を引き受けることにした。\n再訂正：僕は集計を断ることにした。',
    '私は同僚に研究会について相談した。私は司会を引き受けると決めた。訂正して、私は司会を断ると決めた。\nもう一度訂正して、予定が空いたので、私は司会を引き受けると決めた。',
)
SWEETS, SEAT, SIGN, ORGANIZER, COUNT, HOST = ADJACENT_AND_DUTIES
TIDE, TOUR, INN, TREE, BRIDGE, SHIP, TIME, RADIO, OPEN = STATEMENTS
BIRD, FARM, BIKE, DRILL, POTTERY, FISHING, HARVEST, PARADE, PRINT = DECISIONS
TRAVEL, LUNCH, SUPPLIES, SCHOOL, GIFTS, CLEANING, EXHIBIT, HOLIDAY, LOADING = UNNAMED


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('focus', STATEMENTS + DECISIONS + UNNAMED + ADJACENT_AND_DUTIES)
def test_source_positions_and_verbatim_blocks(tier, focus):
    check_blocks(tier, focus)


@pytest.mark.parametrize('focus,altered', [
    (SWEETS, SWEETS.replace('羊かん', '母：羊かん')),
    (SEAT, SEAT.replace('私は通路', '兄：私は通路')),
    (SIGN, SIGN.replace('「先輩：黄色にしよう」', '', 1)),
    (ORGANIZER, ORGANIZER.replace('幹事を断る', '幹事を引き受ける')),
    (COUNT, COUNT.replace('集計を断る', '仕分けを断る', 1)),
    (HOST, HOST.replace('予定が空いたので、', '')),
    (TIDE, TIDE.replace('妹は「長靴がいるよ」と言った。', '', 1)),
    (TOUR, TOUR.replace('父は「音声案内がいい」と言った。', '', 1)),
    (INN, INN.replace('先輩は', '同僚は', 1)),
    (TREE, TREE.replace('祖母：柿の木は残したい。', '')),
    (BRIDGE, BRIDGE.replace('私：', '友人：')),
    (TIME, TIME.replace('弟「早い方がいい」。', '', 1)),
    (RADIO, RADIO.replace('後輩は', '私は', 1)),
    (OPEN, OPEN.replace('土曜', '金曜', 1)),
    (BIRD, BIRD.replace('訂正。私は参加を見送ることにした。再訂正。', '')),
    (FARM, FARM.replace('もう一度訂正して、', '')),
    (BIKE, BIKE.replace('自転車', 'バス')), (DRILL, DRILL.replace('再訂正：', '訂正：')),
    (POTTERY, POTTERY.replace('参加しない', '参加する')),
    (FISHING, FISHING.replace('家で休みたかったので、', '')),
    (HARVEST, HARVEST.replace('最初から', '途中から')),
    (TRAVEL, TRAVEL.replace('電車の方', '母：電車の方')),
    (LUNCH, LUNCH.replace('私はパン', '姉：私はパン')),
    (SCHOOL, SCHOOL.replace('映像に', '先輩：映像に')),
    (GIFTS, GIFTS.replace('花がいい', '叔母：花がいい')),
    (CLEANING, CLEANING.replace('玄関はどうする？', '')),
    (LOADING, LOADING.replace('台車がいるね', '私：台車がいるね')),
])
def test_never_accept_invented_attribution_or_changed_history(focus, altered):
    with pytest.raises(PieceContractError):
        _candidate(focus, altered.splitlines())


@pytest.mark.parametrize('focus', [
    SWEETS.replace('」「', '」と兄が言った。「', 1),
    SWEETS.replace('」「', '」「誰か：', 1),
    SEAT.replace('二人の返事は', '例は'),
    SIGN.replace('後輩：', '部長：'), SIGN.replace('「緑がいい」', '「」'),
    ORGANIZER.replace('幹事を断る', '司会を断る'),
    COUNT.replace('集計を引き受ける', '参加する'),
    HOST.replace('もう一度訂正して、', '仮に、'),
    TIDE.replace('妹は', '姉は', 1), TREE.replace('祖母：', '祖父：', 1),
    TIDE.replace('私は長靴', '妹は長靴'), TOUR.replace('父は', '姉は', 1),
    BIRD.replace('再訂正。私は', '再訂正。友人は'),
    FARM.replace('訂正して、僕は参加すると', '訂正して、僕は参加しないと'),
    BIKE.replace('自転車を選んだ', '参加を見送ると決めた'),
    DRILL.replace('参加しない', '参加する'),
    POTTERY.replace('姉に焼き物市についてもう', '母に焼き物市についてもう'),
    POTTERY.replace('焼き物市', '陶芸体験', 1),
    HARVEST.replace('書いた', '決めた', 1), BIRD + '\n訂正。今はまだ決めていない。',
    TRAVEL.replace('父：', '兄：'), TRAVEL.replace('母：', '誰か：'),
    TRAVEL.replace('電車の方', '：電車の方'), LUNCH.replace('二人の返事は', '家族の返事は'),
    EXHIBIT.replace('私は模型を', '姉は模型を'), GIFTS.replace('」', ''),
    LOADING + '\n誰かが書いた文章を写した。', SCHOOL + '\n訂正。使ったのは映像だった。',
    PRINT + '\n' + OPEN, TIDE + '\n' + LUNCH, TRAVEL + '\nこの話は作り話だ。',
])
def test_unresolved_history_never_selects_a_convenient_prefix(focus):
    assert long_piece_memo_span(BACKGROUND + focus + '\n' + BACKGROUND) is None


def test_a_sign_does_not_exclude_the_writer_but_a_different_author_does():
    title = '案内板には駅の名前が書いてあった。\n'
    memo = BACKGROUND + title + BIRD + '\n' + BACKGROUND
    assert memo[slice(*long_piece_memo_span(memo))] == BIRD
    assert long_piece_memo_span(memo + '\nこの記録は姉が書いた。') is None
    assert long_piece_memo_span(memo, action='この文章は母が書いた。') is None


def test_revision_markers_are_not_a_general_sentence_limit_exception():
    assert _count_essay_stops(POTTERY) == 5
    for text in ['散歩した。' * 7, POTTERY + '帰った。', POTTERY.replace('姉に', '母に', 1),
                 POTTERY.replace('再訂正。', 'それから。'), '訂正。' * 7]:
        with pytest.raises(PieceContractError):
            _validate_text_envelope(text, text.splitlines(), 'short_essay')
