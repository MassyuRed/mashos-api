"""The same room can be helpful for one purpose and distracting for another."""

from copy import deepcopy
import json

import pytest
from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import activity_places as places
from test_analysis_place_purposes import _save


def group(*rows):
    return [(r[0], r[1], [r[2]]) for r in rows]


_CASES = [
    group(
        ("家だとついスマホを見てしまうので、", "図書館で勉強した。", "学習"),
        ("声に出して覚えたかったので、", "家で勉強した。", "学習"),
    ),
    group(
        ("周りの話し声が気になったので、会議室で資料を読んだ。", "", "仕事"),
        ("家だと集中できないので、図書館で資料を読みました。", "", "学習"),
    ),
    group(
        ("仕事のメールが気になってしまうので、カフェで作業した。", "", "趣味"),
        ("大きい画面で確認したかったので、家で作業した。", "", "仕事"),
    ),
    group(
        ("家だとついテレビを見てしまうので、図書館で英語を勉強した。", "", "学習"),
        ("発音を練習したくて、家で英語を勉強した。", "", "学習"),
        ("友達と問題を出し合いたくて、カフェで英語を勉強した。", "", "学習"),
    ),
    group(
        ("声に出して読みたかったので、家で本を読んだ。", "", "学習"),
        ("時間を気にせずに読みたかったので、家で本を読んだ。", "", "趣味"),
    ),
    group(
        ("家では子どもが寝ていたので、練習室でギターを弾いた。", "", "趣味"),
        ("録音しながら練習したかったので、自分の部屋でギターを弾いた。", "", "趣味"),
    ),
]


@pytest.mark.parametrize("rows", _CASES)
@pytest.mark.parametrize("reverse", [False, True])
def test_compare_where_and_why_without_claiming_a_result(monkeypatch, rows, reverse):
    if reverse:
        rows = rows[::-1]
    saved = _save(monkeypatch, rows)
    before = deepcopy(saved)
    texts = []
    for tier in ("plus", "premium"):
        graph, body = map_projection_for_plan(saved, tier)
        assert (graph, body) == map_projection_for_plan(
            json.loads(json.dumps(saved)), tier
        )
        assert graph["overview"]["summary"] == body
        assert len(graph["edges"]) == len(rows) - 1
        texts.append(body)
        for i, (node, (memo, action, topics)) in enumerate(
            zip(graph["nodes"], rows, strict=True)
        ):
            scene = places.read(memo + action)
            assert node["explanation"] == memo + action
            assert scene.reason in node["summary"] and scene.place in node["title"]
            assert scene.reason in body and scene.place in body
            assert node["context"] == (
                ["選んだ理由", scene.reason] if tier == "premium" else []
            )
            for j, link in enumerate(graph["edges"]):
                assert (scene.reason in link["explanation"]) == (j <= i <= j + 1)
        assert not any(
            w in body
            for w in (
                "学習で勉強",
                "勉強で勉強",
                "推測",
                "記録され",
                "理由を書いて",
                "よく集中でき",
                "覚えました",
                "いつも",
                "必ず",
            )
        )
        if rows[0][2] != rows[-1][2]:
            for _, _, (topic,) in rows:
                assert ("勉強" if topic == "学習" else topic) in body
    assert texts[0] != texts[1] and saved == before
    saved["nodes"][0]["explanation"] = saved["nodes"][1]["explanation"]
    assert map_projection_for_plan(saved, "premium") == map_projection_for_plan(
        saved, "plus"
    )


@pytest.mark.parametrize(
    "text",
    [
        "家だとついテレビを見てしまうので、妹が図書館で勉強した。",
        "家だとついテレビを見てしまうので、図書館で勉強するつもりだった。",
        "家だとついテレビを見てしまうので、図書館で勉強しなかった。",
        "家だとついスマホを見てしまうので、自宅で勉強した。",
        "家でスマホを見ていた。図書館で勉強した。",
        "発音を練習したくて、家でギターを弾いた。",
        "声に出して覚えたくて、家で夕食を食べた。",
        "大きい画面で確認したかったので、家でお弁当を食べた。",
        "録音しながら練習したくて、家で本を読んだ。",
    ],
)
def test_never_move_a_goal_or_an_action_to_another_person_or_task(text):
    assert not places.read(text)
