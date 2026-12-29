"""A specific explanation belongs to its own occasion, even for recurring tasks."""
import json

import pytest

import emlis_current_map_explanations as projection
import emlis_interpretation_updates as updates
from emlis_watashi_map_context import _current_choice
from cocolon_meaning_experience_engine.natural_reply import NaturalReplyInput


@pytest.mark.parametrize("earlier,today", [
    ("出勤する日の朝に洗濯した。", "休みの日の午後に洗濯した。"),
    ("夏の朝に散歩した。", "冬の朝に散歩した。"),
    ("雨の日の朝に運動した。", "晴れた日の朝に運動した。"),
    ("朝に散歩した。", "昼休みに散歩した。"),
    ("平日は朝に買い物をした。", "休日は夕方に買い物をした。"),
    ("平日は朝に買い物をした。", "買い物をした。"),
    ("後輩と資料を確認した。", "後輩と資料を確認した。今回は締め切りが迫っていたため。"),
    ("同僚に会場の予約を頼んだ。", "同僚に会場の予約を頼んだ。今回は担当する時間がなかった。"),
    ("同僚に受付を頼んだ。", "同僚に受付を頼んだ。いや、お願いしていない。"),
    ("当番を断った。", "当番を断った。いや、引き受けた。"),
])
def test_same_noun_different_conditions(earlier, today):
    row = dict(input_id="one", explanation="そのときは、自分の予定を優先したかったからです。")
    for first, second in ((earlier, today), (today, earlier)):
        history = [dict(input_id="one", original=dict(memo=first, category=["生活"]))]
        for field in ("memo", "memo_action"):
            current = {field: second, "category": ["生活"]}
            assert not updates.select_explanations(current, history, [row])
            marker = dict(row, disputed=True, explanation=None)
            assert updates.select_explanations(current, history, [row, marker]) == [marker]


@pytest.mark.parametrize("earlier,today", [
    ("出勤する日の朝に洗濯した。", "出勤日の朝に洗濯しました。"),
    ("雨の日に運動した。", "雨が降った日に運動しました。"),
    ("夏の朝に散歩した。", "夏の朝に散歩しました。"),
    ("今日は会場を予約した。", "今日も会場を予約した。"),
])
def test_relevant_note_survives_with_its_qualification(earlier, today):
    history = [dict(input_id="one", original=dict(memo=earlier, category=["生活"]))]
    row = dict(input_id="one", explanation="自分の予定を優先したかったのは、この時だけです。",
               created_at="2026-12-01T09:00:00Z", id="note", revision=2)
    current = dict(memo=today, category=["生活"])
    selected = updates.select_explanations(current, history, [row])
    assert updates.guards(selected) == [["note", 2]]
    material = NaturalReplyInput("ref", json.dumps({"past_user_records": history}))
    assert json.loads(updates.attach(material, selected).eius_context_json) == [
        dict(record=2, at=row["created_at"], person_explanation=row["explanation"])]
    assert not updates.select_explanations(dict(current, category=["仕事"]), history, [row])


def test_old_time_and_overlong_entries_do_not_crowd_out_a_relevant_note():
    history = [dict(input_id=str(i), original=dict(memo=("夏" if i == 0 else "冬") + "の朝に散歩した。"))
               for i in range(6)]
    rows = [dict(input_id=str(i), explanation=value) for i, value in enumerate([
        "暑さを避けたかったから。", "前のことを" * 410 + "というわけではない。", "日差しを浴びたかったから。",
        "日差しを浴びたかったから。", "明るいうちに歩きたかったから。", "それは違います。"])]
    selected = updates.select_explanations(dict(memo="冬の朝に散歩した。"), history, rows)
    assert selected[0]["disputed"] and selected[0]["explanation"] is None
    assert selected[1:] == [rows[2], rows[4]]


@pytest.mark.parametrize("note,reason", [
    ("当番を断りました。家族と過ごしたかったからです。", "家族と過ごしたかった"),
    ("当番を断ったのは、忙しかったからじゃなくて、家族と過ごしたかったからです。", "家族と過ごしたかった"),
    ("当番を断ったのは、家族と過ごしたかったから。いや、家で休みたかったから。", "家で休みたかった"),
    ("当番を断ったのは、家族と過ごしたかったから。正確には、子どもと過ごしたかったからです。", "子どもと過ごしたかった"),
    ("当番を断ったのは、家族と過ごしたかったわけじゃなくて、一人で休みたかったからです。", "一人で休みたかった"),
    ("当番を断ったのは、家族と過ごしたかったから。訂正、家で休みたかったから。", "家で休みたかった"),
    ("当番を断ったのは、別の仕事が入ったから。いや、休みたかったから。", None),
    ("当番を断りました。家族と過ごしたかったです。", None),
    ("当番を断りました。先輩が休みたかったからです。", None),
    ("当番を断りました。予定があったからかもしれません。", None),
    ("今度は当番を断るつもりです。休みたかったからです。", None),
    ("当番を断ったのは、家族と過ごしたかったから。いや、同僚が休みたかったから。", None),
    ("当番を断ったのは、家族と過ごしたかったから。いや、休みたかったから。訂正、出かけたかったから。", None),
])
def test_reason_is_explicitly_linked_to_a_personal_past_choice(note, reason):
    record = dict(memo="別の仕事が入ったので、私は当番を断りました。")
    assert projection._reason(_current_choice(record), note) == (("当番を断った", reason) if reason else None)
    material = dict(current=record, interpretation_corrections=[{}])
    result = projection.receive_choice_purpose(material, note, "外出できたのですね。")
    if reason:
        assert result == reason.removesuffix("たかった") + "たくて、当番を断ったんですね。"
    else:
        assert result == "外出できたのですね。"
