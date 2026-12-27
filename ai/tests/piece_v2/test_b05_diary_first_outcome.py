"""Keep only the matching event directly from the original, without sending a partial field."""
import pytest
import test_emlis_two_preparations as questions

from piece_v2_contract import canonical_json_bytes
from piece_v2_generation import PieceSourceSnapshot, saved_original_literal_piece
import test_cmee_piece_request_saved_pipeline as saved
from test_cmee_piece_request_saved_pipeline import _finish_saved_request, _prepare_saved_request

# Pytest resolves these fixtures by name.
consent = questions.consent
saved_piece_db = saved.saved_piece_db


def _record(memo, action, stamp):
    return dict(id="diary-outcome", created_at=stamp, memo=memo, memo_action=action,
                category=["生活"], emotions=["平穏"], emotion_details=[dict(type="平穏", strength="medium")])


@pytest.mark.parametrize("tier,memo,earlier,event,later", [
    ("free", "本を読みたい。", "", "夕食の後に本を読んだ。", "部屋を掃除した。"),
    ("free", "お茶を飲みたい。", "", "写真を撮った。けれど、お茶を飲めなかった。", ""),
    ("plus", "今日は少し疲れた。絵を描きたかった。", "", "部屋を掃除した。でも、絵を描けなかった。", ""),
    ("premium", "手紙を書きたかった。", "", "朝から仕事をした。それでも、手紙を書いた。", ""),
    ("plus", "手紙を書きたかった。", "", "結局、手紙を書けなかった。", "写真を撮った。"),
    ("premium", "映画を見たい。", "", "夜に映画を見た。", "朝から仕事をした。"),
    ("free", "本を読みたい。", "部屋を掃除した。", "本を読んだ。", ""),
    ("plus", "手紙を書きたかった。", "写真を撮った。", "結局、手紙を書けなかった。", ""),
    ("premium", "映画を見たい。", "朝から仕事をした。", "夜に映画を見た。", ""),
    ("plus", "今日は少し疲れた。寝る前に本を読みたかった。", "部屋を掃除した。", "本を読んだ。", "写真を撮った。"),
    ("free", "写真を撮りたい。", "朝から仕事をした。部屋を掃除した。", "夜に写真を撮った。", ""),
    ("free", "今日は早く帰りたい。", "", "残業した。帰れなかった。", ""),
    ("plus", "早く寝たかった。", "部屋を掃除した。", "結局、早く寝られなかった。", ""),
    ("premium", "一人で歩きたい。", "部屋を掃除した。", "駅まで歩いた。", ""),
    ("plus", "今日は早く帰りたかった。", "", "朝から仕事をした。でも、早く帰れなかった。", ""),
])
def test_exact_original_event_survives_independent_review(
        saved_piece_db, monkeypatch, consent, tier, memo, earlier, event, later):
    stamp = saved_piece_db.query("SELECT (now()-interval '5 seconds')::text AS stamp")["rows"][0]["stamp"]
    state = _prepare_saved_request(saved_piece_db, monkeypatch, _record(memo, earlier + event + later, stamp),
                                   tier=tier, receive_questions=False)
    consent(state['owner'])
    result = _finish_saved_request(saved_piece_db, monkeypatch, state, expected_piece_author_calls=0)
    assert result["detail"]["content_payload"]["body_blocks"] == [memo, event]
    assert result["detail"]["piece_text"] == result["preview"]["piece_text"] == memo + "\n\n" + event
    assert result["original"]["memo_action"] == earlier + event + later
    assert result["source_unchanged"] and result["emlis_unchanged"] and result["quota_consumptions"] == 1


@pytest.mark.parametrize("action", [
    "本を読んだ。いや、読んでいない。", "本を読んだ。実は読めなかった。", "本を読んだ。前の文を訂正した。",
    "本を読んだ。だから部屋を掃除した。", "本を読んだ。暇だったから。", "本を読んだ。でも全部ではない。",
    "本を読んだ。たぶん。", "本を読んだ。今日も本を買った。", "本を読んだ。小説を読んだ。",
    "本を読んだ。部屋を掃除しなかった。", "本を読んだ。部屋を掃除した。訂正。", "本を読んだ。公開しないで。",
    "先生が本を読んだ。部屋を掃除した。", "本を読んだ。母が部屋を掃除した。", "本を読んだ。それを片付けた。",
    "手紙を読んだ。部屋を掃除した。", "本を読んだ。部屋を掃除した",
    "部屋を掃除しなかった。本を読んだ。", "部屋を掃除した。それでも、本を読んだ。",
    "部屋を掃除した。そのまま本を読んだ。", "部屋を掃除した。でも、本を読んだ。",
    "部屋を掃除した。本を読まなかった。本を読んだ。", "部屋を掃除した。本を読んだ。訂正。",
    "部屋を掃除した。本を読んだ。実は読んでいない。", "部屋を掃除した。本を読んだ。たぶん。",
    "部屋を掃除した。母が本を読んだ。", "部屋を掃除した。手紙を読んだ。",
    "本を買った。本を読んだ。", "小説を読んだ。本を読んだ。", "写真を撮ったので、本を読んだ。",
    "明日は部屋を掃除する。本を読んだ。", "公開しないで。本を読んだ。",
])
def test_uncertain_or_linked_events_never_authorize_an_excerpt(action):
    memo = "本を読みたい。"
    raw = canonical_json_bytes(_record(memo, action, "2026-12-15T00:00:00Z"))
    source = PieceSourceSnapshot("owner", "diary-outcome", "emlis.current_input_bundle.v1",
                                  memo + "\n\n" + action, saved_original_json=raw)
    assert saved_original_literal_piece(source) is None


