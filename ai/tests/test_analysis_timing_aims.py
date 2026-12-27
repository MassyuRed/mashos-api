"""Keep a stated aim separate from the result or a competing activity."""

import json
from copy import deepcopy

import pytest
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_times import (
    TIME_EDGE,
    _read,
    comparison,
    structures,
)
from test_analysis_activity_places import _field
from test_analysis_timing_purposes import _save

PAIRS = [
    [
        ("気分転換をしたくて、", "昼休みに散歩しました。", ["健康"]),
        ("運動不足を解消したくて、", "夕食後に散歩しました。", ["健康"]),
    ],
    [
        ("会議に備えたくて、", "出勤前に資料を読みました。", ["仕事"]),
        ("理解を深めたくて、", "寝る前に資料を読みました。", ["学習"]),
    ],
    [
        ("家族を起こしたくなくて、", "午後にピアノを弾きました。", ["趣味"]),
        ("発表会に備えたくて、", "午前中にピアノを弾きました。", ["趣味"]),
    ],
    [
        ("暑さを避けたくて、", "早朝に散歩しました。", ["健康"]),
        ("夕焼けを見たくて、", "夕方に散歩しました。", ["趣味"]),
    ],
]


@pytest.mark.parametrize("rows", PAIRS)
@pytest.mark.parametrize("reverse", [False, True])
def test_changing_aim_explains_the_difference_in_when(monkeypatch, rows, reverse):
    rows = rows[::-1] if reverse else rows
    saved = _save(monkeypatch, rows)
    copy = deepcopy(saved)
    rendered = []
    for tier in ("plus", "premium"):
        graph, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (
            graph,
            body,
        )
        (edge,) = graph["edges"]
        assert edge["label"] == TIME_EDGE
        assert [edge["from_ref"], edge["to_ref"]] == graph["accessibility_linear_order"]
        assert graph["overview"]["summary"] == body
        rendered.append(body)
        for node, (memo, action, categories) in zip(graph["nodes"], rows, strict=True):
            scene = _read(memo + action)
            assert scene.when in node["title"] and node["explanation"] == memo + action
            assert node["context"] == (
                ["行動の理由", scene.note] if tier == "premium" else []
            )
            for line in (body, node["summary"], edge["explanation"]):
                assert scene.note in line and scene.when in line
            if "資料" in action:
                assert categories[0] in node["title"]
                assert ("仕事" if categories == ["仕事"] else "勉強") in body
        assert not any(
            s in body
            for s in (
                "気分転換できた",
                "理解が深まった",
                "運動不足が解消",
                "いつも",
                "家族を起こしたかった",
            )
        )
    assert rendered[0] != rendered[1]
    assert saved == copy
    saved["nodes"][0]["explanation"] = "".join(rows[1][:2])
    assert map_projection_for_plan(saved, "plus") == map_projection_for_plan(
        saved, "premium"
    )


@pytest.mark.parametrize(
    "memo, action, purpose",
    [
        ("会議に備えたかったので、", "朝に資料を読みました。", "会議に備えたかった"),
        ("理解を深めたかったから、", "夜に資料を読んだ。", "理解を深めたかった"),
        (
            "赤ちゃんを起こしたくないと思って、",
            "夕方にギターを弾きました。",
            "赤ちゃんを起こしたくなかった",
        ),
        (
            "気持ちを切り替えたいと考えて、",
            "夕食後にストレッチをした。",
            "気持ちを切り替えたかった",
        ),
    ],
)
def test_complete_motive_bound_to_activity(memo, action, purpose):
    assert _read(memo + action).note == purpose


@pytest.mark.parametrize(
    "text",
    [
        "会議に備えたくて、朝に漫画を読んだ。",
        "家族を起こしたくなくて、昼に資料を読んだ。",
        "運動不足を解消したくて、昼休みに買い物をした。",
        "気分転換をしたくて、家族が昼休みに散歩した。",
        "気分転換をしたくて、昼休みに散歩しなかった。",
        "気分転換をしたくて、昼休みに散歩する予定だった。",
        "家族を起こしたくて、午後にピアノを弾いた。",
        "家族を起こしたくなくて、午後にピアノを弾いたかもしれない。",
        "運動不足を解消したくなくて、夕食後に散歩した。",
        "気分転換をしたくて、夜に筋トレをしようと思った。",
        "暑さを避けたくて、昼休みに勉強した。",
        "理解を深めたくて、寝る前に資料を読んだと友人が言った。",
    ],
)
def test_does_not_ascribe_a_wish_to_an_unconfirmed_activity(text):
    assert not _read(text)


def test_two_out_of_three_are_not_a_complete_contrast():
    fields = [
        _field(i + 1, i // 2 + 1, text, ("memo", "memo_action")[i % 2])
        for i, text in enumerate([part for row in PAIRS[0] for part in row[:2]])
    ]
    roots = {f["field"]: [("RECORDED", f["text"])] for f in fields}
    assert len(list(structures({"fields": fields}, roots, set()))) == 1
    assert not list(structures({"fields": fields}, roots, {1}))
    third = _field(5, 3, "朝日を浴びたくて、早朝に散歩しました。")
    assert not list(structures({"fields": fields + [third]}, roots, set()))
    assert not comparison(["".join(row[:2]) for row in PAIRS[0]] + [third["text"]])
