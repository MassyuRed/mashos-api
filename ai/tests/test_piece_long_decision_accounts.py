"""A Piece may keep multiple decisions only with their writer's entire context."""
import pytest
import test_piece_model_long_memo as long_memo

from cocolon_meaning_experience_engine.piece_source import long_piece_memo_span
from test_piece_model_long_memo import (
    BACKGROUND, LESSON, WRITTEN_CHOICE,
    test_long_saved_memo_preserves_source_and_admits_only_the_selected_focus as _check_selection,
    test_long_piece_uses_the_authored_choice_through_preview_save_and_reread as _check_saved,
)

# Pytest resolves these fixtures by their original names.
consent = long_memo.consent
saved_piece_db = long_memo.saved_piece_db
saved_piece_visual_db = long_memo.saved_piece_visual_db


FIRST = '私は夕方の景色を描きたかったので、川岸に行くことにした。'
NEXT = '私は手荷物を増やしたくなかったから、色鉛筆だけを持っていくことにした。'
BOTH = FIRST + NEXT
IMPLICIT = FIRST + NEXT.removeprefix('私は')
PREPARATION = ('僕は地元の祭りを記録したかった。だから、週末に写真を撮ることにした。'
               '僕は人混みを避けたかったので、朝早く出発することにした。まだ出発していない。')
ACT = '私は帰りに文具店に寄った。'
EVENT = '店先で友人に会った。'
WHY = '文具店に寄ったのは、便箋を買いたかったからだ。'
RETURN = ACT + EVENT + WHY
PLAN = ('私は週末に姉に電話することにしました。窓の外で小鳥が鳴きました。'
        '姉に電話することにしたのは、声を聞きたかったからです。')
COMBINED = RETURN + '私は色を見比べたかったので、見本を持ち帰ることにした。'


@pytest.mark.parametrize('author,altered', [
    (BOTH, FIRST), (BOTH, NEXT), (BOTH, NEXT + FIRST),
    (BOTH, BOTH.replace('持っていくことにした', '持っていった')),
    (IMPLICIT, IMPLICIT.replace('増やしたくなかった', '増やしたかった')),
    (PREPARATION, PREPARATION.replace('まだ出発していない。', '')),
    (RETURN, ACT + WHY), (RETURN, RETURN.replace('便箋', '封筒')),
    (PLAN, PLAN.replace('電話することにしました', '電話しました')),
    (COMBINED, RETURN), (COMBINED, COMBINED.replace('文具店に寄ったのは', '友人に会ったのは')),
])
def test_keep_all_decisions_reasons_and_qualifications(author, altered):
    _check_selection('premium', author, author, altered, author.count('。'))


@pytest.mark.parametrize('tier,author', [
    ('free', BOTH), ('plus', IMPLICIT), ('premium', PREPARATION),
    ('free', RETURN), ('plus', PLAN), ('premium', COMBINED),
])
def test_same_selection_survives_issuance_and_reread(saved_piece_visual_db, monkeypatch, tier, author, consent):
    _check_saved(saved_piece_visual_db, monkeypatch, tier, author, '庭に赤い花が咲いていた。', True, consent)


@pytest.mark.parametrize('memo,action', [
    (FIRST + '\n' + NEXT, ''), (BOTH + '\r\n' + LESSON, ''),
    (BOTH + '予定を変更した。', ''), (BOTH + '\n帰宅後に白紙に戻した。', ''),
    (BOTH, '風が強くて中止した。'), (BOTH, 'やっぱり行かなかった。'),
    (FIRST + NEXT.replace('私は', '姉は'), ''), (FIRST + NEXT.replace('私は', '僕は'), ''),
    (FIRST + NEXT.replace('私は', '兄が'), ''),
    ('母の話です。\n' + BOTH, ''), ('例文です。\n' + RETURN, ''),
    ('「' + RETURN + '」と母が話した。', ''), (RETURN, '実際は行っていない。'),
    (RETURN.replace('私は', '妹は'), ''), (RETURN.replace('便箋を', 'それを'), ''),
    (RETURN.replace('文具店に寄ったのは', '書店に寄ったのは'), ''),
    (RETURN.replace('文具店に寄ったのは', '友人に会ったのは'), ''),
    (RETURN.replace('文具店に寄ったのは', 'そうしたのは'), ''),
    (RETURN.replace(EVENT, '予定を変更した。'), ''), (RETURN.replace(EVENT, '本当は寄らなかった。'), ''),
    (RETURN.replace(EVENT, '姉も文具店に寄った。'), ''), (RETURN.replace(EVENT, '\n' + '母も文具店に寄った。'), ''),
    (RETURN.replace(EVENT, EVENT + '文具店まで歩いた。'), ''), (RETURN + '\n' + RETURN, ''),
    (PLAN.replace('姉に電話することにしたのは', '姉に電話したのは'), ''),
    (PLAN.replace('窓の外で小鳥が鳴きました。', '予定を取り消しました。'), ''),
    (ACT + '母も文具店に寄っていた。' + WHY, ''), (ACT + '妹が文具店に寄りました。' + WHY, ''),
    (ACT + '別の人が文具店から出てきた。' + WHY, ''), (ACT + '気のせいだった。' + WHY, ''),
    (PLAN.replace('窓の外で小鳥が鳴きました。', '電話を取り止めた。'), ''),
    (BOTH + '\n先週の友人の作り話だ。', ''), (BOTH + '\nやはりやめる。', ''),
    (BOTH, 'あの話はなしにした。'), (BOTH + '玄関に靴を置いた。' * 5, ''),
    (ACT + '娘も同じお店に立ち寄った。' + WHY, ''),
    (FIRST + NEXT.replace('私は', '兄だって'), ''),
    (FIRST + NEXT.replace('私は', '弟まで'), ''),
    (FIRST + NEXT.replace('私は', '妹の代わりに'), ''),
    ('姉から届いた手紙の一部です。\n' + BOTH, ''),
    ('次の文章は妹が書いた。\n' + BOTH, ''),
    ('友人のメモを写した。\n' + BOTH, ''),
])
def test_never_merge_competing_or_corrected_claims(memo, action):
    assert long_piece_memo_span(BACKGROUND + memo, action=action) is None


@pytest.mark.parametrize('outside', [
    '前の段落は兄が書いたものです。', '前の段落は誤記です。', '事実と違います。',
    '行くのはやめます。', 'やめておく。', '行かないことにする。', '今のは姉の体験談だ。',
    'この文章は姉のものです。', '私が書いたわけではありません。', '以上は兄からのメールです。',
])
def test_qualification_cannot_be_assigned_to_an_omitted_field(outside):
    memo = BACKGROUND + BOTH
    assert long_piece_memo_span(memo + '\n' + outside) is None
    assert long_piece_memo_span(memo, action=outside) is None


@pytest.mark.parametrize('old,new', [(WRITTEN_CHOICE, BOTH), (LESSON, RETURN), (WRITTEN_CHOICE, PLAN)])
def test_previous_saved_focus_stays_selected(old, new):
    memo = BACKGROUND + new + '\u2029' + old
    assert long_piece_memo_span(memo) == (memo.index(old), len(memo))
