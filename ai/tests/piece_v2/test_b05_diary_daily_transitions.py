"""Retain a complete trip, the next setting, and what did or did not happen."""
import pytest
import test_emlis_two_preparations as questions

from piece_v2_contract import PieceContractError
from piece_v2_generation import _completed_diary_action, _diary_list_action, _parallel_diary_blocks
import test_b05_diary_linked_fields as saved
from test_b05_diary_linked_fields import _prepare, _finish_saved_request

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


_WORK = "午前中は企画書を仕上げた。午後は会議に出られなかった。"
_AFTER_WORK = "家に帰ってから犬の散歩をした。明後日の打ち合わせは来週に延期した。少し疲れた。まだ眠い。明日は早く寝たい。"
_SCHOOL = "登校前に宿題をしました。昼休みに図書館に寄りました。放課後に電車で自宅へ戻りました。"
_AFTER_SCHOOL = "明日は休みです。今日は少し緊張しました。今はほっとしています。早めに休みたいです。"
_CHORES = "朝は息子がゴミを出しました。昼は私が床を拭きました。夕方は洗濯物を取り込めませんでした。"
_AFTER_CHORES = "明日は休みです。今はほっとしています。少しだけ疲れました。早めに休みたいです。"
_HOLIDAY = "今日は休日だった。午前中は自転車で市場に向かった。昼は近所の喫茶店でサンドイッチを食べた。"
_AFTER_LUNCH = "帰り道に花屋で苗を買った。家に着いてから庭で花に水をやった。楽しかった。早く休みたい。"


@pytest.mark.parametrize("tier,original,visible,tail", [
    ("free", _WORK, "午前中は企画書を仕上げ、午後は会議に出られなかった。", _AFTER_WORK),
    ("plus", _HOLIDAY, "今日は休日だった。午前中は自転車で市場に向かい、昼は近所の喫茶店でサンドイッチを食べた。", _AFTER_LUNCH),
    ("premium", _SCHOOL, "登校前に宿題をし、昼休みに図書館に寄り、放課後に電車で自宅へ戻りました。", "\n" + _AFTER_SCHOOL),
    ("premium", _CHORES, "朝は息子がゴミを出し、昼は私が床を拭きました。夕方は洗濯物を取り込めませんでした。", "\r\n" + _AFTER_CHORES),
    ("free", "朝は電車で職場に向かった。昼は会社で書類を整理した。", "朝は電車で職場に向かい、昼は会社で書類を整理した。",
     "帰りに薬局でマスクを買った。夕飯はカレーだった。今はほっとしてる。でも、少し眠い。明日は休みたい。"),
    ("plus", "始業前に予定表を見直した。昼休みにメールを返せなかった。仕事帰りに駅前の本屋で漫画を買った。帰宅後にお皿を洗った。",
     "始業前に予定表を見直し、昼休みにメールを返せなかった。仕事帰りに駅前の本屋で漫画を買い、帰宅後にお皿を洗った。",
     "まだ緊張してる。でも、少し安心した。明日は早めに起きたい。"),
    ("free", "自転車で公園まで行った。帰りに図書館で本を借りた。", "自転車で公園まで行き、帰りに図書館で本を借りた。",
     "夕方は犬の散歩をした。明日の予定は週末に変更した。今も少し緊張してる。まだ眠い。今日は休みたい。"),
    ("premium", "朝は食器を洗いました。昼は床を拭きました。夕方は資源ごみを出せませんでした。",
     "朝は食器を洗い、昼は床を拭き、夕方は資源ごみを出せませんでした。",
     "夕食はパスタでした。明日は有休です。今は安心しています。今日は早く寝たいです。"),
    ("plus", "夕方は会議に出た。帰宅後に食器を洗った。", "夕方は会議に出て、帰宅後に食器を洗った。",
     "洗濯は明日に回した。少し眠い。今も疲れが残る。でも、ほっとした。今日は早く寝たい。"),
])
def test_complete_diary_retains_each_setting_and_outcome(saved_piece_db, monkeypatch, consent, tier, original, visible, tail):
    memo = original + tail
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, "", memo.splitlines())
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state,
                                   visual_selection=dict(theme_id="quiet_night", aspect_ratio=None, branding_mode=None))
    assert len(seen) == 1
    assert [s["literal"] for s in seen[0]["prepared"]["control"]["field_slots"].values()] == memo.splitlines()
    expected = (visible + tail).splitlines()
    assert result["detail"]["content_payload"]["body_blocks"] == expected
    assert result["preview"]["piece_text"] == result["detail"]["piece_text"] == "\n\n".join(expected)
    assert result["original"]["memo"] == memo and result["source_unchanged"]
    assert result["emlis_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("memo,old,new", [
    (_WORK + _AFTER_WORK, "出られなかった", "出なかった"),
    (_WORK + _AFTER_WORK, "来週に延期した", "今日に変更した"),
    (_WORK + _AFTER_WORK, "家に帰ってから", "家を出る前に"),
    (_SCHOOL + "\n" + _AFTER_SCHOOL, "登校前", "登校後"),
    (_SCHOOL + "\n" + _AFTER_SCHOOL, "昼休みに図書館に寄りました。", ""),
    (_CHORES + "\n" + _AFTER_CHORES, "息子が", "私が"),
    (_CHORES + "\n" + _AFTER_CHORES, "取り込めませんでした", "取り込みました"),
    (_CHORES + "\n" + _AFTER_CHORES, "明日は休みです。", "今日は休みです。"),
    (_HOLIDAY + _AFTER_LUNCH, "自転車で", "徒歩で"),
    (_HOLIDAY + _AFTER_LUNCH, "帰り道に花屋で", "行きに駅で"),
])
def test_no_repair_of_changed_model_words(saved_piece_db, monkeypatch, consent, memo, old, new):
    _, state = _prepare(saved_piece_db, monkeypatch, "premium", memo, "", memo.replace(old, new).splitlines())
    consent(state['owner'])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)


