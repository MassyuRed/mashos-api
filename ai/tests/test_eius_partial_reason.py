"""Test partial corrections from the private reread through later references."""
import json
from hashlib import sha256
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

import emlis_current_map_explanations as projection
import emlis_interpretation_updates as updates
from cocolon_meaning_experience_engine.natural_reply import NaturalReply, _receive_explained_pair
from emlis_watashi_map_context import _current_choice
from test_eius_observation import client_case as client_case  # noqa: PLC0414
from test_eius_observation import install_eius, run
from test_eius_observation import natural_case as natural_case  # noqa: PLC0414
from test_eius_observation import qdb as qdb  # noqa: PLC0414

SOURCE = {"current": {"memo": "別の仕事が入ったので、私は当番を断りました。"}, "interpretation_corrections": [{}]}


@pytest.mark.parametrize("explanation, reason", [
    ("それは違います。当番を断ったのは、家族と過ごしたかったからです。", "家族と過ごしたかった"),
    ("そうは言っていません。\n当番を断ったのは、予定があったからです。", "予定があった"),
    ("当番を断ったのは、予定が重なったからじゃないです。休みたかったからです。", "休みたかった"),
    ("ちょっと違います。当番を断ったのは、休みたかったからではありません。\n家族と過ごしたかったからです。", "家族と過ごしたかった"),
    ("違います。先輩が当番を断ったのは、予定があったからです。", None),
    ("まだ分かりません。当番を断ったのは、家族と過ごしたかったからです。", None),
    ("分かりません。当番を断ったのは、家族と過ごしたかったからです。", None),
    ("当番を断ったのは、別の仕事が入ったからじゃないです。休みたかったからです。", None),
    ("当番を断ったのは、予定が重なったからじゃないです。同僚が休みたかったからです。", None),
    ("当番を断ったのは、予定が重なったからではなく、休みたかったからです。", "休みたかった"),
    ("当番を断ったのは、休みたかったからじゃなくて、予定が重なったからです。", "予定が重なった"),
    ("私が当番を断ったのは、休みたかったからではなくて家族と過ごしたかったからです。", "家族と過ごしたかった"),
    ("当番を断ったのは、別の仕事が入ったからではなく、休みたかったからです。", None),
    ("当番を断ったのは、部長が休みたかったからではなく、予定が重なったからです。", None),
    ("当番を断ったのは、休みたかったからではなく、同僚が断りたかったからです。", None),
    ("当番を断ったのは、予定が重なったからではなく、休みたかったからかもしれません。", None),
    ("当番を断ったのは、休みたかったからではなく、休みたかったからです。", None),
    ("当番を断ったのは、予定が重なったからではなく、休みたかったからです。今は違います。", None),
    ("当番を断ったのは、予定が重なったからではなく、まだわかりません。", None),
    ("当番を断ったのは、予定が重なったからではなく、休みたかったからではなく、帰りたかったからです。", None),
    ("当番を断らなかったのは、予定が重なったからではなく、休みたかったからです。", None),
    ("委員を断ったのは、予定が重なったからではなく、休みたかったからです。", None),
])
def test_explicit_contrast_only_for_the_original_decision(explanation, reason):
    result = projection._reason(_current_choice(SOURCE["current"]), explanation)
    assert result == (("当番を断った", reason) if reason else None)
    if reason is None:
        assert projection.receive_choice_purpose(SOURCE, explanation, "原文") == "原文"


def test_reread_retains_the_new_reason_without_saying_the_wish_came_true():
    text = "当番を断ったのは、予定が重なったからではなく、休みたかったからです。"
    draft = "予定が重なって当番を断ったんですね。ゆっくり休めましたね。"
    assert projection.receive_choice_purpose(SOURCE, text, draft) == "休みたくて、当番を断ったんですね。"


