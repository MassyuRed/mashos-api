"""A return to the same setting must keep the author's own reason."""

import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_places import read
from test_analysis_place_purposes import _save

_ROWS = [
    [
        (
            "図書館で英語を勉強した。友人は「家の方が好き」と言った。私が図書館を選んだのは、家では集中できないから。",
            "",
            ["学習"],
        ),
        (
            "家で英語を勉強した。家を選んだのは、声に出して覚えたかったから。",
            "",
            ["学習"],
        ),
    ],
    [
        (
            "カフェで原稿を書いた。友人は「家で書いた」と言った。私がカフェで原稿を書いたのは、家だとついスマホを見てしまうからです。",
            "",
            ["趣味"],
        ),
        ("書斎で原稿を書いた。一人で集中したかったから。", "", ["仕事"]),
    ],
    [
        (
            "会議室で資料を読んだ。別の会議は午後からだった。会議室にしたのは、周りの声が気になったから。",
            "",
            ["仕事"],
        ),
        ("図書館で資料を読んだ。静かな場所で集中したかったから。", "", ["学習"]),
    ],
    [
        ("家ではなかなか集中できなくて、図書館で勉強した。", "", ["学習"]),
        ("声に出して覚えたくて、自宅で勉強した。", "", ["学習"]),
    ],
    [
        ("自宅で本を読みました。時間を気にせず読みたかったからです。", "", ["趣味"]),
        ("集中して読みたかったので、図書館で本を読みました。", "", ["学習"]),
    ],
    [
        (
            "昼休みは一人でゆっくり食べたかったので、公園でお弁当を食べた。",
            "",
            ["仕事"],
        ),
        ("同僚と話しながら食べたかったので、休憩室でお弁当を食べた。", "", ["仕事"]),
    ],
]


@pytest.mark.parametrize("rows", _ROWS)
@pytest.mark.parametrize("reverse", [False, True])
def test_a_named_place_keeps_the_correct_reason_after_a_digression(
    monkeypatch, rows, reverse
):
    if reverse:
        rows = rows[::-1]
    source = _save(monkeypatch, rows)
    readings = []
    for tier in ("plus", "premium"):
        graph, body = map_projection_for_plan(json.loads(json.dumps(source)), tier)
        assert graph["overview"]["summary"] == body
        assert len(graph["edges"]) == 1
        for node, (memo, _, _) in zip(graph["nodes"], rows, strict=True):
            scene = read(memo)
            assert node["explanation"] == memo
            assert scene.place in node["title"]
            assert scene.reason in node["summary"]
            assert scene.reason in body and scene.place in body
            assert node["context"] == (
                ["選んだ理由", scene.reason] if tier == "premium" else []
            )
        for visible in (body, graph["edges"][0]["explanation"]):
            assert all(
                x not in visible
                for x in (
                    "家の方が好き",
                    "家で書いた",
                    "別の会議",
                    "集中できました",
                    "覚えられました",
                )
            )
        readings.append(body)
    assert readings[0] != readings[1]


@pytest.mark.parametrize(
    "change", ["私が書斎", "妹が図書館", "自分が図書館", "図書館", "私が図書室"]
)
def test_after_a_quote_require_an_explicit_return_to_ones_own_action(change):
    assert read(_ROWS[0][0][0].replace("私が図書館", change)) is None


@pytest.mark.parametrize(
    "text",
    [
        "友人が図書館で本を読んだ。私が図書館を選んだのは、一人で読みたかったから。",
        "図書館で本を読んだ。訂正、読まなかった。私が図書館を選んだのは、一人で読みたかったから。",
        "図書館で本を読んだ。家で本を読んだ。私が図書館を選んだのは、一人で読みたかったから。",
        "家ではなかなか集中できなくて、自宅で勉強した。",
        "家ではなかなか集中できなくて、同僚が職場で仕事をした。",
        "昼休みは一人でゆっくり食べたかったので、公園で本を読んだ。",
        "集中して読みたかったので、姉が図書館で本を読みました。",
        "会議室で資料を読んだ。次の会議は午後からだった。会議室で本を読んだのは、一人で読みたかったから。",
    ],
)
def test_a_missing_or_changed_link_cannot_supply_the_reason(text):
    assert read(text) is None


def test_only_a_separate_reported_remark_can_remain_unverified():
    from cocolon_meaning_experience_engine.cores.analysis.activity_places import (
        _quoted_explanation,
    )

    text = _ROWS[1][0][0]
    first, aside, last = [
        sentence + "。" for sentence in text.removesuffix("。").split("。")
    ]
    field = dict(field=1, text=text)
    root = dict(field=1, quote=aside + last)
    citations = {
        1: [(None, first), (None, aside + last), ("PERSON_JUDGMENT", aside + last)]
    }
    action = dict(
        source_mode="RECORDED",
        evidence=[dict(field=1, quote=first), root],
        unknowns=[dict(source_field=1, source_quote=aside)],
    )
    reason = dict(source_mode="PERSON_JUDGMENT", evidence=[root], unknowns=[])
    node = dict(
        node_kind="CHOICE_OUTPUT",
        perspective="SELF",
        title=first,
        units=[action, reason],
    )
    assert _quoted_explanation([field], citations, [node])
    assert not _quoted_explanation(
        [field], citations, [dict(node, perspective="OTHER")]
    )
    assert not _quoted_explanation([field], citations, [dict(node, units=[action])])
    for unknown in (first, last, aside + last):
        action["unknowns"][0]["source_quote"] = unknown
        assert not _quoted_explanation([field], citations, [node])
