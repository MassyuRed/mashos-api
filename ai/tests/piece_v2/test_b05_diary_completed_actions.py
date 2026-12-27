"""Keep completed daily activities and a separately written result in order."""
import pytest
import test_emlis_two_preparations as questions

from piece_v2_content_policy import ENVELOPES
from piece_v2_contract import PieceContractError, canonical_json_bytes
from piece_v2_generation import PieceSourceSnapshot, _parallel_diary_blocks, saved_original_short_memo_piece
from piece_v2_linked_diary import saved_diary_continuation
import test_b05_diary_linked_fields as saved
from test_b05_diary_linked_fields import _prepare, _finish_saved_request

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


_CLOCK = "朝は部屋を掃除した。昼は公園を歩いた。夜は本を読んだ。"
_CLOCK_LIST = "朝は部屋を掃除し、昼は公園を歩き、夜は本を読んだ。"
_FATIGUE = "少し疲れた。でも、楽しかった。明日は休みたい。今日は早く寝たい。"
_READING = "あの頃は本を読めなかった。今なら少し読めそう。まだ不安。でも、ちょっと楽しみ。"
_CHORES = "散歩をした。部屋を掃除した。洗濯をした。"
_RECALL = "あの頃は日記を書けなかった。今なら少し書けそう。まだ不安。"
_ATTEMPT = "夜に日記を書いてみた。"


@pytest.mark.parametrize("tier,memo,action,expected", [
    ("free", _CLOCK + _FATIGUE, "", [_CLOCK_LIST + _FATIGUE]),
    ("plus", "部屋を片付けた。洗濯をした。食材を買った。\n" + _READING, "",
     ["部屋を片付け、洗濯をし、食材を買った。", _READING]),
    ("premium", "今日は休み。朝に散歩した。昼にパンを買った。夕方に家まで歩いた。\n"
                "少し疲れた。ちょっと嬉しい。明日はゆっくり休みたい。今日は早く寝たい。", "",
     ["今日は休み。朝に散歩し、昼にパンを買い、夕方に家まで歩いた。",
      "少し疲れた。ちょっと嬉しい。明日はゆっくり休みたい。今日は早く寝たい。"]),
    ("free", "今日は休み。散歩をした。パンを買った。部屋を掃除した。少し疲れた。でも、少し嬉しい。今日は早く寝たい。", "",
     ["今日は休み。散歩をし、パンを買い、部屋を掃除した。少し疲れた。でも、少し嬉しい。今日は早く寝たい。"]),
    ("plus", _CLOCK + "\n" + _RECALL, "", [_CLOCK, _RECALL]),
    ("premium", "朝は日記を書きました。昼は絵を描きました。夜はお茶を飲みました。\r\n" + _READING, "",
     ["朝は日記を書き、昼は絵を描き、夜はお茶を飲みました。", _READING]),
    ("plus", _CHORES + "\n" + _RECALL, _ATTEMPT,
     ["散歩をし、部屋を掃除し、洗濯をした。", _RECALL, _ATTEMPT]),
    ("premium", "今日は休み。朝に散歩をした。昼にパンを買った。少し疲れた。まだ眠い。でも、本を読みたい。", "寝る前に本を読めた。",
     ["今日は休み。朝に散歩をし、昼にパンを買った。少し疲れた。まだ眠い。でも、本を読みたい。", "寝る前に本を読めた。"]),
    ("free", "部屋を掃除した。洗濯をした。少し疲れた。少し眠い。でも、手紙を書きたい。", "夕方に手紙を書けなかった。",
     ["部屋を掃除した。洗濯をした。少し疲れた。少し眠い。でも、手紙を書きたい。", "夕方に手紙を書けなかった。"]),
    ("plus", "朝に部屋を掃除した。昼に洗濯をした。\n本を読みたい。", "本を読んだ。",
     ["朝に部屋を掃除した。昼に洗濯をした。", "本を読みたい。", "本を読んだ。"]),
])
def test_the_same_complete_account_reaches_preview_and_history(saved_piece_db, monkeypatch, consent, tier, memo, action, expected):
    lines = memo.splitlines() + action.splitlines()
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, action, lines)
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state)
    assert [slot["literal"] for slot in seen[0]["prepared"]["control"]["field_slots"].values()] == lines
    assert result["detail"]["content_payload"]["body_blocks"] == expected
    text = result["preview"]["piece_text"]
    assert text == result["detail"]["piece_text"] == "\n\n".join(expected)
    assert text.count("。") <= ENVELOPES["short_essay"][2]
    assert (result["original"]["memo"], result["original"]["memo_action"]) == (memo, action)
    assert result["source_unchanged"] and result["emlis_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("memo,action,altered", [
    (_CLOCK + _FATIGUE, "", ["朝は部屋を掃除し、夜は本を読んだ。" + _FATIGUE]),
    (_CLOCK + _FATIGUE, "", [_CLOCK_LIST + _FATIGUE.replace("寝たい", "寝た")]),
    (_CHORES + "\n" + _RECALL, _ATTEMPT, [_CHORES, _RECALL, "夜に日記を書けた。"]),
    (_CHORES + "\n" + _RECALL, _ATTEMPT, [_CHORES, _RECALL, _RECALL]),
    (_CHORES + "\n" + _RECALL, _ATTEMPT, [_CHORES, _ATTEMPT, _RECALL]),
])
def test_changed_model_selection_is_not_repaired(saved_piece_db, monkeypatch, consent, memo, action, altered):
    _, state = _prepare(saved_piece_db, monkeypatch, "premium", memo, action, altered)
    consent(state['owner'])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)


