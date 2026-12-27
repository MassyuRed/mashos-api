"""A wish, a chosen time and a matching completed action remain one explanation."""

from copy import deepcopy
import json
import pytest
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_times import (
    TIME_EDGE,
    _read,
    comparison,
)
import test_analysis_consultation_turns as turns
from test_analysis_named_contacts import OWNER, core, maps, source_snapshot

pairs = [
    [
        ("忘れないうちに書き留めたくて、", "昼休みに日記を書きました。", ["生活"]),
        ("一日を振り返りたくて、", "寝る前に日記を書きました。", ["生活"]),
    ],
    [
        ("集中して読みたくて、", "出勤前に本を読みました。", ["仕事"]),
        ("ゆっくり読みたいと思って、", "夕食後に本を読みました。", ["趣味"]),
    ],
    [
        (
            "忘れないうちに復習したくて、",
            "授業のあとに英語の勉強をしました。",
            ["学習"],
        ),
        ("一人で集中したくて、", "早朝に英語の勉強をしました。", ["学習"]),
    ],
    [
        ("日差しが強くなる前に歩きたくて、", "朝に散歩しました。", ["健康"]),
        ("涼しくなってから歩きたくて、", "夕方に散歩しました。", ["健康"]),
    ],
]


def _save(monkeypatch, entries):
    def prepare(records):
        snapshot = source_snapshot(len(records), tier="plus")
        for row, (memo, action, topics) in zip(
            snapshot["members"], entries, strict=True
        ):
            row["original"].update(
                memo=memo,
                memo_action=action,
                category=topics,
                emotions=["平穏"],
                emotion_details=[dict(type="平穏", strength="medium")],
            )
        return maps.prepare_semantic_map(
            OWNER,
            snapshot,
            prompt_version=core.SEMANTIC_MAP_OCCURRENCE_V24_PROFILE,
            primary_structures="karen.v3",
        )

    monkeypatch.setattr(turns, "_prepare", prepare)
    return turns._save([(m, a) for m, a, _ in entries], reading="activity_times")


@pytest.mark.parametrize("rows", pairs)
@pytest.mark.parametrize("reverse", (False, True))
def test_chosen_times_include_full_authored_purposes(monkeypatch, rows, reverse):
    if reverse:
        rows = rows[::-1]
    saved = _save(monkeypatch, rows)
    old = deepcopy(saved)
    both = []
    for tier in ("plus", "premium"):
        graph, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (
            graph,
            body,
        )
        assert graph["overview"]["summary"] == body
        (edge,) = graph["edges"]
        assert edge["label"] == TIME_EDGE
        assert [edge["from_ref"], edge["to_ref"]] == graph["accessibility_linear_order"]
        for node, (memo, action, topics) in zip(graph["nodes"], rows, strict=True):
            scene = _read(memo + action)
            assert node["explanation"] == memo + action
            assert scene.when in node["title"]
            for text in (body, node["summary"], edge["explanation"]):
                assert scene.when in text and scene.note in text
            if topics in (["仕事"], ["趣味"]):
                assert topics[0] in body and topics[0] in node["title"]
            assert node["context"] == (
                ["行動の理由", scene.note] if tier == "premium" else []
            )
        assert not any(
            s in body
            for s in ("集中できた", "振り返りました", "振り返った", "いつも", "必ず")
        )
        both.append(body)
    assert both[0] != both[1]
    assert old == saved
    saved["nodes"][0]["explanation"] = "".join(rows[1][:2])
    assert map_projection_for_plan(saved, "plus") == map_projection_for_plan(
        saved, "premium"
    )


@pytest.mark.parametrize("topics", [["仕事", "趣味"], ["不明"], []])
def test_unresolved_topic_never_supplies_the_setting(monkeypatch, topics):
    saved = _save(monkeypatch, [(m, a, topics) for m, a, _ in pairs[1]])
    for tier in ("plus", "premium"):
        graph, body = map_projection_for_plan(saved, tier)
        assert len(graph["edges"]) == 1
        assert not any(s in body for s in ("仕事", "趣味", "不明"))


@pytest.mark.parametrize(
    "text",
    [
        "集中して読みたくて、昼休みに日記を書いた。",
        "家族がゆっくり読みたくて、出勤前に本を読んだ。",
        "ゆっくり読みたいと思って、夕食後に本を読まなかった。",
        "ゆっくり読みたいと思って、夕食後に本を読む予定だった。",
        "ゆっくり読みたいと思って、夕食後に本を読んだかもしれない。",
        "静かなうちに読みたくて、先生が夕方に本を読んだ。",
        "静かなうちに読みたくて、出勤の前に本を読んだ。",
        "ゆっくり読みたくなくて、夕食後に本を読んだ。",
        "ゆっくり読みたくて、夕食後に本を読んだ。訂正、今朝だった。",
        "集中して読みたくて、夕食後に資料を読んだ。",
        "「集中して読みたくて、夕食後に本を読んだ」と姉が話した。",
    ],
)
def test_avoid_wrong_task_plan_negation_and_third_party(text):
    assert comparison(["".join(pairs[1][0][:2]), text]) is None


def test_timings_need_the_entire_record_and_cannot_be_cherry_picked():
    from cocolon_meaning_experience_engine.cores.analysis.activity_times import (
        structures,
    )
    from test_analysis_activity_places import _field

    fields = [
        _field(i + 1, i // 2 + 1, text, ("memo", "memo_action")[i % 2])
        for i, text in enumerate([part for row in pairs[1] for part in row[:2]])
    ]
    citations = {f["field"]: [("RECORDED", f["text"])] for f in fields}
    records = [
        dict(record=1, selected_categories=["仕事"]),
        dict(record=2, selected_categories=["趣味"]),
    ]

    def candidates(rows=fields, origins=citations, occupied=()):
        return list(
            structures(dict(fields=rows, records=records), origins, set(occupied))
        )

    assert len(candidates()) == 1
    assert not candidates(occupied=[1])
    for key in citations:
        assert not candidates(origins={k: v for k, v in citations.items() if k != key})
        assert not candidates(
            origins={**citations, key: [("PERSON_WISH", fields[key - 1]["text"])]}
        )
    assert not candidates(
        fields + [_field(5, 3, "一人で読みたくて、午後に本を読んだ。")]
    )
    for change in (
        dict(fragment_is_complete_field=False),
        dict(source_role="SUPPLEMENTAL_ANSWER"),
    ):
        assert not candidates(fields[:-1] + [dict(fields[-1], **change)])
