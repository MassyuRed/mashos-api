"""A changed appointment must not become a completed event or change speakers."""
import pytest
import test_emlis_two_preparations as questions

from piece_v2_contract import PieceContractError
from piece_v2_generation import _completed_diary_action, _parallel_diary_blocks
import test_b05_diary_linked_fields as saved
from test_b05_diary_linked_fields import _prepare, _finish_saved_request

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


_GARDEN = "娘は畑で苗を植えた。私は庭で花に水をやった。"
_MUSIC = "兄は教室でギターを弾いた。僕は練習室で歌を歌えなかった。"
_RETURN = "今朝は雨でした。書店に行きました。帰り道に絵本を買いました。"
_CRAFT = "友人はドラマを見た。私はイラストを描いた。"
_STATE = "少し疲れた。もう眠い。今は落ち着いている。明日は休みたい。"
_WONDER = "明日のランニングは木曜の朝にしようかな。今夜はもう疲れてる。"


@pytest.mark.parametrize("tier,events,visible,rest", [
    ("free", _GARDEN, "娘は畑で苗を植え、私は庭で花に水をやった。",
     "来週の旅行は来月に延期した。少し疲れた。今はほっとしてる。まだ緊張している。今日はゆっくり休みたい。"),
    ("plus", _MUSIC, "兄は教室でギターを弾き、僕は練習室で歌を歌えなかった。",
     "発表は来週に変えなかった。" + _STATE),
    ("premium", _RETURN, "今朝は雨でした。書店に行き、帰り道に絵本を買いました。",
     "午後の授業は金曜に延期されました。今は少し眠い。明日は休みたい。今日は早く寝たい。"),
    ("free", _CRAFT, "友人はドラマを見て、私はイラストを描いた。",
     "夕方の食事は週末に延期した。今夜は少し疲れてる。まだ眠い。でも、楽しかった。今日は早く寝たい。"),
    ("plus", "公園に出かけた。帰りに花を買った。", "公園に出かけ、帰りに花を買った。",
     "夜の映画はやっぱり明日にした。まだ足が痛い。でも、楽しかった。眠い。早く寝たい。"),
    ("premium", "朝はおにぎりを作りました。昼は野菜を焼きませんでした。", "朝はおにぎりを作り、昼は野菜を焼きませんでした。",
     "午後の会議は来週の金曜日に移しました。\n少し疲れました。今はほっとしています。明日は休みたい。今も少し緊張しています。"),
    ("free", "午前は美術館へ行った。夕方は動画を撮らなかった。", "午前は美術館へ行き、夕方は動画を撮らなかった。",
     "来週の外出は来月に延期した。ちょっと疲れた。今も眠い。でも、楽しかった。明日はゆっくり休みたい。"),
    ("plus", "妻は野菜を洗った。僕は魚を焼いた。", "妻は野菜を洗い、僕は魚を焼いた。",
     "\r\n週末の映画は火曜の夜にずらした。ちょっと緊張した。今は落ち着いている。まだ少し眠い。もう休みたい。"),
    ("premium", "昼は本を返した。夜は絵本を借りた。", "昼は本を返し、夜は絵本を借りた。",
     "週末の旅行は来月に変えなかった。今は安心してる。まだ疲れが残る。でも、楽しみ。明日は休みたい。"),
    ("free", "", "", "散歩は明日にしようかな。今日はのんびりしてる。"),
    ("plus", "", "", _WONDER),
    ("premium", "", "", "夜の片付けは土曜にすることにした。昨日は少し緊張していた。"),
])
def test_changed_plans_do_not_replace_activities(saved_piece_db, monkeypatch, consent, tier, events, visible, rest):
    memo = events + rest
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, "", memo.splitlines())
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state,
                                   visual_selection=dict(theme_id="quiet_night", aspect_ratio=None, branding_mode=None))
    assert len(seen) == 1
    assert [s["literal"] for s in seen[0]["prepared"]["control"]["field_slots"].values()] == memo.splitlines()
    expected = (visible + rest).splitlines()
    assert result["detail"]["content_payload"]["body_blocks"] == expected
    assert result["preview"]["piece_text"] == result["detail"]["piece_text"] == "\n\n".join(expected)
    assert result["original"]["memo"] == memo and result["source_unchanged"]
    assert result["emlis_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("memo,old,new", [
    (_GARDEN + "散歩は来週に回した。" + _STATE, "娘は", "私は"),
    (_GARDEN + "散歩は来週に回した。" + _STATE, "庭で", "畑で"),
    (_GARDEN + "散歩は来週に回した。" + _STATE, "散歩は来週に回した。", "散歩をした。"),
    (_GARDEN + "散歩は来週に回した。" + _STATE, "来週", "明日"),
    (_MUSIC + "練習は週末に延期しなかった。" + _STATE, "歌えなかった", "歌わなかった"),
    (_MUSIC + "練習は週末に延期しなかった。" + _STATE, "延期しなかった", "延期した"),
    (_MUSIC + "会議が明日に変更になった。" + _STATE, "会議が明日に変更になった", "会議を明日に変更した"),
    (_MUSIC + "練習は来週の金曜にした。" + _STATE, "練習は来週の金曜にした。", ""),
    (_WONDER, "しようかな", "した"),
])
def test_changed_subject_place_timing_or_intent_is_never_repaired(saved_piece_db, monkeypatch, consent, memo, old, new):
    _, state = _prepare(saved_piece_db, monkeypatch, "plus", memo, "", [memo.replace(old, new)])
    consent(state['owner'])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)