@pytest.mark.parametrize("other_action", ["当番を断った。", "当番を断りました。", "当番を断らなかった。"])
def test_do_not_attach_a_reason_to_two_identical_decisions(monkeypatch, other_action):
    rid = str(uuid4())
    title = SOURCE["current"]["memo"]
    second = "予定が重なったので、私は" + other_action
    nodes = [dict(node_ref=ref, title=text, explanation=text) for ref, text in (("first", title), ("second", second))]
    section = dict(node_refs=["first", "second"], title="当番のこと", description=title + second)
    edge = dict(from_ref="first", to_ref="second", relation_kind="CONTEXT_CONTRAST", explanation=title + second)
    graph = dict(nodes=nodes, edges=[edge], overview=dict(primary_structures=[section]))
    evidence = dict(field_path="memo", literal_sha256=sha256(title.encode("utf-8")).hexdigest())
    monkeypatch.setattr("analysis_cumulative_service._saved_branch_review", AsyncMock(return_value=dict(nodes=[])))
    monkeypatch.setattr(projection, "_witnesses", lambda *_: {rid: ("first", evidence, title)})
    monkeypatch.setattr(projection, "_visible_records", AsyncMock(return_value={rid: SOURCE["current"]}))
    note = "当番を断ったのは、急用が入ったからではなく、休みたかったからです。"
    row = dict(input_id=rid, explanation=note, disputed=False)
    monkeypatch.setattr(updates, "read_context", AsyncMock(return_value=[row]))
    shown = run(projection._with_reasons("owner", "report", graph, "premium"))
    if other_action == "当番を断らなかった。":
        assert "休みたかった" in shown["overview"]["summary"]
        assert "休みたかった" in shown["nodes"][0]["explanation"]
        assert "休みたかった" in shown["edges"][0]["explanation"]
        assert shown["nodes"][1] == nodes[1] and "急用" not in str(shown)
    else:
        assert shown is graph


@pytest.mark.parametrize("first", [
    "前回は、余裕がなかったからではなく、同僚の意見も聞きたかったからだったんですね。",
    "前回は余裕がなかったからではなく、同僚の意見も聞きたかったからです。",
    "前回は同僚に会場の予約を頼んだのは、余裕がなかったからではなく、同僚の意見も聞きたかったからです。",
])
def test_a_rejected_reason_is_not_repeated_when_acknowledging_the_other_occasion(first):
    note = "会場の予約を頼んだのは、余裕がなかったからではなく、同僚の意見も聞きたかったからです。"
    before = {"本人の言葉": ["同僚に会場の予約を頼んだ。"], "本人が後から教えてくれたこと": [note]}
    current = {"本人の言葉": ["今日も同僚に会場の予約を頼んだ。今回は二人で一緒に決められた。"],
               "本人が選んだ気持ち": [dict(type="平穏", strength="medium")]}
    draft = first + "今回は、二人で一緒に決められたんですね。穏やかな気持ちだったんですね。"

    def receive():
        scenes = {"今回お返事する記録": current, "以前の記録とその補足": [before]}
        return _receive_explained_pair(draft, [{"content": "「穏やかな気持ちだったんですね」"},
                                             {"content": json.dumps(scenes, ensure_ascii=False, separators=(",", ":"))}])

    assert receive() == ("前回、会場の予約を頼んだのは、同僚の意見も聞きたかったからだったんですね。"
                         "今回は、二人で一緒に決められて、穏やかな気持ちだったんですね。")
    before["本人が後から教えてくれたこと"] = [note + "でも、別の日のことです。"]
    assert receive().startswith(draft.split("。")[0])
    before["本人が後から教えてくれたこと"] = [note]
    before["本人の言葉"] = ["案内を頼んだ。"]
    assert receive().startswith(draft.split("。")[0])


@pytest.fixture(scope="module")
def installed(qdb):
    install_eius(qdb)


