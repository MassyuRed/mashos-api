"""Isolated paid handoff experiment, 840c2559.

Use Q2_PGLITE_MODULE and pytest as in test_recovery_model.py. Seed a saved
input instead of making the Free-only HTTP mock impersonate a paid submit.
Exercise the application's question-first policy and actual Q3 SQL. PGlite
has one session, so changing its lease token only models a hand-off.

The unextended Free fixture rejected dispatch after expiry or a change of
owner. With paid_model.sql a saved first question completes the initial job.
The new caller setting stands in for verified server identity, never a client
parameter. PGlite cannot test simultaneous database connections.
"""
import asyncio
from copy import deepcopy
import json
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from test_initial_reply_stop import BODY, MEMO
from test_recovery_model import claim, expire, model, rows, state, use

ANSWERS = ("その時は重かった。", "その時は怖かった。", "その時は苦しかった。")


def caller(db, user):
    rows(db, "select set_config('recovery_model.caller',$1,false)", user)


@pytest.mark.parametrize("tier,limit,scenario", [
    ("free", 0, "immediate"),
    ("plus", 1, "immediate"),
    ("premium", 3, "immediate"),
    *((tier, limit, case) for tier, limit in (("plus", 1), ("premium", 3))
      for case in ("detached", "expired", "different-owner", "skip")),
    ("premium", 3, "stop"),
])
def test_initial_job_and_later_answers(model, monkeypatch, tier, limit, scenario):
    asyncio.run(_exercise(model, monkeypatch, tier, limit, scenario))