def _source(memo, action=""):
    record = dict(id="activities", memo=memo, memo_action=action, category=["生活"], created_at="2026-12-16T00:00:00Z",
                  emotions=["平穏"], emotion_details=[dict(type="平穏", strength="medium")])
    text = memo + ("\n\n" + action if action else "")
    return PieceSourceSnapshot("owner", "activities", "emlis.current_input_bundle.v1", text,
                               saved_original_json=canonical_json_bytes(record))


@pytest.mark.parametrize("first,second", [
    ("朝は部屋を掃除した", "夜は本を読んだ"),
    ("朝ご飯を食べた", "お茶を飲んだ"),
    ("手紙を書いた", "家まで走った"),
    ("公園を歩きました", "水を飲みました"),
    ("漫画を読みました", "パンを買いました"),
    ("家まで走った", "晩ご飯を食べた"),
    ("水を飲んだ", "絵を描いた"),
])
def test_exact_inflection_and_final_tense(first, second):
    stems = {"朝は部屋を掃除した": "朝は部屋を掃除し", "朝ご飯を食べた": "朝ご飯を食べ",
             "手紙を書いた": "手紙を書き", "公園を歩きました": "公園を歩き", "漫画を読みました": "漫画を読み",
             "家まで走った": "家まで走り", "水を飲んだ": "水を飲み"}
    rest = "少し眠い。" + _FATIGUE
    source = _source(first + "。" + second + "。" + rest)
    expected = stems[first] + "、" + second + "。" + rest
    assert saved_original_short_memo_piece(source, verbatim_blocks=(expected,)).piece_text == expected
    assert saved_original_short_memo_piece(source, verbatim_blocks=(expected.replace("、", "から、", 1),)) is None


@pytest.mark.parametrize("first", [
    "母が部屋を掃除した", "田中は部屋を掃除した", "それを買った", "掃除をしなかった", "部屋を掃除したい",
    "掃除をしたと聞いた", "明日は掃除した", "掃除しった", "洗濯をしました", "朝に掃除した",
    "洗濯をした", "公開しないで", "読んだ", "部屋を掃除した\n\n", "部屋を掃除するかもしれない",
])
def test_no_inferred_activity_or_shift_of_tense(first):
    rest = "洗濯をした。少し眠い。" + _FATIGUE
    source = _source(first + "。" + rest)
    assert _parallel_diary_blocks([source.original_text], [], include_actions=True) is None
    assert saved_original_short_memo_piece(source, verbatim_blocks=(first[:-1] + "、" + rest,)) is None


@pytest.mark.parametrize("action", [
    "手紙を書いた。", "日記を読んだ。", "昨日は母が日記を書いた。", "日記を書きたい。", "それを書いた。",
    "日記を書いた。実は書いていない。", "日記を書いた。公開しないで。", "日記を書いたと聞いた。"
])
def test_no_result_is_borrowed_from_an_unrelated_action(action):
    assert saved_diary_continuation(_source(_CHORES + "\n" + _RECALL, action)) is None


@pytest.mark.parametrize("activities", [
    "午後は掃除した。朝は散歩した。", "午前は掃除した。午前中は散歩した。",
    "朝は掃除した。昼は散歩した。夕方は料理した。夜は本を読んだ。朝は掃除した。",
    "本を読んだ。少し疲れた。", "掃除をした。昼は散歩した。", "昼に散歩した。公園を歩いた。"
])
def test_no_link_across_ambiguous_or_reversed_times(activities):
    assert _parallel_diary_blocks([activities + "まだ眠い。" + _FATIGUE], [], include_actions=True) is None


def test_keep_the_list_in_its_original_paragraph():
    assert _parallel_diary_blocks(["部屋を掃除した。", "日記を書いた。" + _FATIGUE + "まだ眠い。"],
                                  [], include_actions=True) is None
    assert _parallel_diary_blocks(_CLOCK.rstrip("。").split("。") + _FATIGUE.rstrip("。").split("。"),
                                  [], include_actions=True) == (
        _CLOCK_LIST.rstrip("。") + "。少し疲れた", "でも、楽しかった。明日は休みたい", "今日は早く寝たい")
