"""A quoted reply or a retraction belongs to one speaker in one conversation."""
import pytest
import test_b05_answer_and_progress as progress
from cocolon_meaning_experience_engine.piece_consultation_episode import split_decision
from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from piece_v2_contract import PieceContractError
from test_b05_task_outcomes import AFTER, BEFORE
from test_piece_later_replies import (
    PROFILE,
    _make_piece,
    _request,
    prepare_piece_model_request,
)
from test_piece_split_decisions import COLOR, EXHIBITION, SEA

consent = progress.consent
saved_piece_db = progress.saved_piece_db
saved_piece_visual_db = progress.saved_piece_visual_db


CASES = (
    ('私は母に晩ご飯について相談した。私は「うどんが食べたい」と言った。',
     '母は「そばがいい」と言った。私は「そばがいい」と言い直した。私はそばを選んだ。'),
    ('僕は友人と遠出について話した。僕は「湖がいい」と言った。僕は「海がいい」と言い換えた。',
     '友人も「海がいい」と言った。僕は言い換えを取り消した。僕は湖を選んだ。'),
    ('私は先輩に展示場所について相談した。「階段の横がいい」と先輩が言った。',
     '私は「窓際がいい」と答えた。翌日、私は入口に決めた。'),
    ('わたしは姉と贈り物について話した。姉が「花にしよう」と言った。',
     '「本にしよう」とわたしが答えた。姉は「絵本にしよう」と言い直した。わたしは絵本を選んだ。'),
    ('私は同僚に会場について相談した。私は「別館にしたい」と言った。',
     '同僚は「本館が空いてる」と言った。私は「本館にしたい」と言い直した。私は言い直しを撤回した。私は別館に決めた。'),
    ('僕は友人と行き先について話した。友人は「港に行きたい」と言った。僕は「公園がいい」と答えた。',
     '翌日、僕は「港がいい」と言い換えた。僕は港に決めた。'),
    ('私は母と妹に壁の色について相談した。母は「白がいい」と言った。',
     '私は「黄色がいい」と言った。妹も「黄色がいい」と言った。私は薄い黄色を選んだ。'),
    ('僕は上司と発表日について話した。僕は「火曜がいい」と言った。上司は「水曜がいい」と答えた。',
     '「木曜がいい」と僕が言い直した。僕は「木曜がいい」と言い直したのを取り消した。僕は火曜に決めた。'),
    ('私は姉にカーテンについて相談した。私は「青にしよう」と言った。',
     '私は「緑にしよう」と言い換えた。姉は「赤が好き」と言った。私は「青にしよう」と言い直した。私は青を選んだ。'),
    ('僕は友人と合宿について話した。「春がいい」と僕が言った。',
     '友人は「秋がいい」と答えた。僕は「夏がいい」と言い直した。友人は「冬がいい」と言い換えた。僕は夏に決めた。'),
    ('私は先輩に衣装について相談した。先輩は「紺がいい」と言った。私は「赤がいい」と答えた。',
     '私は「白がいい」と言い直した。翌日、私は言い直しを取り消した。私は赤を選んだ。'),
    ('わたしは母と昼食について話した。わたしは「パンがいい」と言った。母も「パンがいい」と言った。',
     'わたしはおにぎりを選んだ。'),
    ('私は姉と旅行について話した。私は「夏に行こう」と言った。姉は「秋にしよう」と答えた。私は「冬に行こう」と言い直した。私は言い直しを取り消した。',
     '私は秋を選んだ。'),
    ('僕は友人と映画について話した。',
     '「吹き替えがいい」と友人が言った。僕は「字幕がいい」と答えた。僕は吹き替えを選ばなかった。'),
    ('私は同僚に日程について相談した。私は「午前なら空いてる」と言った。私は「夕方なら空いてる」と言い換えた。私は言い換えを撤回した。',
     '同僚は「午後なら空いてる」と答えた。私は午後に決めた。'),
    ('わたしは母に夕食について相談した。母は「魚が食べたい」と言った。',
     'わたしは「肉がいい」と答えた。わたしは魚を選ばなかった。'),
    ('私は先輩に発表の順番について相談した。私は「最初がいい」と言った。先輩は「最後がいい」と言った。私は「真ん中がいい」と言い直した。',
     '私は言い直しを撤回した。私は最後を選ばなかった。'),
    ('僕は友人と観戦について話した。友人は「前の席がいい」と言った。僕は「後ろがいい」と答えた。',
     '翌日、僕は前の席を選ばなかった。'),
)


@pytest.mark.parametrize('tier', ('free', 'plus', 'premium'))
@pytest.mark.parametrize('index', range(len(CASES)))
@pytest.mark.parametrize('diary', [False, True])
def test_conversation_keeps_both_fields_and_the_order(
        saved_piece_visual_db, monkeypatch, consent, tier, index, diary):
    memo, action = CASES[index]
    progress.test_reported_progress_round_trip(
        saved_piece_visual_db, monkeypatch, consent, tier, memo, action, None, diary)


@pytest.mark.parametrize('index', [1, 7, 10])
@pytest.mark.parametrize('diary', [False, True])
def test_every_boundary_keeps_the_withdrawal_and_the_final_choice(index, diary):
    lines = ''.join(CASES[index])[:-1].split('。')
    for cut in range(1, len(lines)):
        memo = '。'.join(lines[:cut]) + '。'
        action = '。'.join(lines[cut:]) + '。'
        req = _request(BEFORE + memo + AFTER if diary else memo, action, 'plus')
        assert _make_piece(req, {'memo_0': memo, 'memo_action_1': action}) == memo + '\n\n' + action