async def _exercise(db, patch, tier, limit, scenario):
    import emlis_thread_store
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply
    from test_emlis_natural_question_application import THREE, FINAL
    from test_emlis_natural_reply_application import _active_application_owner
    from test_emlis_q2_application import answer
    from test_emlis_q3_application import cont

    user, key = str(uuid4()), str(uuid4())
    interactive = scenario != "immediate"
    rounds = {"immediate": 0, "stop": 1, "skip": 0}.get(scenario, limit)
    memo, emotion = (THREE, "不安") if interactive else (MEMO, "平穏")
    caller(db, "")
    rows(db, "insert into auth.users values ($1)", user)
    rows(db, "insert into public.profiles values ($1,$2)", user, tier)
    rows(db, "insert into public.emotions(id,user_id,created_at,memo,memo_action,category,"
         "emotions,emotion_details) values ($1,$2,(now()-interval '5 seconds') at time zone "
         "'UTC',$3,'',array['仕事'],array[$4::text],$5)", key, user, memo, emotion,
         json.dumps([{"type": emotion, "strength": "medium"}]))
    assert state(db, key) == [{"state": "queued"}]
    old = claim(db, key)
    expire(db, key)
    token = claim(db, key)
    assert old and token and old != token and claim(db, key) is None
    use(db, token)

    checked = set()
    opening_attempt = None

    async def rpc(name, payload, **kwargs):
        # Inject failed commits at deterministic points. The real commit
        # must still succeed with its original revision after each rollback.
        nonlocal opening_attempt
        events = payload.get("p_events", [])
        for event in events:
            stage = event["payload"].get("stage")
            if event["kind"] == "QUESTION" and event["round_index"] == 1:
                opening_attempt = event["attempt_id"]
                use(db, old)
                denied = await db.rpc(name, payload, **kwargs)
                assert denied.json()["code"] == "P9901"
                assert state(db, key) == [{"state": "admitted"}]
                assert not rows(db, "select id from public.emlis_thread_events "
                                "where thread_id=$1 and kind='QUESTION'", payload["p_thread_id"])
                use(db, token)
                checked.add("stale-question")
            if interactive and (stage in {"NATURAL_REPLY_CALL_STARTED", "NATURAL_REPLY_RECEIVED"}
                                or event["kind"] == "OBSERVATION"):
                caller(db, str(uuid4()))
                denied = await db.rpc(name, payload, **kwargs)
                assert denied.json()["code"] == "P9902"
                caller(db, user)
                stale = deepcopy(payload)
                stale["p_events"][0]["attempt_id"] = opening_attempt
                denied = await db.rpc(name, stale, **kwargs)
                assert denied.json()["code"] == "P9903"
                checked.add(event["kind"] if event["kind"] == "OBSERVATION" else stage)
        return await db.rpc(name, payload, **kwargs)

    async def reply(material):
        assert state(db, key) == [{"state": "done" if interactive else "call_started"}]
        sent = json.loads(material.material_json)
        assert [a["text"] for a in sent["current_answers"]] == list(ANSWERS[:rounds])
        if interactive:
            # Even a matching live attempt cannot dispatch twice or publish
            # an observation before a successful receipt has been persisted.
            for kind, code in (("OPERATION", "23505"), ("OBSERVATION", "P9904")):
                attempt = db.query(
                    "insert into public.emlis_thread_events "
                    "(id,thread_id,seq,kind,round_index,operation_id,attempt_id,payload) "
                    "select gen_random_uuid(),t.id,9999,$2,t.issued_count,t.active_operation_id,"
                    "t.active_attempt_id,jsonb_build_object('stage','NATURAL_REPLY_CALL_STARTED') "
                    "from public.emlis_input_threads t where t.original_emotion_id=$1", [key, kind])
                assert attempt.get("code") == code
            checked.add("order")
        text = {0: FINAL if interactive else BODY, 1: "その時は重かったのですね。",
                3: "その時は苦しかったのですね。"}[rounds]
        return NaturalReply(text, "synthetic", material.source_prefix_ref)

    patch.setattr(emlis_thread_store, "sb_post_rpc", rpc)
    provider = AsyncMock(side_effect=reply)
    owner = _active_application_owner(patch, provider, "paid")
    dto = await owner.start(user, key)
    assert dto["question_limit"] == dto["started_question_limit"] == limit
    assert (await owner.start(user, key)) == dto
    questions = []
    if interactive:
        assert dto["state"] == "AWAITING_ANSWER" and dto["current_observation"] is None
        assert rows(db, "select state,handed_off,token,expires_at from recovery_model.jobs "
                    "where input_id=$1", key) == [
                        {"state": "done", "handed_off": True, "token": None, "expires_at": None}]
        provider.assert_not_awaited()
        if scenario == "expired":
            expire(db, key)
        elif scenario == "different-owner":
            use(db, old)
        else:
            use(db, "")
        assert claim(db, key) is None
        caller(db, str(uuid4()))
        denied = db.query("update public.emlis_input_threads set state=state "
                          "where original_emotion_id=$1", [key])
        assert denied.get("code") == "P9902"
        caller(db, user)

    for n, text in enumerate(ANSWERS[:rounds], 1):
        assert dto["state"] == "AWAITING_ANSWER" and dto["current_observation"] is None
        assert state(db, key) == [{"state": "done"}] and claim(db, key) is None
        provider.assert_not_awaited()
        assert await owner.get(user, key) == dto
        questions.append(dto["pending_question"]["question_id"])
        args = (owner, user, dto, text, f"answer-{n}")
        dto = await answer(*args)
        replay = await answer(*args)
        assert replay["revision"] == dto["revision"] and replay["timeline"] == dto["timeline"]
        if n < rounds:
            assert dto["state"] == "AWAITING_CONTINUE" and dto["can_continue"]
            provider.assert_not_awaited()
            previous = dto
            dto = await cont(owner, user, previous, f"continue-{n}")
            replay = await cont(owner, user, previous, f"continue-{n}")
            assert replay["revision"] == dto["revision"]

    if scenario in {"stop", "skip"}:
        if scenario == "skip":
            questions.append(dto["pending_question"]["question_id"])
        else:
            assert dto["state"] == "AWAITING_CONTINUE"
        request = dict(action=scenario, expected_revision=dto["revision"], idempotency_key="end",
                       question_id=questions[0] if scenario == "skip" else None)
        dto = await owner.action(user, dto["thread_id"], **request)
        replay = await owner.action(user, dto["thread_id"], **request)
        assert replay["revision"] == dto["revision"]
    assert len(set(questions)) == len(questions) == dto["issued_count"]
    assert dto["answer_saved"] == bool(rounds)
    assert dto["state"] == "COMPLETED" and dto["current_observation"]
    provider.assert_awaited_once()
    if interactive:
        assert checked == {"stale-question", "NATURAL_REPLY_CALL_STARTED",
                           "NATURAL_REPLY_RECEIVED", "OBSERVATION", "order"}
    assert state(db, key) == [{"state": "done"}]
    expire(db, key)
    assert claim(db, key) is None
    snapshot = await owner.store.read(user, input_id=key)
    events = snapshot["events"]
    assert snapshot["original"]["memo"] == memo
    assert [e["question_id"] for e in events if e["kind"] == "QUESTION"] == questions
    assert [e["question_id"] for e in events if e["kind"] == "ANSWER"] == questions[:rounds]
    assert sum(e["kind"] == "OBSERVATION" for e in events) == 1
    for stage in ("NATURAL_REPLY_CALL_STARTED", "NATURAL_REPLY_RECEIVED"):
        assert sum(e["payload"].get("stage") == stage for e in events) == 1

    # A stale initial worker cannot append another result after completion.
    use(db, old)
    duplicate = db.query("insert into public.emlis_thread_events(id,thread_id,seq,kind,round_index,payload) "
                         "values(gen_random_uuid(),$1,9999,'OBSERVATION',0,'{}')", [dto["thread_id"]])
    assert duplicate.get("code") == ("P9903" if interactive else "P9901")

    # A new instance may read the saved history, never replay generation.
    unexpected = AsyncMock(side_effect=AssertionError("unexpected regeneration"))
    reopened = _active_application_owner(patch, unexpected, "paid")
    assert (await reopened.start(user, key))["revision"] == dto["revision"]
    for mode in ("active", "read_only"):
        patch.setenv("COCOLON_EMLIS_THREAD_MODE", mode)
        history = await reopened.get(user, key)
        for field in ("thread_id", "revision", "state", "timeline", "current_observation"):
            assert history[field] == dto[field]
        assert [e["text"] for e in history["timeline"] if e["kind"] == "ANSWER"] == list(ANSWERS[:rounds])
    with pytest.raises(emlis_thread_store.ThreadStoreError, match="thread_unavailable"):
        await reopened.get(str(uuid4()), key)
    after = await reopened.store.read(user, input_id=key)
    assert after["thread"] == snapshot["thread"] and after["events"] == events
    unexpected.assert_not_awaited()
