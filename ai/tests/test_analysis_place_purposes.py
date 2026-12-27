"""Keep the writer's purpose, activity, setting and place together."""

from copy import deepcopy
import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis.activity_places import (
    PLACE_EDGE,
    comparison,
    read,
    saved_comparison,
)
import test_analysis_consultation_turns as turns
from test_analysis_named_contacts import OWNER, core, maps, source_snapshot

PAIRS = [
    [
        ("一人で集中したくて、", "自宅で原稿を書きました。", ["趣味"]),
        ("同僚と相談しながら進めたくて、", "職場で原稿を書きました。", ["仕事"]),
    ],
    [
        (
            "友人と確認しながら勉強したいと思って、",
            "図書館で英語を勉強しました。",
            ["学習"],
        ),
        ("静かな場所で集中したくて、", "自習室で英語を勉強しました。", ["学習"]),
    ],
    [
        ("一人で集中したかったので、", "自宅で作業をしました。", ["趣味"]),
        ("後輩と確認しながら進めたかったので、", "会議室で作業をしました。", ["仕事"]),
    ],
    [
        ("家族に迷惑をかけたくなくて、", "スタジオでギターを弾きました。", ["趣味"]),
        ("一人で練習したくて、", "練習室でギターを弾きました。", ["趣味"]),
    ],
    [
        (
            "同僚と話し合いながら書きたくて、",
            "図書館でレポートを書きました。",
            ["仕事"],
        ),
        ("一人で集中したくて、", "図書館でレポートを書きました。", ["学習"]),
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
    return turns._save([(m, a) for m, a, _ in entries], reading="activity_places")


@pytest.mark.parametrize("entries", PAIRS)
@pytest.mark.parametrize("reverse", (False, True))
def test_each_place_keeps_its_purpose_and_setting(monkeypatch, entries, reverse):
    if reverse:
        entries = entries[::-1]
    saved = _save(monkeypatch, entries)
    original = deepcopy(saved)
    wording = []
    for tier in ("plus", "premium"):
        graph, body = map_projection_for_plan(saved, tier)
        assert map_projection_for_plan(json.loads(json.dumps(saved)), tier) == (
            graph,
            body,
        )
        assert graph["overview"]["summary"] == body
        (edge,) = graph["edges"]
        assert edge["label"] == PLACE_EDGE
        for node, (memo, action, topics) in zip(graph["nodes"], entries, strict=True):
            scene = read(memo + action)
            assert node["explanation"] == memo + action
            assert scene.place in node["title"]
            if scene.plain == "作業をした":
                for visible in (body, node["title"], node["summary"], edge["explanation"]):
                    assert scene.place + "でした" not in visible
                    assert scene.place + "でしました" not in visible
            assert node["context"] == (
                ["選んだ理由", scene.reason] if tier == "premium" else []
            )
            for text in (node["summary"], body, edge["explanation"]):
                assert scene.reason in text and scene.place in text
            if topics != ["学習"] or "勉強した" not in scene.plain:
                assert topics[0] in body and topics[0] in node["title"]
        assert all(
            x not in body
            for x in ("集中できた", "相談したので", "話し合いました", "誰かが")
        )
        wording.append(body)
    assert wording[0] != wording[1]
    assert saved == original
    saved["nodes"][0]["explanation"] = "".join(entries[1][:2])
    assert map_projection_for_plan(saved, "plus") == map_projection_for_plan(
        saved, "premium"
    )


@pytest.mark.parametrize("topics", [["仕事", "趣味"], [], ["不明"]])
def test_unresolved_setting_does_not_choose_a_topic(monkeypatch, topics):
    entries = [(m, a, topics) for m, a, _ in PAIRS[0]]
    saved = _save(monkeypatch, entries)
    for tier in ("plus", "premium"):
        graph, body = map_projection_for_plan(saved, tier)
        assert len(graph["edges"]) == 1
        assert all(x not in body for x in ("仕事", "趣味", "不明"))


@pytest.mark.parametrize(
    "text",
    [
        "友人が一人で集中したくて、自宅で原稿を書いた。",
        "一人で集中したくて、姉が自宅で原稿を書いた。",
        "一人で集中したくて、自宅で原稿を書かなかった。",
        "一人で集中したくて、自宅で原稿を書こうと思った。",
        "一人で集中したくて、自宅で原稿を書いたそうだ。",
        "一人で集中したくて、自宅で原稿を書いた。訂正、書かなかった。",
        "一人で集中したい。自宅で原稿を書いた。",
        "「一人で集中したくて、自宅で原稿を書いた」と言われた。",
        "一人で練習したくて、自宅でお弁当を食べた。",
        "一人で食べたくて、自宅で原稿を書いた。",
        "一人で本を読みたくて、図書館で新聞を読んだ。",
    ],
)
def test_never_supply_an_actor_cause_or_completion(text):
    assert read(text) is None


def test_old_labels_reconstruct_the_original_comparison():
    lines = [m + a for m, a, _ in PAIRS[2]]
    pair = comparison(lines)
    assert saved_comparison(lines, pair["labels"]) == pair


@pytest.mark.parametrize(
    "change",
    ["both", "no-action", "other", "unknown", "split", "no-recorded", "partial"],
)
def test_duplicate_wish_requires_a_complete_recorded_pair_and_same_node(change):
    from cocolon_meaning_experience_engine.cores.analysis.activity_places import (
        structures,
    )
    from test_analysis_activity_places import _field

    fields = [
        _field(i + 1, i // 2 + 1, text, path)
        for i, (path, text) in enumerate(
            (path, value)
            for row in PAIRS[3]
            for path, value in zip(("memo", "memo_action"), row[:2], strict=True)
        )
    ]
    quote = [dict(field=f["field"], quote=f["text"]) for f in fields]
    recorded = dict(evidence=[quote[1], quote[0]], source_mode="RECORDED", unknowns=[])
    wish = dict(evidence=quote[:1], source_mode="PERSON_WISH", unknowns=[])
    nodes = [dict(perspective="SELF", units=[recorded, wish])]
    origins = {f["field"]: [("RECORDED", f["text"])] for f in fields}
    origins[1].append(("PERSON_WISH", fields[0]["text"]))
    if change == "no-action":
        origins.pop(2)
    elif change == "other":
        nodes[0]["perspective"] = "OTHER"
    elif change == "unknown":
        wish["unknowns"].append({"source_field": 1})
    elif change == "split":
        nodes[0]["units"].pop()
        nodes.append(dict(perspective="SELF", units=[wish]))
    elif change == "no-recorded":
        origins[1].pop(0)
    elif change == "partial":
        recorded["evidence"] = [quote[1]]
    records = [dict(record=i, selected_categories=["趣味"]) for i in (1, 2)]
    results = list(
        structures(dict(fields=fields, records=records), origins, set(), nodes=nodes)
    )
    assert bool(results) == (change == "both")
    if results:
        assert results[0]["connection"] == ("CONTEXT_CONTRAST", PLACE_EDGE)
        assert "家族に迷惑をかけたくなかった" in results[0]["visible"]["description"]
