"""Keep each day's action independent of a reason the author did not give."""
import copy

import pytest

from cocolon_meaning_experience_engine.history_task_contrast import receive
from test_emlis_history_task_contrast import pair


def history(prefix="上司に来週の当番について相談", last="できなかった。", old=None):
    current = prefix + last
    older = old if old is not None else prefix + "した。少し安心できた。"
    source, writer = pair(current, older)
    second, material = pair(current, prefix + "した。")
    source["past_user_records"].extend(second["past_user_records"])
    writer["records"].extend(material["records"][1:])
    writer["source_context_version"] = "bound_field_and_answer_context.v1"
    originals = [source["current"]] + [row["original"] for row in source["past_user_records"]]
    for row, record in zip(originals, writer["records"]):
        record.update(meaning_state="NOT_GENERATED", active_state="RESOLVED",
                      metadata={k: copy.deepcopy(v) for k, v in row.items() if k != "memo"})
    return source, writer


@pytest.mark.parametrize("prefix,verb", [
    ("上司に来週の当番について相談", "相談"),
    ("先生に今日の練習について連絡", "連絡"),
    ("先輩に日程について質問", "質問"),
])
@pytest.mark.parametrize("last", ["できなかった。", "できませんでした。"])
def test_a_past_action_next_to_relief_is_not_a_cause_or_a_later_success(prefix, verb, last):
    source, writer = history(prefix, last)
    original = copy.deepcopy((source, writer))
    result = receive(source, writer)
    assert result.startswith("今回は、") and verb + "できなかった" in result
    assert "穏やか" in result and "以前" in result and verb + "した" in result
    assert not any(w in result for w in ["から", "ことで", "安心", "翌日", "結果", "原因", "理由"])
    assert (source, writer) == original
    source["past_user_records"].reverse()
    writer["records"][1:] = reversed(writer["records"][1:])
    assert receive(source, writer) == result


@pytest.mark.parametrize("old", [
    "上司に来週の当番について相談したから、安心した。", "上司に来週の当番について相談した。実は違った。",
    "上司に来週の当番について相談した。先輩の話だ。", "上司に今週の当番について相談した。",
    "同僚に来週の当番について相談した。", "上司に来週の当番について相談できなかった。",
    "部長が上司に来週の当番について相談した。", "上司に来週の当番について確認した。",
])
def test_all_earlier_statements_must_be_bound_and_compatible(old):
    assert receive(*history(old=old)) is None


@pytest.mark.parametrize("last", [
    "した。", "できなかったわけではない。", "できなかった。あとで相談した。",
    "できなかったと聞いた。", "しないことにした。", "できないかもしれない。", "できなかった？",
])
def test_the_current_statement_must_be_complete(last):
    assert receive(*history(last=last)) is None


@pytest.mark.parametrize("key", [
    "interpretation_corrections", "current_answers", "user_frame_feedback", "watashi_map_reception",
    "prior_answers", "kokoro_comparison", "response_purpose",
])
def test_other_admitted_sources_keep_their_reader(key):
    source, writer = history()
    source[key] = [{}]
    assert not receive(source, writer)


def test_do_not_use_a_row_absent_from_the_writer_or_lose_a_correction():
    source, writer = history()
    writer["records"].pop()
    assert not receive(source, writer)
    source, writer = history()
    source["past_user_records"][1]["interpretation_corrections"] = [{}]
    assert not receive(source, writer)
    source, writer = history()
    writer["records"][2]["metadata"]["emotions"] = ["不安"]
    assert not receive(source, writer)
    source, writer = history()
    writer["records"][0]["active_fields"][0]["text"] = "相談した。"
    assert not receive(source, writer)
