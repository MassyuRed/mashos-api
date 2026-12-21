"""Uncredited quotes and separate events must survive intact, even across revisions."""
import pytest

from cocolon_meaning_experience_engine.piece_semantic_admission import PieceSemanticUnsupported
from test_piece_later_replies import (
    BACKGROUND, PROFILE, PieceContractError, _candidate, _request, check_blocks,
    long_piece_memo_span, prepare_piece_model_request,
)


SCENES = (
    '読書会の相談で、「何を読もうか？」という声がした。母が「短編はどう？」と聞いた。「昔話もいいね」と返事があった。「詩なら持ってるよ」と兄が言った。「詩にしよう」。私は詩集を選んだ。',
    '僕は兄と姉に朝食について相談した。「もうパンはないよ」と聞こえた。兄は「おにぎりならどう？」と聞いた。\n姉が「卵を焼こう」と答えた。「海苔もあるよ」という声があった。僕はおにぎりを作った。',
    '棚の色の相談で、「白がいい」「黒はどう？」。姉が「青だと暗いかな」と言った。妹は「空色なら明るいよ」と答えた。\n「それでいいね」「早く塗ろう」。わたしは空色に決めた。',
    '泊まる場所の相談で、「海のそばがいいな」。父が「駅の近くは？」と聞いた。\n「歩いて海まで行けるよ」という声があった。母は「朝の散歩が楽しみ」と言った。「じゃあ駅前にしよう」と返事があった。私は駅前の宿を選んだ。',
    '私は同僚と後輩にお昼について相談した。\n「屋台に行こう」「今日はお休みだよ」。同僚は「定食屋に行こう」と言った。「混んでないかな」と後輩が聞いた。「もう空いてるよ」と声がした。私は定食屋にした。',
    'お茶の相談で、「冷たいのがいいな」という声があった。姉は「麦茶があるよ」と言った。弟が「僕は紅茶がいい」と答えた。\n「氷はある？」「少しなら」。僕は麦茶を飲んだ。',
    '私は発表会の会場を講堂に決めた。私は開始時刻を午後二時にした。お茶を飲んだ。私は会場を中庭に決め直した。私は開始時刻を午後三時に決め直した。私は会場を講堂に決め直した。',
    '僕は公演の会場を音楽堂に決めた。僕は曜日を金曜にした。\n訂正、会場を劇場にした。窓を開けた。再訂正、僕は会場を音楽堂に決めた。',
    'わたしは陶芸教室の曜日を月曜に決めた。わたしは時間を三時にした。曜日を訂正、金曜にした。夕飯を食べた。時間を訂正、四時にした。曜日を再訂正、火曜にした。',
    '私は妹に子ども会について相談した。私は司会を断ると決めた。私は受付を引き受けると決めた。\n訂正、私は司会を引き受けると決めた。雨が止んだ。再訂正、私は司会を断ると決めた。',
    '僕は集まりの会場を屋上に決めた。僕は開始時刻を十時にした。訂正。僕は会場を食堂に決めた。紅茶を飲んだ。\n再訂正。僕は会場を中庭に決めた。',
    'わたしは遠足の集合場所を正門にした。わたしは集合時間を七時に決めた。食器を洗った。\n訂正、わたしは集合時間を八時にした。訂正、わたしは集合場所を裏門にした。再訂正、わたしは集合時間を九時にした。',
)
(BOOKS, BREAKFAST, PAINT, LODGING, LUNCH, TEA,
 RECITAL, PLAY, POTTERY, CHILDREN, MEETING, OUTING) = SCENES


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('scene', SCENES)
def test_keep_opening_and_closing_words_and_every_intermediate_decision(tier, scene):
    check_blocks(tier, scene)


@pytest.mark.parametrize('scene,changed', [
    (BOOKS, BOOKS.replace('という声がした', 'と母が聞いた')),
    (BREAKFAST, BREAKFAST.replace('という声があった', 'と姉が言った')),
    (PAINT, PAINT.replace('それでいいね', '空色でいいね')),
    (LODGING, LODGING.replace('「海のそばがいいな」。', '')),
    (LUNCH, LUNCH.replace('「今日はお休みだよ」', '')),
    (TEA, TEA.replace('「少しなら」', '「たくさんある」')),
    (RECITAL, RECITAL.replace('私は会場を中庭に決め直した。', '')),
    (PLAY, PLAY.replace('窓を開けた。', '窓を開けたので、')),
    (POTTERY, POTTERY.replace('曜日を再訂正、火曜', '時間を再訂正、火曜')),
    (CHILDREN, CHILDREN.replace('再訂正、私は司会を断る', '再訂正、私は受付を断る')),
    (MEETING, MEETING.replace('再訂正。', '')),
    (OUTING, OUTING.replace('食器を洗った。', '')),
])
def test_no_guessing_speakers_referents_or_reasons_even_if_plausible(scene, changed):
    with pytest.raises(PieceContractError):
        _candidate(scene, changed.splitlines())


