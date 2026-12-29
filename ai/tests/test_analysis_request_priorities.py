"""Compare each reply with its own stated purpose, role and setting."""

import json

import pytest

from analysis_cumulative_service import map_projection_for_plan
from cocolon_meaning_experience_engine.cores.analysis import (
    acceptance_reasons as motives,
)
import test_analysis_consultation_turns as turns
from test_analysis_named_contacts import OWNER, core, maps, source_snapshot

_ROWS = [
    [
        (
            "上司から休日出勤を頼まれた。後輩が休めるように、私は引き受けた。",
            "",
            ["仕事"],
        ),
        (
            "上司から休日出勤を頼まれた。自分の担当だったので、私は引き受けた。",
            "",
            ["仕事"],
        ),
    ],
    [
        (
            "同僚から資料の確認を頼まれた。自分の担当だったので引き受けた。",
            "",
            ["仕事"],
        ),
        (
            "同僚から資料の確認を頼まれた。自分の担当ではなかったので断った。",
            "",
            ["仕事"],
        ),
    ],
    [
        (
            "先輩から司会を頼まれた。自分の経験を積みたかったので引き受けた。",
            "",
            ["仕事"],
        ),
        (
            "先輩から司会を頼まれた。後輩に経験を積んでほしかったので断った。",
            "",
            ["趣味"],
        ),
    ],
    [
        (
            "私は同僚から受付と片付けを頼まれた。受付は自分の担当だったので引き受けた。片付けは予定があったので断った。",
            "",
            ["仕事"],
        ),
        (
            "私は同僚から受付と片付けを頼まれた。受付は予定があったので断った。片付けは自分の担当だったので引き受けた。",
            "",
            ["仕事"],
        ),
    ],
    [
        ("私は後輩が休めるように休日出勤を引き受けた。", "", ["仕事"]),
        ("私は後輩が経験を積めるように司会を断った。", "", ["仕事"]),
    ],
    [
        (
            "店長から休日出勤を頼まれた。子どもと過ごす時間を大切にしたかったから断った。",
            "",
            ["仕事"],
        ),
        (
            "店長から休日出勤を頼まれた。生活費を稼ぎたかったので引き受けた。",
            "",
            ["仕事"],
        ),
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
    return turns._save(
        [(m, a) for m, a, _ in entries],
        reading="paired_requests" if "受付" in entries[0][0] else "acceptance_reasons",
    )


@pytest.mark.parametrize("rows", _ROWS)
@pytest.mark.parametrize("reverse", [False, True])
def test_request_context_preserved_in_both_plans(monkeypatch, rows, reverse):
    if reverse:
        rows = rows[::-1]
    saved = _save(monkeypatch, rows)
    readings = []
    for tier in ("plus", "premium"):
        graph, body = map_projection_for_plan(json.loads(json.dumps(saved)), tier)
        assert graph["overview"]["summary"] == body
        assert len(graph["edges"]) == 1
        for node, (memo, _, cats) in zip(graph["nodes"], rows, strict=True):
            assert node["explanation"] == memo
            if "受付" in memo:
                assert "受付" in node["title"] and "片付け" in node["title"]
            else:
                reading = motives._situated(memo)
                assert reading.reason in node["summary"]
                assert reading.target in node["title"]
                assert reading.reason in body
                if tier == "premium":
                    assert node["context"][1] == reading.reason
                if "司会" in memo and "経験を積んで" in memo:
                    assert cats[0] in node["title"] and cats[0] in body
        readings.append(body)
    assert readings[0] != readings[1]


@pytest.mark.parametrize(
    "part",
    [
        "妹は引き受けた",
        "引き受けられなかった",
        "引き受けたと聞いた",
        "断ることにしたい",
        "相談を引き受けた",
    ],
)
def test_no_assumed_decision_or_change_of_speaker(part):
    assert not motives._situated(_ROWS[1][0][0].replace("引き受けた", part))
