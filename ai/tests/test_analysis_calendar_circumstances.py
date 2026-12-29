"""Read a scheduling reason without confusing it with the action's time."""

import json
from copy import deepcopy

import pytest
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_times import (
    _read,
    _witnessed_schedule,
    comparison,
    saved_comparison,
)
from test_analysis_timing_purposes import _save


def _group(*rows):
    return [(r[0], r[1], [r[2]]) for r in rows]


_CASES = [
    _group(
        ("平日は、夕方に仕事があったので、", "朝に散歩した。", "健康"),
        ("休日は、午前中に用事があったので、", "夕方に散歩しました。", "健康"),
    ),
    _group(
        ("出勤する日は、朝は時間がなかったので、夜に洗濯した。", "", "生活"),
        ("在宅勤務の日は、昼休みに余裕があったので、昼休みに洗濯をした。", "", "生活"),
        ("休みの日は、家族を起こしたくなくて、午後に洗濯した。", "", "生活"),
    ),
    _group(
        ("平日は、夜に授業があったから、", "昼休みに復習した。", "学習"),
        ("週末は、朝が静かだったので、", "朝に復習をした。", "学習"),
    ),
    _group(
        ("夏は、夜も暑かったので、朝に散歩した。", "", "健康"),
        ("冬は、夕方には暗くなっていたので、昼休みに散歩した。", "", "健康"),
    ),
    _group(
        ("朝に会議があったので、", "夜に資料を読みました。", "仕事"),
        ("夜に授業があったので、", "朝に資料を読みました。", "学習"),
    ),
    _group(
        ("平日は、夕方に余裕があったので、夕方に夕食を作った。", "", "生活"),
        ("休日は、家族と一緒に食べたくて、夕方に夕食を作った。", "", "生活"),
    ),
]


@pytest.mark.parametrize("rows", _CASES)
@pytest.mark.parametrize("reverse", [False, True])
def test_when_a_time_and_another_obligation_share_a_sentence(
    rows, reverse, monkeypatch
):
    if reverse:
        rows = rows[::-1]
    saved = _save(monkeypatch, rows)
    before = deepcopy(saved)
    readings = []
    for tier in ("plus", "premium"):
        graph, body = map_projection_for_plan(saved, tier)
        assert graph["overview"]["summary"] == body
        assert (graph, body) == map_projection_for_plan(
            json.loads(json.dumps(saved)), tier
        )
        assert len(graph["edges"]) == len(rows) - 1
        assert not any(
            x in body
            for x in (
                "記録しています",
                "書いた場面",
                "記録されています",
                "いつも",
                "必ず",
                "起こしたかった",
                "一緒に食べました",
                "仕事のため",
                "授業のため",
            )
        )
        readings.append(body)
        for i, (node, (memo, action, topics)) in enumerate(
            zip(graph["nodes"], rows, strict=True)
        ):
            assert node["explanation"] == memo + action
            scene = _read(memo + action)
            assert scene.when in node["title"] and scene.day in node["title"]
            assert topics[0] in node["title"]
            assert node["context"] == (
                ["行動の理由", scene.note] if tier == "premium" else []
            )
            for phrase in (scene.day, scene.when):
                assert phrase in body and phrase in node["summary"]
            for j, link in enumerate(graph["edges"]):
                if scene.day:
                    assert (scene.day in link["explanation"]) == (j <= i <= j + 1)
        if rows[0][2] != rows[-1][2]:
            assert "仕事" in body and "勉強" in body
    assert readings[0] != readings[1] and saved == before
    saved["nodes"][0]["explanation"] = saved["nodes"][1]["explanation"]
    assert map_projection_for_plan(saved, "premium") == map_projection_for_plan(
        saved, "plus"
    )


def test_previous_pair_without_categories_can_be_read_in_its_own_words():
    explanations = [a + b for a, b, c in _CASES[4]]
    prior = comparison(explanations)
    assert saved_comparison(explanations, prior["labels"]) == prior
    current = comparison(explanations, ("仕事", "学習"))
    assert (
        current != prior
        and saved_comparison(explanations, current["labels"]) == current
    )
    assert "仕事" not in prior["description"] and "勉強" not in prior["description"]
    assert "仕事" in current["description"] and "勉強" in current["description"]


@pytest.mark.parametrize(
    "second",
    [
        "休日は、午前中に用事があった。夕方に散歩した。",
        "休日は、午前中に用事があったので、姉が夕方に散歩した。",
        "休日は、午前中に用事があったので、夕方に散歩するつもりだった。",
        "休日は、午前中に用事があったので、夕方に散歩しなかった。",
        "休日は、午前中に用事があったので、夕方に散歩した。いや、夜だった。",
        "休日は、午前中に用事があったので、夕方に買い物した。",
        "休日は、午前中に用事があったので、夕方に散歩したらしい。",
        "平日は、午前中に用事があったので、夕方に散歩した。",
        "休日は、午前中に復習したくて、夕方に散歩した。",
        "午前中に用事があったので、夕方に散歩した。",
    ],
)
def test_reject_incomplete_or_ambiguous_choice(second):
    assert not comparison(
        ["平日は、夕方に仕事があったので、朝に散歩した。", second], ("健康", "健康")
    )


def test_the_second_assessment_never_supplies_a_missing_original_action():
    m, a, _t = _CASES[2][0]
    fields = [{"field": 1, "text": m}, {"field": 2, "text": a}]
    roots = [{"field": 1, "quote": m}, {"field": 2, "quote": a}]
    origins = {1: [("RECORDED", m), ("PERSON_JUDGMENT", m)], 2: [("RECORDED", a)]}
    pair = {"source_mode": "RECORDED", "evidence": roots, "unknowns": []}
    judgement = {
        "source_mode": "PERSON_JUDGMENT",
        "evidence": roots[:1],
        "unknowns": [],
    }
    node = {
        "perspective": "SELF",
        "node_kind": "CHOICE_OUTPUT",
        "units": [pair, judgement],
    }
    assert _witnessed_schedule(fields, origins, [node], m + a)
    for change in (
        {"units": [judgement]},
        {"perspective": "OTHER"},
        {"units": [pair, dict(judgement, unknowns=["reason"])]},
        {"units": [dict(pair, evidence=roots[1:]), judgement]},
    ):
        assert not _witnessed_schedule(fields, origins, [dict(node, **change)], m + a)
    assert not _witnessed_schedule(
        fields, {**origins, 2: [("PERSON_JUDGMENT", a)]}, [node], m + a
    )


def test_read_the_actual_schedule_without_repeating_the_same_clock():
    for index, shown in (
        (
            0,
            "平日は夕方に仕事があり、休日は午前中に用事がありました。その予定に合わせて、平日は朝に、休日は夕方に散歩しました。",
        ),
        (2, "週末は静かな朝を選んで復習をしました。"),
        (
            4,
            "仕事では朝に会議があり、勉強では夜に授業がありました。その予定に合わせて、仕事では夜に、勉強では朝に資料を読みました。",
        ),
        (
            5,
            "夕食を作ったのはどちらも夕方でした。平日は余裕があったからで、休日は家族と一緒に食べたかったからです。",
        ),
    ):
        rows = _CASES[index]
        texts = [a + b for a, b, _ in rows]
        result = comparison(texts, [t[0] for m, a, t in rows])
        assert shown in result["detail"]
