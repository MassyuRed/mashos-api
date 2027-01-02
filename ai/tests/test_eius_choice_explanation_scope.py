"""Both directions of a causal statement, its actor, and later withdrawal."""
from hashlib import sha256
from unittest.mock import AsyncMock
from uuid import uuid4

import emlis_current_map_explanations as projection
import emlis_interpretation_updates as updates
import pytest
from emlis_watashi_map_context import _current_choice
from test_eius_observation import client_case as client_case  # noqa: PLC0414
from test_eius_observation import install_eius, run
from test_eius_observation import natural_case as natural_case  # noqa: PLC0414
from test_eius_observation import qdb as qdb  # noqa: PLC0414

SOURCE = {"current": {"memo": "時間がないので、私は係を断りました。"}, "interpretation_corrections": [{}]}


@pytest.mark.parametrize("phrase,reason", [
    ("練習の時間を守りたかったので、私は係を断りました。", "練習の時間を守りたかった"),
    ("自分で決めたいと思ったから、係を断った。", "自分で決めたいと思った"),
    ("私は、当番と予定が重なったので係を断りました。", "当番と予定が重なった"),
    ("私は別の仕事が入っていたから、係を断りました。", "別の仕事が入っていた"),
    ("係を断ったのは、予定が重なったからなんです。", "予定が重なった"),
    ("係を断ったのは、私が休みたかったからです。", "休みたかった"),
    ("係を断ったのは、上司が休みたかったからです。", None),
    ("花子が休みたかったので、係を断った。", None),
    ("部長は休みたかったので、係を断りました。", None),
    ("太郎は休みたかったので、係を断りました。", None),
    ("重たかったので、係を断りました。", None),
    ("水が冷たかったので、係を断りました。", None),
    ("予定が重なったので、先輩が係を断りました。", None),
    ("予定が重なったので、係を断りませんでした。", None),
    ("予定が重なったので、係を引き受けた。", None),
    ("予定が重なったので、係を断る予定です。", None),
    ("もし予定が重なったので、係を断った。", None),
    ("予定が重なったので、受付を断った。", None),
    ("予定が重なったので、係を断ったと聞きました。", None),
    ("予定が重なったので、係を断った。やっぱり違います。", None),
    ("予定が重なったからではなく、休みたかったから係を断った。", None),
    ("係を断ったのは、予定が重なったからではありません。", None),
    ("係を断ったのは、予定が重なったからかもしれません。", None),
])
def test_reason_scope(phrase, reason):
    result = projection._reason(_current_choice(SOURCE["current"]), phrase)
    assert result == (("係を断った", reason) if reason else None)


@pytest.mark.parametrize("draft", [
    "時間を作りたくなかったんですね。", "先輩が時間を作りたかったんですね。",
    "時間を作りたかったから、係を引き受けたんですね。", "時間を作りたくて、係を断らなかったんですね。",
    "時間を作りましたね。", "時間を作りたかったのは来年のことなんですね。",
])
def test_a_shared_stem_does_not_prove_a_match(draft):
    note = "時間を作りたかったので、係を断りました。"
    assert projection.receive_choice_purpose(SOURCE, note, draft) == "時間を作りたくて、係を断ったんですね。"


@pytest.mark.parametrize("draft", [
    "息子さんが写真を撮りたかったんですね。",
    "走る姿を撮れて良かったですね。",
    "予定がなかったので、運動会の撮影を引き受けたんですね。",
    "運動会の撮影を引き受けたのは、息子が走るところを撮りたかったからですね。良い写真になりましたね。",
])
def test_revised_scene_preserves_the_authors_wish_without_an_invented_outcome(draft):
    source = dict(SOURCE, current={"memo": "運動会の撮影を引き受けた。"})
    note = "「予定がなかったから」じゃない。私は、息子が走るところを撮りたかったから。"
    assert projection.receive_choice_purpose(source, note, draft) in {
        "息子が走るところを撮りたくて、運動会の撮影を引き受けたんですね。",
        "運動会の撮影を引き受けたのは、息子が走るところを撮りたかったからですね。",
    }


