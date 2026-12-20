"""Keep the writer's order, including changes of mind and speaker labels."""
import pytest

from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from test_piece_linked_diary import test_exact_source_blocks_and_rejection_of_altered_reasons as check_blocks
from test_piece_model_long_memo import BACKGROUND, PieceContractError
from test_piece_multiple_interactions import _candidate


CONSULTATIONS = (
    '私は姉に朗読劇の配役について相談した。最初は主役を引き受けることにした。\n姉にもう一度朗読劇の配役について相談した。練習の時間を確保したかったので、主役を断ることにした。',
    '僕は先生に発表の形式について相談した。個人で発表すると決めた。\n同じ先生に発表の形式について再び相談した。考え直して、二人で発表することにした。',
    '私は先輩に写真展の当番について相談した。午前の担当を引き受けると書いたが、午後の担当を引き受けるのが正しい。\n先輩に写真展の当番についてもう一度相談した。',
    'わたしは兄に引っ越しの日程について相談した。土曜に運ぶことにした。\n兄に同じ件でもう一度相談した。土曜に運ぶのをやめて、日曜に運ぶことにした。',
    '私は同僚に夜勤の交代について相談した。断ると書いた。\n訂正。断るのではなく、引き受けることにした。\n同僚に夜勤の交代についてまた相談した。',
    '僕は父に工房の移転について相談した。移転すると決めた。\n父に工房の移転について改めて相談した。費用を抑えたかったので、移転を見送ることにした。',
    '私は弟に演奏会の受付について相談した。私は受付を断ると決めた。弟に演奏会の受付についてもう一度相談した。私は受付を引き受けると決め直した。',
    '私は友人に合宿の参加について相談した。参加すると書いたのは間違いで、参加しないことにした。\nその後、友人に合宿の参加についてもう一度相談した。',
    '私は母に屋台の出店について相談した。出店を見送ることにした。母に屋台の出店について再び相談した。私は出店することにした。',
    '私は先生に文化祭の演奏について三回相談した。\n一回目は出演すると決めた。二回目に出演を見送ると決め直した。\n三回目は先生の話を聞いた。',
    '僕は同期に会議の進行について3回相談した。1回目は司会を断ると決めた。\n2回目に司会を引き受けると決め直した。',
    '私は姉に進学先について相談した。美大に進むことにした。\n姉にもう一度進学先について相談した。考え直して、専門学校に進むことにした。\n姉に同じ件で再び相談した。',
)
DIALOGUES = (
    '私は両親と旅行について話した。\n「父：朝に出発したい。母：昼に出発したい」と言われた。\n私は昼に出発することにした。',
    '僕は姉と弟に部屋の使い方について相談した。二人の返事は「姉：机を残したい。弟：机を片付けたい」だった。\n僕は机を残すことにした。',
    '私は同僚と先輩に発表の順番について相談した。\n「先輩：最初に話すよ。同僚：最後に話したい。私：真ん中で話すね」と話した。\n私は真ん中で発表した。',
    '私は兄と姉の話を聞いた。兄と姉のやり取りは「兄：船で行こう。姉：電車がいい。兄：時刻表を見よう」だった。\n私は電車で行くことにした。',
    '私は家族と夕食について話した。「母：私は魚がいい。父：私は肉がいい」と言われた。私は野菜を焼いた。',
    '僕は友人と同級生に集合場所について相談した。\n二人の返事は「友人: 東口で会いたい。同級生: 北口なら分かる」だった。\n僕は北口で待つことにした。',
    '私は母と妹に会食について相談した。母は「日曜がいい」と言った。妹は「土曜がいい」と言った。私は土曜に予約した。',
    '私は姉と弟に運動会について相談した。\n「姉：雨なら休もう。弟：雨でも行きたい」と言われた。\n私は二人の話を聞いた。',
    '僕は上司と部下に出張について相談した。やり取りを「上司：私が行く。部下：私も行く。僕：資料を用意する」と記録した。\n僕は資料を用意した。',
    '私は先輩と後輩に中庭の利用について相談した。\n「先輩：私は芝生がいい。後輩：私は花壇がいい。先輩：私はどちらでもいい。」と言われた。\n私は花壇の前で待つことにした。',
    '僕は兄と弟に売店の当番について相談した。二人の返事は「兄：僕が行くよ。僕：午前は任せて。弟：僕は午後がいい」だった。僕は午前の当番を引き受けた。',
    '私は叔父と叔母に集まりについて相談した。二人の返事は「叔母：何時にする？叔父：昼にしよう。叔母：昼なら行ける」だった。\n私は正午に集合すると決めた。',
)
RECORDS = (
    '私は姉に発掘体験について相談した。私は参加すると決めた。\nもう一度、私は姉に発掘体験について相談した。日程が重なったので、私は参加を見送ることにした。',
    '私は兄に植樹祭について相談した。その後、私は兄に植樹祭についてもう一度相談した。\n「参加を見送ると決めた」と書いたのは誤りだった。子供と木を植えたかったので、私は最初から参加すると決めていた。',
    '避難先の相談で「先輩：私は校庭がいい。後輩：私は公園がいい」と二人が話した。\n寒さを避けたかったので、私は体育館を選んだ。',
)
PLAY, TALK, PHOTO, MOVE, DUTY, _, _, _, _, SHOW, MEETING, SCHOOL = CONSULTATIONS
TRIP, ROOM, SPEAK, TRAIN, FOOD, PLACE, LUNCH, _, _, YARD, STORE, TIME = DIALOGUES