@pytest.mark.parametrize("sentences", [
    "出勤後に資料を印刷した。出勤前にメールを確認した。", "放課後に教室で宿題をした。登校前に学校で予習をした。",
    "退勤後に本を借りた。仕事帰りにメールを返した。", "会社帰りに郵便局に寄った。昼休みに銀行に寄った。",
    "出勤前に資料を印刷した。学校帰りに銀行に寄った。", "午前中は書類を作成した。昼休みにメールを確認した。",
    "昨日は資料を確認した。今日の会議に出た。", "出社前に銀行に寄った。薬局に寄った。",
    "駅まで行った。帰りに父が本を借りた。", "家に帰ってから食器を洗った。職場に向かった。",
    "母は自転車で駅に向かった。郵便局に寄った。", "書店には行かなかった。帰り道に苗を買った。",
    "会社で資料を確認した。洗濯物を取り込んだ。", "自転車でジムに行った。ベランダで写真を撮った。公開しないで。",
])
def test_ambiguous_or_reversed_transitions_cannot_shorten_the_diary(sentences):
    assert _parallel_diary_blocks([sentences + _AFTER_WORK], [], include_actions=True) is None


@pytest.mark.parametrize("unit", [
    "電車で資料を確認した", "徒歩で窓を拭いた", "会議に出した", "ごみを出た", "メールを返った",
    "職場に向かいた", "出勤前にそれを送った", "資料を印刷したと聞いた", "企画書を作ろうと思った",
    "自転車で病院に行ったそうだ", "田中がゴミを出した", "午前中は資料を印刷したい",
])
def test_invalid_inflections_or_unproven_attribution_do_not_make_actions(unit):
    assert _diary_list_action(unit) is None


@pytest.mark.parametrize("unit", [
    "会議に出られなかった", "洗濯物を取り込めませんでした", "メールを送らなかった",
    "ゴミを出せませんでした", "夕方は書類を提出しなかった", "郵便局に寄りませんでした",
])
def test_failed_attempt_or_negative_is_never_a_connective_or_an_action_field_result(unit):
    action = _diary_list_action(unit)
    assert action and not action.performed and action.connective is None
    assert _completed_diary_action(unit) is None


@pytest.mark.parametrize('tier,memo', [
    ('free', '遠足の日の景色が今も心に残っている。'),
    ('plus', '時々、卒業式の日の声を思い出す。'),
    ('premium', 'ふと、あの頃のひとことが頭をよぎった。'),
])
def test_standalone_memory_is_independent_of_present_reaction(saved_piece_db, monkeypatch, consent, tier, memo):
    from test_b05_piece_model_saved_pipeline import _check_saved_short_thought

    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, '', None, True, receive_questions=False, consent=consent)