@pytest.mark.usefixtures("installed")
@pytest.mark.parametrize("tier", ["plus", "premium"])
@pytest.mark.parametrize("same", [True, False])
def test_pausing_an_explanation_affects_only_the_observation_that_used_it(client_case, qdb, tier, same):
    request, start, user, parent, service, calls = client_case
    past = "同僚に会場の予約を頼んだ。"
    assert "code" not in qdb.query("update public.emotions set memo=$2 where id=$1", [parent, past])
    path, body = start(tier)

    async def writer(material):
        calls.append(material)
        text = "会場を知っている同僚が予約を引き受けてくれて、ほっとしたんですね。" if material.eius_reread else (
            "会場の予約を頼んだんですね。" if same else "移動用の車の予約を頼んだんですね。")
        return NaturalReply(text, "synthetic", material.source_prefix_ref)

    service.natural_reply_source = writer
    note = "ほっとしたのは、会場を知っている同僚が引き受けてくれたからです。"
    saved = request(dict(body, explanation=note), path)
    assert saved["state"] == "ready"
    later = str(uuid4())
    today = "今回も同僚に会場の予約を頼んだ。" if same else "同僚に移動用の車の予約を頼んだ。"
    assert "code" not in qdb.query(
        "insert into public.emotions values ($1,$2,now() at time zone 'UTC',$3,'',array['仕事'],array['平穏'],$4)",
        [later, user, today, json.dumps([dict(type="平穏", strength="medium")])])
    assert run(service.start(user, later))["current_observation"]
    assert (note in (calls[-1].eius_context_json or "")) is same
    url = "/emlis/interpretation-updates/" + saved["id"]
    for index, action in enumerate(("pause", "resume", "edit", "delete")):
        change = dict(action=action, expected_revision=saved["revision"] + index)
        if action == "edit":
            change["explanation"] = "予定が変わったのは昨日だけです。"
        assert request(change, url)["ok"]
        assert bool(run(service.get(user, later))["current_observation"]) is not same
        if action != "resume":
            assert note not in str(run(updates.read_context(user, [parent])))


@pytest.mark.parametrize("explanation, expected", [
    ("当番を断ったのは、予定が重なったからじゃなくて、家で休みたかったんです。", "家で休みたかった"),
    ("当番を断ったのは、予定が重なったからではありません。家で休みたかったんです。", "家で休みたかった"),
    ("当番を断ったのは、家で休みたかったためです。", "家で休みたかった"),
    ("家で休みたかったため、当番を断りました。", "家で休みたかった"),
    ("当番を断ったのは、時間がなかったからじゃないです。自分の時間を守りたかったんです。", "自分の時間を守りたかった"),
    ("当番を断ったのは、予定が重なったからです。訂正、早く帰りたかったからです。", "早く帰りたかった"),
    ("当番を断ったのは、予定が重なったからです。訂正、無理をしたくなかったんです。", "無理をしたくなかった"),
    ("当番を断ったのは、予定が重なったからじゃなくて、母が家で休みたかったんです。", None),
    ("当番を断ったのは、予定が重なったからじゃなくて、今は家で休みたかったんです。", None),
    ("当番を断ったのは、予定が重なったからというより、家で休みたかったからです。", None),
    ("当番を断ったのは、予定が重なったからです。訂正、早く帰りたかったからです。今は違います。", None),
    ("当番を断ったのは、予定が重なったからじゃなくて、早く帰りたかったかもしれません。", None),
    ("当番を断ったのは、別の仕事が入ったからじゃなくて、家で休みたかったんです。", None),
    ("当番を断ったのは、予定が重なったからではありません。係を断ったのは家で休みたかったんです。", None),
    ("当番を断ったのは、予定が重なったからではありません。母の予定があったんです。", None),
    ("当番を断ったのは、予定が重なったからじゃなくて、家で休みたかったんですか？", None),
    ("家で休みたかったため、当番を引き受けました。", None),
    ("当番を断ったのは、家で休みたかったためではないです。", None),
    ("当番を断ったのは、予定が重なったからです。訂正、早く帰りたかったからです。訂正、休みたかったからです。", None),
])
def test_a_spoken_correction_stays_with_its_choice(explanation, expected):
    result = projection._reason(_current_choice(SOURCE["current"]), explanation)
    assert result == (("当番を断った", expected) if expected else None)
    draft = "予定が重なったからですね。先に帰れてよかったですね。"
    reply = projection.receive_choice_purpose(SOURCE, explanation, draft)
    if not expected:
        assert reply == draft
    else:
        assert "予定が重なった" not in reply and "帰れて" not in reply and "当番を断った" in reply