@pytest.mark.parametrize("memo,action", [
    ("早く帰りたい。", "母が残業した。帰れなかった。"),
    ("早く帰りたい。", "残業した。帰れなかった。やっぱり帰れた。"),
    ("早く寝たい。", "残業した。帰れなかった。"),
    ("早く帰りたい。", "残業した。帰れなかったら困る。"),
    ("読みたい。", "部屋を掃除した。読んだ。"),
    ("一人で歩きたい。", "駅まで歩いた。夜に歩いた。"),
    ("お茶を飲みたい。", "写真を撮った。けれど、お茶を飲めなかった。訂正。"),
    ("お茶を飲みたい。", "写真を撮った。けれど、母がお茶を飲めなかった。"),
    ("お茶を飲みたい。", "写真を撮った。けれど、水を飲めなかった。"),
    ("お茶を飲みたい。", "写真を撮った。けれど、それを飲めなかった。"),
    ("お茶を飲みたい。", "母が写真を撮った。けれど、お茶を飲めなかった。"),
    ("お茶を飲みたい。", "写真を撮った。けれど、お茶を飲めなかったかもしれない。"),
    ("本を読みたい。", "本を読んだ。けれど、本を読めなかった。"),
    ("本を読みたい。", "絵本を読んだ。でも、本を読めなかった。"),
    ("本を読みたい。", "部屋を掃除した。でも、そのまま本を読めなかった。"),
    ("本を読みたい。", "読んだ。けれど、本を読めなかった。"),
    ("本を読みたい。", "部屋を掃除した。でも、公開しないで。"),
    ("本を読みたい。", "日記を書いた。でも、本を読めなかったと聞いた。"),
])
def test_no_guessed_result_or_detached_qualification(memo, action):
    raw = canonical_json_bytes(_record(memo, action, "2026-12-15T00:00:00Z"))
    source = PieceSourceSnapshot("owner", "diary-outcome", "emlis.current_input_bundle.v1",
                                 memo + "\n\n" + action, saved_original_json=raw)
    assert saved_original_literal_piece(source) is None


@pytest.mark.parametrize("tier,memo", [
    ("free", "あの時は本当に嬉しかった。今でも嬉しい。"),
    ("free", "あの時は楽しかった。今でも思い出すと嬉しい。"),
    ("plus", "あの頃はよく眠れなかった。今は少し眠れるようになった。だけど、夜になると不安になる。"),
    ("premium", "あの時は緊張していた。けれど、今はほっとしている。明日のことを考えると少し不安。今日は早く寝たい。"),
    ("plus", "あの時は寂しかった。今も少し寂しい。"),
    ("premium", "あの時は怖かった。今は少し安心している。"),
    ("plus", "あの時は緊張していた。今はほっとしている。"),
    ("premium", "明日のことを考えると少し不安。でも、ちょっと楽しみ。"),
    ("free", "あの頃はうまく言えなかったけど、本当は寂しかった。今なら話せるかもしれない。"),
    ("plus", "あの日は不安だった。あれから少しずつ落ち着いてきた気がする。"),
    ("premium", "一人でいるとほっとする。今日はゆっくりしたい。"),
])
def test_time_is_not_an_unresolved_object(saved_piece_db, monkeypatch, consent, tier, memo):
    from test_b05_piece_model_saved_pipeline import _check_saved_short_thought

    _check_saved_short_thought(saved_piece_db, monkeypatch, tier, memo, "", None, True,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,draft", [
    ("あの時は寂しかった。今も少し寂しい。", "あの時は寂しかった。今は寂しくない。"),
    ("あの時は本当に嬉しかった。今でも嬉しい。", "今でも嬉しい。"),
    ("あの時は母が寂しかった。今も少し寂しい。", None),
    ("あの時は楽しかった。今でも思い出すと嬉しい。", "今でも思い出すと嬉しい。"),
    ("あの時は不安だった。今では母が思い出すと怖い。", None),
    ("あの時は嬉しかった。今もそれを思い出すと悲しい。", None),
    ("あの頃は言えなかったけど、本当は寂しかった。今なら話せるかもしれない。", "今なら話せる。"),
    ("あの時は嬉しかった。今なら話せるかもしれない。", None),
    ("あの時はそれを見た。今はほっとしている。", None),
])
def test_retention_cannot_reassign_change_or_omit_a_state(saved_piece_db, monkeypatch, consent, memo, draft):
    from test_b05_piece_model_saved_pipeline import _check_saved_short_thought

    _check_saved_short_thought(saved_piece_db, monkeypatch, "plus", memo, "", [draft or memo], False,
                               receive_questions=False, consent=consent)


@pytest.mark.parametrize("memo,draft,eligible", [
    ("あの時は悲しかった。それでも、今は少し前を向けそうな気がする。", None, True),
    ("あの日は不安だった。今なら一歩ずつ前に進めるかもしれない。", None, True),
    ("あの頃は怖かった。今は少し落ち着けそう。", None, True),
    ("あの時は悲しかった。それでも、今は少し前を向けそうな気がする。",
     "あの時は悲しかった。それでも、今は前を向ける。", False),
    ("あの頃は怖かった。今は少し落ち着けそう。", "今は少し落ち着けそう。", False),
    ("あの時は悲しかった。今ならできるかもしれない。", None, False),
    ("あの日は不安だった。今は母が前を向けそうな気がする。", None, False),
    ("あの時は悲しかった。今ならそれを向けるかもしれない。", None, False),
])
def test_qualified_prospect_stays_intact(saved_piece_db, monkeypatch, consent, memo, draft, eligible):
    from test_b05_piece_model_saved_pipeline import _check_saved_short_thought

    _check_saved_short_thought(saved_piece_db, monkeypatch, "premium", memo, "", [draft or memo], eligible,
                               receive_questions=False, consent=consent)