@pytest.mark.parametrize('index,old,new', [
    (0, '母は', '弟は'),
    (0, '私は「そばがいい」', '「そばがいい」'),
    (0, '私はそばを選んだ。', '本当は母が選んだ。'),
    (0, '私はそばを選んだ。', '私はそばを選んだことにした。'),
    (1, '友人も「海がいい」', '友人も「湖がいい」'),
    (1, '僕は言い換え', '友人は言い換え'),
    (1, '僕は言い換え', '私は言い換え'),
    (1, '僕は言い換え', '僕は言い直し'),
    (1, '僕は言い換え', '僕は話'),
    (1, '僕は言い換えを取り消した。', '言い換えを取り消した。'),
    (2, '私は「窓際がいい」と答えた。', '私は「窓際がいい」と言い直した。'),
    (2, '翌日、私は入口に決めた。', '翌日、私は入口に決めたらしい。'),
    (3, '姉は「絵本にしよう」', '姉は「花にしよう」'),
    (4, '私は「本館にしたい」と言い直した。', '同僚は「本館にしたい」と言い直した。'),
    (5, '僕は港に決めた。', '僕は港に決めていない。'),
    (6, '妹も', '母も'),
    (7, '僕は「木曜がいい」と言い直したのを', '僕は「火曜がいい」と言い直したのを'),
    (7, '僕は「木曜がいい」と言い直したのを', '僕は「水曜がいい」と言い直したのを'),
    (8, '私は青を選んだ。', '私は青を選んだ。作り話だ。'),
    (9, '友人は「冬がいい」', '妹は「冬がいい」'),
    (10, '翌日、私は言い直しを取り消した。', '翌日、私は言い直しを取り消さなかった。'),
    (11, 'わたしはおにぎりを選んだ。', '母がおにぎりを選んだ。'),
    (13, '僕は吹き替えを選ばなかった。', '友人は吹き替えを選ばなかった。'),
    (15, '魚を選ばなかった。', '魚を選ばなかったらしい。'),
    (16, '言い直しを撤回した。', '言い換えを撤回した。'),
    (17, '翌日、僕は前の席を選ばなかった。', '翌日、僕は前の席を選ばなかったわけではない。'),
])
def test_unresolved_voice_or_withdrawal_never_leaves_a_partial_conversation(index, old, new):
    memo, action = CASES[index]
    assert old in action
    changed = action.replace(old, new)
    assert split_decision(memo, changed) is False
    for source in (memo, BEFORE + memo + AFTER):
        with pytest.raises(ValueError, match='piece_model_(unresolved_revision|block_partition)'):
            prepare_piece_model_request(_request(source, changed, 'free'),
                                        realization_profile=PROFILE)


@pytest.mark.parametrize('memo,action', [COLOR, EXHIBITION, SEA])
def test_two_named_speakers_also_keep_the_continuation_in_a_long_diary(memo, action):
    req = _request(BEFORE + memo + AFTER, action, 'free')
    assert _make_piece(req, {'memo_0': memo, 'memo_action_1': action}) == memo + '\n\n' + action


@pytest.mark.parametrize('other', [
    '会場は別の場所にした。', '私は別の会場にした。', '本当は先輩が決めた。', '私は言い直しを撤回していない。',
    '夜になった。私は別の会場にした。帰宅した。',
    '実は作り話だった。', 'そのやり取りは例文だ。', '私の話ではない。', '同僚の発言だった。',
])
def test_only_the_bound_withdrawal_can_cross_the_field_boundary(other):
    memo, action = CASES[4]
    assert long_piece_memo_span(BEFORE + memo + '\n' + other + AFTER, action=action) is None


def test_unaccounted_third_peer_is_not_part_of_the_topic():
    memo, action = CASES[6]
    assert split_decision(memo.replace('母と妹に', '母と妹と兄と'), action) is False


@pytest.mark.parametrize('index,old,new', [
    (0, '母は', '私は'),
    (1, '僕は言い換えを取り消した。', ''),
    (2, '翌日、', ''),
    (3, 'わたしが', '姉が'),
    (4, '言い直しを撤回した。', '言い直しを撤回しなかった。'),
    (5, '翌日、', '前日、'),
    (6, '妹も', '母も'),
    (7, '僕は「木曜がいい」と言い直したのを', '僕は「火曜がいい」と言い直したのを'),
    (8, '私は「緑にしよう」と言い換えた。', ''),
    (9, '友人は「冬がいい」と言い換えた。僕は夏に決めた。', '僕は夏に決めた。友人は「冬がいい」と言い換えた。'),
    (10, '翌日、私は言い直しを取り消した。', ''),
    (11, 'おにぎり', 'パン'),
    (13, '吹き替えを選ばなかった。', '字幕を選んだ。'),
    (15, '魚を選ばなかった。', '魚を選んだ。'),
    (16, '最後を選ばなかった。', '最初を選んだ。'),
    (17, '翌日、僕は前の席を選ばなかった。', '僕は前の席を選ばなかった。'),
])
def test_model_cannot_change_order_author_or_outcome(index, old, new):
    memo, action = CASES[index]
    assert old in action
    req = _request(BEFORE + memo + AFTER, action, 'premium')
    with pytest.raises(PieceContractError):
        _make_piece(req, {'memo_0': memo, 'memo_action_1': action.replace(old, new)})
