"""Keep who acted, declined or could not act through a visual edit and reread."""
import pytest
import test_emlis_two_preparations as questions

from piece_v2_contract import PieceContractError
from piece_v2_generation import _parallel_diary_blocks
import test_b05_diary_linked_fields as saved
from test_b05_diary_linked_fields import _prepare, _finish_saved_request

# Bind the same synthetic owner as the other saved diary tests.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


_TAIL = "少し疲れた。まだ眠い。でも、楽しかった。今日は早く寝たい。"
_PEOPLE = "姉は日記を書いた。私は絵を描いた。私は本を読んだ。"
_DEFER = "朝は食材を買いました。昼は掃除を見送りました。夜は料理をしました。"
_NEGATIVE = "午前は公園を歩いた。午後は洗濯しなかった。夕方にお茶を飲んだ。"
_TWO_ACTORS = "父は公園を歩いた。私は駅まで走った。"
_TWO_ACTORS_JOINED = "父は公園を歩き、私は駅まで走った。"


@pytest.mark.parametrize("tier,memo,blocks", [
    ("free", _PEOPLE + _TAIL, ["姉は日記を書き、私は絵を描いた。私は本を読んだ。" + _TAIL]),
    ("plus", _DEFER + "\r\n" + _TAIL, ["朝は食材を買い、昼は掃除を見送り、夜は料理をしました。", _TAIL]),
    ("premium", _NEGATIVE + _TAIL, ["午前は公園を歩き、午後は洗濯しなかった。夕方にお茶を飲んだ。" + _TAIL]),
    ("premium", "朝は僕が台所を掃除した。昼は弟が買い物をした。夜は僕が料理をした。\n" + _TAIL,
     ["朝は僕が台所を掃除し、昼は弟が買い物をし、夜は僕が料理をした。", _TAIL]),
    ("free", "祖母が公園を歩きました。わたしは駅まで走りました。\n" + _TAIL + "明日は休みたい。",
     ["祖母が公園を歩き、わたしは駅まで走りました。", _TAIL + "明日は休みたい。"]),
    ("plus", "本を読みました。日記を書けませんでした。\n少し疲れた。",
     ["本を読みました。日記を書けませんでした。", "少し疲れた。"]),
    ("free", "母は読書をした。私は運動を見送った。", ["母は読書をした。私は運動を見送った。"]),
    ("premium", "朝は散歩できなかった。昼にパンを買った。", ["朝は散歩できなかった。昼にパンを買った。"]),
    ("plus", "掃除はしなかった。洗濯だけした。", ["掃除はしなかった。洗濯だけした。"]),
    ("premium", "今日は疲れた。洗濯だけした。夕方は運動しなかった。",
     ["今日は疲れた。洗濯だけした。夕方は運動しなかった。"]),
    ("free", "朝は散歩をした。昼は買い物。夕方は仕事をした。夜は運動を見送った。",
     ["朝は散歩をした。昼は買い物。夕方は仕事をした。夜は運動を見送った。"]),
    ("free", _TWO_ACTORS + _TAIL + "まだ疲れている。", [_TWO_ACTORS_JOINED + _TAIL + "まだ疲れている。"]),
    ("plus", _TWO_ACTORS + "今はもう疲れていない。\n" + _TAIL,
     [_TWO_ACTORS_JOINED + "今はもう疲れていない。", _TAIL]),
    ("premium", "朝に掃除をしました。夕方に運動を見送りました。\n今朝は疲れていました。" + _TAIL,
     ["朝に掃除をし、夕方に運動を見送りました。", "今朝は疲れていました。" + _TAIL]),
    ("plus", _TWO_ACTORS + _TAIL + "まだ疲れが残っている。",
     [_TWO_ACTORS_JOINED + _TAIL + "まだ疲れが残っている。"]),
    ("premium", _TWO_ACTORS + _TAIL + "今も少し疲れが残る。",
     [_TWO_ACTORS_JOINED + _TAIL + "今も少し疲れが残る。"]),
])
def test_actors_and_each_outcome_survive_save(saved_piece_db, monkeypatch, consent, tier, memo, blocks):
    seen, state = _prepare(saved_piece_db, monkeypatch, tier, memo, "", memo.splitlines())
    consent(state["owner"])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state,
                                   visual_selection=dict(theme_id="quiet_night", aspect_ratio=None, branding_mode=None))
    assert len(seen) == 1
    assert result["detail"]["content_payload"]["body_blocks"] == blocks
    assert result["preview"]["piece_text"] == result["detail"]["piece_text"] == "\n\n".join(blocks)
    assert result["original"]["memo"] == memo and result["source_unchanged"]
    assert result["emlis_unchanged"] and result["quota_consumptions"] == 1