@pytest.fixture(scope="module")
def installed(qdb):
    install_eius(qdb)


@pytest.mark.usefixtures("installed")
@pytest.mark.parametrize("tier", ["plus", "premium"])
def test_disagreement_on_a_previous_explanation_stays_out_of_the_next_observation(client_case, tier):
    request, start, user, parent, _, calls = client_case
    path, body = start(tier)
    original = request(body, path)
    assert original["state"] == "ready"
    count = len(calls)
    note = dict(body, explanation="その解釈は違います。そう決めつけないでください。", idempotency_key="objection")
    saved = request(note, path)
    assert saved["state"] == "needs_detail" and saved["reply_text"] is None
    assert request(note, path) == saved and request()["items"] == [saved, original]
    assert len(calls) == count
    context = run(updates.read_context(user, [parent]))
    assert updates.guards(context) == [[saved["id"], saved["revision"]]]
    assert context[0]["disputed"] and context[0]["explanation"] is None


@pytest.mark.parametrize("tier", ["plus", "premium"])
def test_note_stays_beside_its_choice_in_both_the_text_and_the_diagram(monkeypatch, tier):
    first, second = str(uuid4()), str(uuid4())
    condition = "専用の留め具が店頭受取の対象"
    cases = [condition + "だったので、譜面台を買いました。", condition + "ではなかったので、譜面台を買いませんでした。"]
    titles = [case.replace("、", "、私は") for case in cases]
    public = [{"node_ref": ref, "title": title, "explanation": title} for ref, title in zip(("n1", "n2"), titles)]
    private = [
        dict(node, perspective="SELF", node_kind="CHOICE_OUTPUT", record_refs=[rid], evidence_refs=[
            {"field_path": "memo_action", "scalar_start": 0, "scalar_end": len(node["title"]),
                 "literal_sha256": sha256(node["title"].encode()).hexdigest()}])
        for node, rid in zip(public, (first, second))]
    section = {"scope": "across_records", "node_refs": ["n1", "n2"], "title": "譜面台を買う条件",
                   "description": f"この二つの場面では、{condition}だったかどうかによって、譜面台を買うかが分かれました。"
                   + "".join(cases)}
    line = {"relation_kind": "CONTEXT_CONTRAST", "from_ref": "n1", "to_ref": "n2", "explanation": "".join(cases)}
    graph = {"nodes": public, "edges": [line], "overview": {"primary_structures": [section]}}
    monkeypatch.setattr("analysis_cumulative_service._saved_branch_review", AsyncMock(return_value={"nodes": private}))
    monkeypatch.setattr(projection, "_visible_records", AsyncMock(return_value={
        first: {"memo_action": titles[0]}, second: {"memo_action": titles[1]}}))
    purpose = "家でも立って弾く練習をしたかった"
    obstacle = "他の出費と時期が重なった"
    rows = [{"input_id": first, "disputed": False, "explanation": purpose + "ので、私は譜面台を買いました。"},
            {"input_id": second, "disputed": False, "explanation": obstacle + "から、譜面台を買わなかった。"}]

    def read(before, after):
        monkeypatch.setattr(updates, "read_context", AsyncMock(side_effect=[before, after]))
        return run(projection._with_reasons("owner", "report", graph, tier))

    for entries in (rows, rows[::-1]):
        result = read(entries, entries)
        description = result["overview"]["primary_structures"][0]["description"]
        assert description == result["edges"][0]["explanation"]
        yes, no = description.split("一方、")
        assert purpose in yes and obstacle not in yes and yes.count("譜面台") == 1
        assert obstacle in no and purpose not in no and no.count("譜面台") == 1
        assert [node["explanation"] for node in result["nodes"]] == [yes, no]
    assert read(rows, []) is graph
    assert read(rows[:1], rows[:1])["nodes"][1] == public[1]
    assert read([rows[0], {"input_id": first, "disputed": True}], []) is graph
    assert all(purpose not in str(source) and obstacle not in str(source) for source in (graph, private))