@pytest.mark.parametrize('scene', [
    BOOKS.replace('「詩にしよう」。', '「詩にしよう」と言った。'),
    BREAKFAST.replace('と姉に', 'と母に'),
    PAINT.replace('「黒はどう？」', '「黒はどう？」「赤もいいよ」'),
    PAINT.replace('妹は', '姉は'),
    LODGING.replace('母は', '父は'),
    TEA.replace('姉は', '弟は'),
    LUNCH.replace('「屋台', '「「屋台'),
    PLAY.replace('窓を開けた。', '兄が窓を開けた。'),
    PLAY.replace('再訂正、僕は', '再訂正、姉は'),
    PLAY.replace('再訂正、僕は', '再訂正、'),
    POTTERY.replace('時間を訂正', '時間を再訂正'),
    CHILDREN.replace('雨が止んだ', '本人の代わりに返事をした'),
    CHILDREN.replace('雨が止んだ', '相談をしてお茶を飲んだ'),
    MEETING.replace('紅茶を飲んだ。\n再訂正。', '再訂正。\n紅茶を飲んだ。'),
    OUTING.replace('訂正、わたしは集合時間を八時', '再訂正、わたしは集合時間を八時'),
])
def test_no_shorter_selection_if_speakers_or_corrections_are_unresolved(scene):
    assert long_piece_memo_span(BACKGROUND + scene) is None


@pytest.mark.parametrize('scene', [
    PAINT.replace('空色に決めた', '緑に決めた'),
    PAINT.replace('空色なら明るいよ', '緑なら明るいよ'),
    PAINT.replace('空色なら明るいよ', '空色と緑なら明るいよ'),
    PAINT.replace('空色なら明るいよ', '空色なら嫌だよ'),
    PAINT.replace('早く塗ろう', 'それはどう？'),
    PAINT.replace('それでいいね', 'それは違うよ'),
])
def test_quoted_demonstrative_needs_both_the_explicit_proposal_and_the_same_written_choice(scene):
    with pytest.raises(PieceContractError, match='unresolved_reference'):
        _candidate(scene, scene.splitlines())


@pytest.mark.parametrize('scene,update', [
    (BOOKS, '詩にしようと言ったのは母だった。'),
    (BOOKS, '最初の一言は私だった。'),
    (BOOKS, '最後の一言だけは兄が言った。'),
    (BOOKS, '最初の提案は母からだった。'),
    (BOOKS, '最初に話したのは私だ。'),
    (BREAKFAST, '実はパンが残っていた。'),
    (LODGING, '最初の声は父だった。'),
    (LODGING, 'その後、宿を変えた。'),
    (TEA, '聞こえたのは玄関の声だった。訂正、全部母の発言だった。'),
    (PLAY, 'その後、会場を市民劇場に戻した。'),
    (OUTING, '雨だったので集合時間を十時に変更した。'),
])
def test_later_credit_or_reconsideration_must_not_be_lost(scene, update):
    assert long_piece_memo_span(BACKGROUND + scene, action=update) is None
    assert long_piece_memo_span(BACKGROUND + scene + '\n' + update) is None
    with pytest.raises(PieceSemanticUnsupported, match='unresolved_revision'):
        prepare_piece_model_request(_request(scene, update, 'free'), realization_profile=PROFILE)


def test_keep_the_extra_amendment_when_it_fits_and_is_resolvable():
    update = '会場を再訂正、和室にした。'
    check_blocks('plus', MEETING + '\n' + update)
    assert long_piece_memo_span(BACKGROUND + MEETING, action=update) is None


def test_a_description_of_fruit_is_not_a_followup_correction():
    memo = BACKGROUND + BREAKFAST + '\n庭の果実は赤く熟していた。'
    span = long_piece_memo_span(memo)
    assert span and memo[slice(*span)] == BREAKFAST