@pytest.mark.parametrize("first,stem", [
    ("図書館に行った", "図書館に行き"), ("お皿を洗った", "お皿を洗い"), ("布団を干した", "布団を干し"),
    ("朝食を作った", "朝食を作り"), ("食パンを焼いた", "食パンを焼き"), ("ベースを弾いた", "ベースを弾き"),
    ("映画を観た", "映画を観て"), ("洗濯物をたたんだ", "洗濯物をたたみ"), ("タオルを畳んだ", "タオルを畳み"),
    ("野菜を育てた", "野菜を育て"), ("動画を撮った", "動画を撮り"), ("小説を借りた", "小説を借り"),
])
def test_action_keeps_its_own_inflection(first, stem):
    rest = "歌を歌わなかった。午後の読書は来週に移した。" + _STATE
    assert _parallel_diary_blocks([first + "。" + rest], [], include_actions=True) == (stem + "、" + rest,)


@pytest.mark.parametrize("events", [
    "台所で野菜を洗った。魚を焼いた。", "本屋に行った。帰りに娘が花を買った。",
    "学校には行かなかった。帰りに絵本を買った。", "本を返した。帰り道に苗を買った。",
    "夫は食器を洗った。洗濯物を干した。", "娘が畑で苗を植えた。庭で花に水をやった。",
    "食器を洗んだ。魚を焼いた。", "写真を撮いた。動画を撮った。", "書店に行いた。絵を描いた。",
    "絵本を借りたと聞いた。花を買った。", "映画を観たい。曲を作った。", "田中は花を買った。私は苗を植えた。",
])
def test_no_borrowed_speaker_place_return_or_tense(events):
    assert _parallel_diary_blocks([events + "散歩は明日にした。" + _STATE], [], include_actions=True) is None


@pytest.mark.parametrize("change", [
    "午後の散歩は明日にしようかな", "掃除は来週に回した", "練習は急に延期になった",
    "映画は明日に変更しなかった", "明日の会議が午後に変更されました", "来週の旅行は来月に変えない",
])
def test_a_plan_is_not_evidence_of_performing_the_activity(change):
    assert _completed_diary_action(change) is None


@pytest.mark.parametrize("tier,newline", [("free", "\n"), ("plus", "\r\n"), ("premium", "\n")])
def test_exact_joined_model_draft_reaches_history_as_two_original_paragraphs(saved_piece_db, monkeypatch, consent, tier, newline):
    first = "姉はピアノを弾きました。私は写真を撮れませんでした。夕方の練習は来週に回しました。"
    second = "今は安心しています。まだ眠い。でも、楽しかった。今日は休みたい。"
    memo = first + newline + second
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, "", [first + second, ","])
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state,
                                   visual_selection=dict(theme_id="quiet_night", aspect_ratio=None, branding_mode=None))
    assert len(seen) == 1 and result["original"]["memo"] == memo
    expected = ["姉はピアノを弾き、私は写真を撮れませんでした。夕方の練習は来週に回しました。", second]
    assert result["detail"]["content_payload"]["body_blocks"] == expected
    assert result["preview"]["piece_text"] == result["detail"]["piece_text"] == "\n\n".join(expected)
    assert result["emlis_unchanged"] and result["source_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("old,new", [
    ("兄は", "私は"), ("練習室", "教室"), ("歌えなかった", "歌った"),
    ("来月", "明日"), ("今は落ち着いている。", ""), ("少し疲れた。", "疲れた。"),
])
def test_separator_never_rescues_edited_or_partial_model_text(saved_piece_db, monkeypatch, consent, old, new):
    first = _MUSIC + "発表は来月に延期した。"
    blocks = [(first + _STATE).replace(old, new), ","]
    _, state = _prepare(saved_piece_db, monkeypatch, "premium", first + "\n" + _STATE, "", blocks)
    consent(state['owner'])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)


def test_separator_must_not_combine_an_independent_action_field(saved_piece_db, monkeypatch, consent):
    memo, action = "今日は本を読みたい。", "夕方に本を読めなかった。"
    _, state = _prepare(saved_piece_db, monkeypatch, "plus", memo, action, [memo + action, ","])
    consent(state['owner'])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)