@pytest.mark.parametrize('tier', ['free', 'plus', 'premium'])
@pytest.mark.parametrize('focus', CONSULTATIONS + DIALOGUES + RECORDS)
def test_preserve_complete_episode(tier, focus):
    check_blocks(tier, focus)


@pytest.mark.parametrize('focus', [
    RECORDS[0].replace('もう一度、私は姉に', 'もう一度、私は妹に'),
    RECORDS[1].replace('私は最初から', '兄は最初から'),
    RECORDS[2].replace('先輩：', ''), RECORDS[2].replace('後輩：', '先輩：'),
    PLAY.replace('姉にもう', '妹にもう'), PLAY.replace('朗読劇', '音楽会', 1),
    PLAY.replace('姉にもう', '姉からもう'), PLAY.replace('練習', '弟が練習'),
    TALK.replace('考え直して、', '先生は'), DUTY.replace('断るのでは', '受けるのでは'),
    MOVE.replace('土曜に運ぶのを', '水曜に運ぶのを'),
    SHOW.replace('二回目', '四回目'), SHOW.replace('三回目', '一回目'),
    SHOW.replace('先生の話', '父の話'), MEETING.replace('2回目', '1回目'),
    SCHOOL.replace('姉に同じ', '妹に同じ'), SCHOOL.replace('進学先', '進学時期', 1),
    TRIP.replace('母：', '兄：'), TRIP.replace('母：', '父：'),
    TRIP.replace('昼に出発することにした。', '同じ考えだと思った。').replace('私は同じ', '妹は同じ'),
    ROOM.replace('弟：', '妹：'), SPEAK.replace('私：', '僕：'), TRAIN.replace('兄と姉の話', '兄と弟の話'),
    PLACE.replace('北口なら', '「北口なら」'),
    LUNCH.replace('妹は「', '祖母は「'), LUNCH.replace('妹は「', '「'),
    STORE.replace('僕：', '母：'),
    TIME.replace('叔母：何時', '叔父：何時').replace('叔母：昼', '叔父：昼'),
    TRIP.replace('」', ''), TRIP + '\n訂正。母は何も言っていない。',
    '小説の中の話だ。\n' + FOOD, '架空の会話を書いた。\n' + TRAIN,
    PLAY + '\n実際には断っていない。', PLAY + '\n' + PHOTO,
    ROOM + '\n' + PLAY, SCHOOL + '\n訂正。進学はしない。',
])
def test_do_not_extract_a_fragment(focus):
    assert long_piece_memo_span(BACKGROUND + focus + '\n' + BACKGROUND) is None


@pytest.mark.parametrize('focus, changed', [
    (RECORDS[1], RECORDS[1].replace('と書いたのは誤りだった', 'と書いた')),
    (RECORDS[2], RECORDS[2].replace('先輩：', '後輩：')),
    (PLAY, PLAY.replace('主役を断る', '主役を引き受ける')),
    (SHOW, SHOW.replace('二回目に', '三回目に')),
    (MEETING, MEETING.replace('。', '。3回目に司会を断った。', 1)),
    (MOVE, MOVE.replace('土曜に運ぶのをやめて、', '')),
    (DUTY, DUTY.replace('訂正。断るのではなく、', '')),
    (PHOTO, PHOTO.replace('午後', '午前')), (TRIP, TRIP.replace('父：', '母：')),
    (SPEAK, SPEAK.replace('私：', '先輩：')), (TRAIN, TRAIN.replace('兄：時刻', '姉：時刻')),
    (FOOD, FOOD.replace('母：私は魚がいい。', '')), (LUNCH, LUNCH.replace('妹は', '母は')),
    (YARD, YARD.replace('私は花壇の前で待つことにした。', '私は芝生がいい。')),
])
def test_reject_changed_speaker_choice_or_count(focus, changed):
    with pytest.raises(PieceContractError):
        _candidate(focus, changed.splitlines())


def test_consultation_count_spacing_is_lossless_only_with_unchanged_turns():
    spaced = MEETING.replace('3回', ' 3 回').replace('1回', '1 回').replace('2回', '2 回')
    assert _candidate(MEETING, spaced.splitlines()) == '\n\n'.join(MEETING.splitlines())
    for wrong in (spaced.replace('2 回', '1 回'), spaced.replace('3 回', '4 回'),
                  spaced.replace('3 回', '3 度'), spaced.replace('進行', '進 行'),
                  spaced.replace('決め直した', '決めた')):
        with pytest.raises(PieceContractError):
            _candidate(MEETING, wrong.splitlines())


@pytest.mark.parametrize('original,unlabelled', [
    (TRIP, TRIP.replace('母：', '')),
    (FOOD, FOOD.replace('「母：', '「')),
    (YARD, YARD.replace('先輩：私はどちら', '私はどちら')),
])
def test_missing_name_allows_the_whole_quote_but_never_a_guessed_speaker(original, unlabelled):
    assert _candidate(unlabelled, unlabelled.splitlines()) == '\n\n'.join(unlabelled.splitlines())
    with pytest.raises(PieceContractError):
        _candidate(unlabelled, original.splitlines())