def test_multi_line_actions_and_time_labels_need_no_model(saved_piece_db, monkeypatch, consent):
    memo = "朝は散歩をした。\n昼は買い物。\n夕方は仕事をした。\n夜は運動を見送った。"
    blocks = ["朝は散歩をした。昼は買い物。", "夕方は仕事をした。夜は運動を見送った。"]
    seen, state = _prepare(saved_piece_db, monkeypatch, "plus", memo, "", blocks)
    consent(state["owner"])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state, expected_piece_author_calls=0)
    assert not seen
    assert result["preview"]["piece_text"] == result["detail"]["piece_text"] == "\n\n".join(blocks)
    assert result["original"]["memo"] == memo and result["source_unchanged"] and result["emlis_unchanged"]


@pytest.mark.parametrize("memo,altered", [
    (_PEOPLE, "姉は日記を書いた。姉は絵を描いた。私は本を読んだ。"),
    (_PEOPLE, "日記を書いた。私は絵を描いた。私は本を読んだ。"),
    (_DEFER, _DEFER.replace("見送りました", "しました")),
    (_NEGATIVE, _NEGATIVE.replace("しなかった", "できなかった")),
    (_NEGATIVE, _NEGATIVE.replace("午後は洗濯しなかった。", "")),
    (_TWO_ACTORS + "まだ疲れている。", _TWO_ACTORS + "まだ疲れていた。"),
    (_TWO_ACTORS + "今は疲れていない。", _TWO_ACTORS + "今は疲れている。"),
    (_TWO_ACTORS + "昨日は疲れていた。", _TWO_ACTORS + "昨日は父が疲れていた。"),
    (_TWO_ACTORS + "今も疲れが残っている。", _TWO_ACTORS + "今は疲れが残っていない。"),
])
def test_model_cannot_reassign_omit_or_change_outcomes(saved_piece_db, monkeypatch, consent, memo, altered):
    _, state = _prepare(saved_piece_db, monkeypatch, "plus", memo + _TAIL, "", [altered + _TAIL])
    consent(state["owner"])
    with pytest.raises(PieceContractError, match="PIECE_SOURCE_NOT_ELIGIBLE"):
        _finish_saved_request(saved_piece_db, monkeypatch, state)


@pytest.mark.parametrize("events", [
    "母は掃除した。絵を描いた。日記を書いた。",
    "私は公園を歩いた。父は家まで走った。",  # ambiguous subsequent feeling
    "姉は絵を描いた。弟は日記を書いた。",
    "田中は掃除した。私は絵を描いた。私は本を読んだ。",
    "私は掃除した。姉は絵を描いた。僕は本を読んだ。",
    "私は朝に妹が掃除をした。私は本を読んだ。",
    "掃除を見送りたい。洗濯をした。", "散歩を見送ったそうだ。料理をした。",
    "掃除を見送った。洗濯をしました。", "夜は散歩した。朝は掃除しなかった。",
    "掃除をしなかった。洗濯をした。", "公園を歩いた。手紙を書まなかった。",
    "洗濯を見送った。部屋を掃除した。ここは公開しないで。",
])
def test_no_implicit_speaker_unverified_tense_or_consent(events):
    assert _parallel_diary_blocks([events + _TAIL], [], include_actions=True) is None


@pytest.mark.parametrize("outcome", [
    "小説を読めなかった", "食材を買わなかった", "散歩ができなかった", "水を飲まなかった",
    "駅まで走れなかった", "朝ご飯を食べられなかった", "部屋を片付けなかった", "絵を描かなかった",
])
def test_unperformed_action_closes_the_list(outcome):
    diary = "日記を書いた。" + outcome + "。お茶を飲んだ。" + _TAIL
    assert _parallel_diary_blocks([diary], [], include_actions=True) == (
        "日記を書き、" + outcome + "。お茶を飲んだ。" + _TAIL,)


@pytest.mark.parametrize("state", [
    "まだ少し疲れてる", "最近は緊張していた", "今も心配しています", "昨日は全然疲れてなかった",
    "今朝は疲れていませんでした", "今は落ち着いている", "もう安心してる",
    "疲れがまだ残っている", "もう緊張は残っていない", "不安が少し残ります", "疲れが取れていない",
])
def test_continuing_condition_keeps_its_written_time_and_polarity(state):
    diary = _TWO_ACTORS + _TAIL + state + "。"
    assert _parallel_diary_blocks([diary], [], include_actions=True) == (_TWO_ACTORS_JOINED + _TAIL + state + "。",)


@pytest.mark.parametrize("clause", [
    "母は疲れている", "父が疲れていないと聞いた", "それで疲れている", "まだ疲れていて", "疲れていないなら",
    "姉の疲れが残っている", "疲れが残っているそうだ",
])
def test_incomplete_or_someone_elses_condition_is_not_the_writers_state(clause):
    assert _parallel_diary_blocks([_TWO_ACTORS + _TAIL + clause + "。"], [], include_actions=True) is None
