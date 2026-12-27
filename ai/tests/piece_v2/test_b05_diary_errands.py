"""Keep the writer's account of errands, quantities and missed journeys intact."""
import pytest
import test_emlis_two_preparations as questions

from piece_v2_contract import PieceContractError
from piece_v2_generation import _diary_list_action, _parallel_diary_blocks
import test_b05_diary_linked_fields as saved
from test_b05_diary_linked_fields import _prepare, _finish_saved_request

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


_TRIP = "朝はバスに乗れなかった。次のバスを待った。昼は公園でパンを食べた。帰宅後にシャワーを浴びた。"
_REST = "少し疲れた。でも、楽しかった。今夜はよく眠りたい。"
_BOOKS = "午前中は図書館で絵本を3冊借りた。午後は駅の売店で新聞を買った。帰宅後に猫に水をあげた。"
_PET = "朝は母が犬にごはんをあげました。午前中は私が犬のトイレを掃除しました。昼に病院に電話しました。"
_VISIT = "\n午後の通院は来週に延期しました。少し疲れました。少し心配です。明日はゆっくり過ごしたいです。"


@pytest.mark.parametrize("tier,events,visible,rest", [
    ("free", _TRIP, "朝はバスに乗れなかった。次のバスを待った。昼は公園でパンを食べ、帰宅後にシャワーを浴びた。", _REST),
    ("plus", _BOOKS, "午前中は図書館で絵本を3冊借り、午後は駅の売店で新聞を買い、帰宅後に猫に水をあげた。",
     "今日は休み。少し疲れた。まだ少し眠い。今日は早く寝たい。"),
    ("premium", _PET, "朝は母が犬にごはんをあげ、午前中は私が犬のトイレを掃除しました。昼に病院に電話しました。", _VISIT),
    ("premium", "朝は母が犬にごはんをあげました。私は犬のトイレを掃除しました。午前中に病院に電話しました。",
     "朝は母が犬にごはんをあげました。私は犬のトイレを掃除し、午前中に病院に電話しました。", _VISIT),
    ("free", "朝は台所でお米を炊いた。昼は公園でおにぎりを食べた。夕方は庭で雑草を抜いた。夜はお風呂に入った。",
     "朝は台所でお米を炊き、昼は公園でおにぎりを食べ、夕方は庭で雑草を抜いた。夜はお風呂に入った。",
     "少し疲れた。でも、嬉しい。今日はゆっくり休みたい。"),
    ("plus", "朝は喫茶店で原稿の続きを書いた。昼は郵便局で小包を送った。",
     "朝は喫茶店で原稿の続きを書き、昼は郵便局で小包を送った。",
     "帰りに近所の八百屋で野菜を買った。夕方は家で靴を磨いた。少し眠い。まだ疲れている。今日は早く寝たい。"),
    ("premium", "朝は紅茶を淹れました。姉は新聞を読みました。私はお風呂に入りました。登校前にパン屋で食パンを買いました。",
     "朝は紅茶を淹れました。姉は新聞を読み、私はお風呂に入りました。登校前にパン屋で食パンを買いました。",
     "\n帰宅後に水筒を洗いました。今も少し疲れています。明日はゆっくり休みたいです。"),
])
def test_the_same_account_survives_visual_review_and_reread(saved_piece_db, monkeypatch, consent, tier, events, visible, rest):
    memo = events + rest
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, "", memo.splitlines())
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state,
                                   visual_selection=dict(theme_id="quiet_night", aspect_ratio=None, branding_mode=None))
    assert len(seen) == 1
    expected = (visible + rest).splitlines()
    assert result["detail"]["content_payload"]["body_blocks"] == expected
    assert result["preview"]["piece_text"] == result["detail"]["piece_text"] == "\n\n".join(expected)
    assert result["original"]["memo"] == memo and result["source_unchanged"]
    assert result["emlis_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("memo,old,new", [
    (_TRIP + _REST, "乗れなかった", "乗らなかった"),
    (_TRIP + _REST, "次のバスを待った。", "次のバスに乗った。"),
    (_TRIP + _REST, "よく眠りたい", "よく眠れた"),
    (_BOOKS + "まだ眠い。", "3冊", "2冊"),
    (_PET + _VISIT, "母が", "私が"),
    (_PET + _VISIT, "来週に延期しました", "明日に変更しました"),
    (_PET + _VISIT, "昼に病院に電話しました。\n", "\n昼に病院に電話しました。"),
])
def test_model_must_not_change_an_outcome_or_boundary(saved_piece_db, monkeypatch, consent, memo, old, new):
    _, state = _prepare(saved_piece_db, monkeypatch, "premium", memo, "", memo.replace(old, new).splitlines())
    consent(state['owner'])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)


@pytest.mark.parametrize("clause", [
    "電車に乗らなかった", "次の電車を待てませんでした", "荷物を受け取れなかった", "お風呂に入れませんでした",
    "紅茶を淹れられなかった", "ご飯を炊けなかった", "靴を磨かなかった", "本を二冊借りられませんでした",
])
def test_inability_and_negation_never_introduce_the_following_event(clause):
    action = _diary_list_action(clause)
    assert action and not action.performed and action.connective is None


@pytest.mark.parametrize("clause", [
    "絵本を三二冊借りた", "絵本を0冊借りた", "新聞を二冊読んだ", "バスに乗ったらしい", "猫がご飯をあげた",
    "父が乗ったと聞いた", "電車に待った", "電車を乗った", "電車に乗いた", "小包を受け取いた",
    "駅でそれを買った", "炊飯器で手紙を送った", "母に薬をあげた", "明日のお弁当を作ろうと思った",
])
def test_invalid_or_unattributed_actions_are_not_joined(clause):
    assert _diary_list_action(clause) is None


def test_unknown_actor_after_someone_elses_action_cannot_be_supplied_by_a_later_scene():
    text = "妹が犬に餌をあげた。庭の草を抜いた。" + _TRIP + _REST
    assert _parallel_diary_blocks([text], [], include_actions=True) is None


@pytest.mark.parametrize("first,second", [
    ("朝は私が犬に水をあげた", "図書館で本を借りた"),
    ("姉は犬に水をあげた", "昼は図書館で本を借りた"),
    ("私は台所で冷たい麦茶をいれた", "昼は図書館で本を借りた"),
    ("私は靴を磨けなかった", "夕方に病院に電話した"),
    ("私は靴を磨いた", "夕方に病院に電話しなかった"),
    ("私は駅まで走った", "昼に電車を待ちました"),
])
def test_a_new_time_does_not_override_actor_place_or_outcome(first, second):
    assert _parallel_diary_blocks([first + "。" + second + "。" + _REST], [], include_actions=True) is None


@pytest.mark.parametrize("first,joined", [
    ("僕は熱いお茶をいれた", "僕は熱いお茶をいれ"),
    ("私は温かいコーヒーを淹れた", "私は温かいコーヒーを淹れ"),
    ("わたしは冷たい紅茶を飲んだ", "わたしは冷たい紅茶を飲み"),
])
def test_temperature_and_new_setting_stay_local(first, joined):
    later = "午後は玄関で革靴を磨いた。"
    assert _parallel_diary_blocks([first + "。" + later + _REST], [], include_actions=True) == (joined + "、" + later + _REST,)
