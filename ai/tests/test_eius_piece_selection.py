"""Exercise real owner-scoped SQL and routes, with a synthetic reply writer."""
import json
from pathlib import Path
from uuid import uuid4

import pytest
import emlis_interpretation_updates as updates
from emlis_thread_store import ThreadStoreError
from test_eius_observation import (EXPLANATION, REPLY, NaturalReply, client_case as client_case,
                                  install_eius, natural_case as natural_case, qdb as qdb, run)
from test_emlis_q3_application import cont, qcase as qcase


@pytest.fixture(scope="module", autouse=True)
def choices(qdb):
    install_eius(qdb)
    sql = (Path(__file__).parents[2] /
           "supabase/migrations/20261231112000_emlis_eius_piece_choices.sql").read_text()
    qdb.proc.stdin.write(json.dumps(dict(sql=sql, script=True)) + "\n")
    qdb.proc.stdin.flush()
    result = json.loads(qdb.proc.stdout.readline())
    assert "code" not in result, result


@pytest.mark.parametrize("tier", ["plus", "premium"])
@pytest.mark.parametrize("opt", [True, False])
def test_comment_is_saved_without_writer_and_reread_only_once(client_case, qdb, tier, opt):
    request, start, user, parent, service, calls = client_case
    path, body = start(tier)
    before = run(service.store.read(user, input_id=parent))
    count = len(calls)

    async def writer(material):
        calls.append(material)
        assert material.eius_reread
        return NaturalReply(REPLY, "synthetic", material.source_prefix_ref)

    service.natural_reply_source = writer
    saved = request(dict(body, include_in_piece=opt), path)
    assert saved["state"] == "saved" and saved["reply_text"] is None
    assert saved["include_in_piece"] is opt
    assert request(dict(body, include_in_piece=opt), path) == saved
    assert request()["items"] == [saved] and len(calls) == count
    request(dict(body, include_in_piece=not opt), path, 409)
    assert run(updates.read_context(user, [parent]))[0]["explanation"] == EXPLANATION
    reread = dict(body, reread_id=saved["id"], idempotency_key="read")
    request(dict(reread, reread_id=str(uuid4())), path, 409)
    request(dict(reread, explanation="別の内容です。"), path, 409)
    request(dict(reread, include_in_piece=opt), path, 422)
    result = request(reread, path)
    assert result["state"] == "ready" and result["reply_text"] == REPLY
    assert result["include_in_piece"] is opt and result["revision"] == saved["revision"]
    assert request(reread, path) == result
    assert request(dict(reread, idempotency_key="different"), path) == result
    assert len(calls) == count+1
    assert request()["items"] == [result]
    assert run(service.store.read(user, input_id=parent))["events"] == before["events"]
    url = "/emlis/interpretation-updates/" + saved["id"]
    request(dict(action="edit", expected_revision=saved["revision"], explanation="資料の日付のことでした。"), url)
    assert request()["items"][0]["include_in_piece"] is False
    request(reread, path, 409)
    request(dict(action="delete", expected_revision=saved["revision"]+1), url)
    assert request()["items"] == [] and run(updates.read_context(user, [parent])) == []


def test_requested_reply_failure_keeps_note_and_future_reuse(client_case):
    request, start, user, parent, service, calls = client_case
    path, body = start()
    saved = request(dict(body, include_in_piece=True), path)
    read = dict(body, reread_id=saved["id"], idempotency_key="failed")
    attempts = []

    async def writer(material):
        attempts.append(1)
        if len(attempts) == 1:
            raise TimeoutError()
        return NaturalReply(REPLY, "synthetic", material.source_prefix_ref)

    service.natural_reply_source = writer
    result = request(read, path)
    assert result["state"] == "unavailable" and result["include_in_piece"]
    assert run(updates.read_context(user, [parent]))[0]["explanation"] == EXPLANATION
    assert request(read, path) == result and len(attempts) == 1
    assert request(dict(read, idempotency_key="retry"), path)["state"] == "ready"
    assert len(attempts) == 2


def test_three_independent_choices_survive_reload_and_retry(qcase):
    user, parent, service = qcase
    dto = run(service.start(user, parent))
    opts = [True, False, True]
    for i, (opt, text) in enumerate(zip(opts, ("その時は重かった。", "その時は怖かった。", "その時は苦しかった。"))):
        args = dict(question_id=dto["pending_question"]["question_id"], expected_revision=dto["revision"],
                    idempotency_key=f"answer-{i}", answer_text=text, include_in_piece=opt)
        dto = run(service.answer(user, dto["thread_id"], **args))
        assert dto["current_observation"] and dto == run(service.get(user, parent))
        replay = run(service.answer(user, dto["thread_id"], **args))
        assert replay["timeline"] == dto["timeline"] and replay["revision"] == dto["revision"]
        with pytest.raises(ThreadStoreError):
            run(service.answer(user, dto["thread_id"], **dict(args, include_in_piece=not opt)))
        if i < 2:
            dto = run(cont(service, user, dto, f"next-{i}"))
    assert [event["include_in_piece"] for event in dto["timeline"] if event["kind"] == "ANSWER"] == opts


def test_legacy_and_new_clients_and_reread_reservations(client_case, qdb):
    request, start, user, parent, service, calls = client_case
    path, body = start()
    from api_emlis_thread import ThreadInterpretationCorrectionBody
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ThreadInterpretationCorrectionBody(**body, include_in_piece="true")
    saved = request(dict(body, include_in_piece=True), path)
    new = dict(body, reread_id=saved["id"], idempotency_key="second")
    count = len(calls)
    binding = dict(thread_id=saved["thread_id"], expected_revision=body["expected_revision"],
                   target_event_id=body["target_event_id"], id=saved["id"])
    reserved = run(updates._rpc(user, "reread", **binding, key="first",
                                target_text=body["target_text"], explanation=EXPLANATION))
    assert reserved["acquired"] and reserved["item"]["state"] == "pending"
    assert request(new, path)["state"] == "pending" and len(calls) == count
    url = "/emlis/interpretation-updates/" + saved["id"]
    request(dict(action="delete", expected_revision=1), url)
    with pytest.raises(ThreadStoreError):
        run(updates._rpc(user, "finish_reread", **binding, key="first", reply_text=REPLY))
    assert request()["items"] == []
    old = request(dict(body, idempotency_key="old", explanation="違う"), path)
    assert old["state"] == "needs_detail" and old["include_in_piece"] is None
    request(dict(new, reread_id=old["id"], explanation="違う"), path, 409)


def test_deleted_followup_does_not_opt_older_text_back_in(client_case):
    request, start, user, parent, service, calls = client_case
    path, body = start()
    first = request(dict(body, explanation="違う", include_in_piece=True), path)
    assert first["state"] == "needs_detail"
    second = request(dict(body, idempotency_key="newer", include_in_piece=False), path)
    assert [item["include_in_piece"] for item in request()["items"]] == [False, False]
    url = "/emlis/interpretation-updates/" + second["id"]
    request(dict(action="delete", expected_revision=second["revision"]), url)
    assert request()["items"] == [dict(first, include_in_piece=False)]
