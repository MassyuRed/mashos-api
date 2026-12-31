"""A first reply that was never delivered is eligible only after current source admission."""

import itertools
import json
from uuid import uuid4

import httpx
import pytest

from emlis_thread_store import ThreadStoreError
from test_emlis_natural_reply_application import insert_past
from test_emlis_receiving_news import _start, run, natural_questions as natural_questions, qdb as qdb
from test_emlis_saved_reply_retry import _FIELDS, _GOOD, _mock, _retry
from test_emlis_unsent_appraisal_retry import _held, _REPLY


def _tier(qdb, user, tier):
    assert "code" not in qdb.query("update public.profiles set subscription_tier=$2 where id=$1", [user, tier])


def _visible(monkeypatch, user, hidden=()):
    async def rows(path, *, params, **kwargs):
        assert path == "/rest/v1/emotions"
        assert params["is_secret"] == "eq.false" and params["user_id"] == "eq." + user
        ids = params["id"][4:-1].split(",")
        return httpx.Response(200, json=[{"id": item} for item in ids if item not in hidden])
    monkeypatch.setattr("supabase_client.sb_get", rows)


@pytest.mark.parametrize("before,now", list(itertools.permutations(["free", "plus", "premium"], 2)))
def test_explicit_generation_reselects_only_current_plan(qdb, natural_questions, monkeypatch, before, now):
    calls = _mock(monkeypatch, "busy", _GOOD)
    user, original, owner, failed = _start(qdb, natural_questions, monkeypatch, before, _FIELDS)
    assert failed["can_retry"] and len(calls) == 1
    recent = insert_past(qdb, user, "毛布があったかくて嬉しい。", 2)
    older = insert_past(qdb, user, "毛布があったかくて安心。", 408)
    _tier(qdb, user, now)
    _visible(monkeypatch, user)
    offer = run(owner.get(user, original))
    assert offer["can_retry"] and not offer["current_observation"]
    assert offer == run(owner.get(user, original)) and len(calls) == 1
    with pytest.raises(ThreadStoreError):
        run(_retry(owner, str(uuid4()), offer))
    done = run(_retry(owner, user, offer))
    assert done["current_observation"] and not done["can_retry"] and not done["pending_question"]
    assert run(owner.get(user, original)) == done
    snapshot = run(owner.store.read(user, input_id=original))
    data = snapshot["thread"]["data"]
    assert data["started_tier"] == now and data.get("evaluated_tier", now) == now
    ids = {guard[0] for guard in data["context_guards"]}
    assert ids == {"free": set(), "plus": {recent}, "premium": {recent, older}}[now]
    assert len(calls) == 2 and done["original"] == failed["original"]
    with pytest.raises(ThreadStoreError):
        run(_retry(owner, user, done, "finished"))
    from test_emlis_saved_reply_access import install_saved_reply_access
    install_saved_reply_access(qdb)
    _tier(qdb, user, before)
    reopened = run(owner.get(user, original))
    assert not reopened["can_retry"]
    assert reopened["current_observation"] == done["current_observation"]
    assert reopened["timeline"] == done["timeline"] and reopened["revision"] == done["revision"]
    with pytest.raises(ThreadStoreError):
        run(_retry(owner, user, done, "cannot-replace"))
    assert len(calls) == 2


@pytest.mark.parametrize("before,now,protected", [("free", "plus", False), ("premium", "free", True)])
def test_unsent_reassessment_stays_separate(qdb, natural_questions, monkeypatch, before, now, protected):
    calls = _mock(monkeypatch, _REPLY)
    user, original, owner, held = _held(qdb, natural_questions, monkeypatch, before, protected=protected)
    _tier(qdb, user, now)
    _visible(monkeypatch, user)
    offer = run(owner.get(user, original))
    assert offer["can_retry"] and not calls
    done = run(_retry(owner, user, offer))
    assert done["current_observation"] and not done["can_retry"] and done["original"] == held["original"]
    assert done["body_state"] == ("SAFETY" if protected else "FINAL")
    assert len(calls) == int(not protected)


def test_paid_material_does_not_survive_a_downgrade(qdb, natural_questions, monkeypatch):
    from test_emlis_receiving_news import _input, _replay

    calls = _mock(monkeypatch, "busy", _GOOD)
    user, original = _input(natural_questions, qdb, "premium", _FIELDS["memo"], _FIELDS["memo_action"],
                            _FIELDS["category"], "喜び", "medium")
    prior = insert_past(qdb, user, "毛布があったかくて、銀杏並木を思い出した。", 408)
    owner = _replay(monkeypatch, "unused", [])
    failed = run(owner.start(user, original))
    data = run(owner.store.read(user, input_id=original))["thread"]["data"]
    assert failed["can_retry"] and prior in {g[0] for g in data["context_guards"]}
    _tier(qdb, user, "free")
    _visible(monkeypatch, user, hidden=[prior])
    done = run(_retry(owner, user, run(owner.get(user, original))))
    assert done["current_observation"] and len(calls) == 2
    assert "銀杏並木" not in json.dumps(calls[-1], ensure_ascii=False)
    data = run(owner.store.read(user, input_id=original))["thread"]["data"]
    assert not data["context_guards"] and data["started_tier"] == "free"


def test_repeated_failure_and_duplicate_press(qdb, natural_questions, monkeypatch):
    calls = _mock(monkeypatch, "busy", "busy", "busy", _GOOD)
    user, original, owner, first = _start(qdb, natural_questions, monkeypatch, "free", _FIELDS)
    _visible(monkeypatch, user)
    _tier(qdb, user, "plus")
    second = run(_retry(owner, user, first))
    assert second["can_retry"] and second["state"] == "RESPONSE_FAILED" and len(calls) == 2
    assert run(_retry(owner, user, first))["attempt_id"] == second["attempt_id"]
    third = run(_retry(owner, user, second, "again"))
    assert third["can_retry"] and third["state"] == "RESPONSE_FAILED" and len(calls) == 3
    _tier(qdb, user, "premium")
    done = run(_retry(owner, user, third, "last"))
    assert done["current_observation"] and not done["can_retry"] and len(calls) == 4
    assert run(_retry(owner, user, third, "last"))["current_observation"] == done["current_observation"]
    assert len(calls) == 4


def test_source_and_live_access_checked_on_press(qdb, natural_questions, monkeypatch):
    calls = _mock(monkeypatch, "busy")
    user, original, owner, failed = _start(qdb, natural_questions, monkeypatch, "free", _FIELDS)
    _tier(qdb, user, "plus")
    _visible(monkeypatch, user, hidden=[original])
    assert not run(owner.get(user, original))["can_retry"]
    with pytest.raises(ThreadStoreError):
        run(_retry(owner, user, failed))
    prior = insert_past(qdb, user, "毛布があったかくて嬉しい。", 2)
    _visible(monkeypatch, user, hidden=[prior])
    with pytest.raises(ThreadStoreError):
        run(_retry(owner, user, failed))
    _visible(monkeypatch, user)
    assert "code" not in qdb.query("update public.emotions set memo='別の内容' where id=$1", [original])
    with pytest.raises(ThreadStoreError):
        run(_retry(owner, user, failed))
    assert len(calls) == 1


def test_tier_changed_during_admission(qdb, natural_questions, monkeypatch):
    calls = _mock(monkeypatch, "busy")
    user, original, owner, failed = _start(qdb, natural_questions, monkeypatch, "free", _FIELDS)
    _tier(qdb, user, "premium")
    _visible(monkeypatch, user)
    commit = owner._commit

    async def change(*args, **kw):
        _tier(qdb, user, "plus")
        return await commit(*args, **kw)

    monkeypatch.setattr(owner, "_commit", change)
    with pytest.raises(ThreadStoreError):
        run(_retry(owner, user, failed))
    assert len(calls) == 1 and run(owner.get(user, original))["can_retry"]


def test_empty_history_must_be_proven(qdb, natural_questions, monkeypatch):
    import copy

    calls = _mock(monkeypatch, "busy")
    user, original, owner, _ = _start(qdb, natural_questions, monkeypatch, "free", _FIELDS)
    _tier(qdb, user, "plus")
    _visible(monkeypatch, user)
    saved = run(owner.store.read(user, input_id=original))
    assert owner._dto(run(owner._hydrate(user, saved)))["can_retry"]
    for key in ("active_attempt_id", "last_observation_event_id", "current_meaning_event_id", "latest_answer_event_id"):
        altered = copy.deepcopy(saved)
        altered["thread"][key] = str(uuid4())
        if key == "active_attempt_id":
            altered["thread"]["processing_deadline_at"] = altered["now"]
        assert not owner._dto(run(owner._hydrate(user, altered)))["can_retry"]
    for kind, stage in (("OPERATION", "NATURAL_REPLY_RECEIVED"), ("OPERATION", "INTERPRETATION_CORRECTION"),
                        ("OBSERVATION", "INITIAL"), ("QUESTION", "INITIAL"), ("ANSWER", "INITIAL")):
        altered = copy.deepcopy(saved)
        altered["events"][1].update(kind=kind, payload={"stage": stage})
        assert not run(owner._hydrate(user, altered)).get("reselect_initial")
    assert len(calls) == 1


@pytest.mark.parametrize("at_stage", ["before_send", "after_send"])
def test_private_during_retry_blocks_delivery(qdb, natural_questions, monkeypatch, at_stage):
    calls = _mock(monkeypatch, "busy", _GOOD)
    user, original, owner, failed = _start(qdb, natural_questions, monkeypatch, "free", _FIELDS)
    _tier(qdb, user, "plus")
    hidden = set()
    _visible(monkeypatch, user, hidden)
    commit = owner._commit
    stage = "NATURAL_REPLY_CALL_STARTED" if at_stage == "before_send" else "NATURAL_REPLY_RECEIVED"

    async def privatise(owner_id, snapshot, next_state, events, **kwargs):
        result = await commit(owner_id, snapshot, next_state, events, **kwargs)
        if any(e["payload"].get("stage") == stage for e in events):
            hidden.add(original)
        return result

    monkeypatch.setattr(owner, "_commit", privatise)
    result = run(_retry(owner, user, failed))
    assert not result["current_observation"] and not result["can_retry"]
    assert len(calls) == (1 if at_stage == "before_send" else 2)


def test_withdrawn_consent_blocks_dispatch(qdb, natural_questions, monkeypatch):
    calls = _mock(monkeypatch, "busy")
    user, original, owner, failed = _start(qdb, natural_questions, monkeypatch, "free", _FIELDS)
    _tier(qdb, user, "premium")
    _visible(monkeypatch, user)

    async def withdrawn(*args, **kwargs):
        return httpx.Response(200, json={"version": "synthetic", "revision": 2, "granted": False})

    monkeypatch.setattr("health_consent_guard.sb_post_rpc", withdrawn)
    attempt = run(_retry(owner, user, failed))
    assert not attempt["current_observation"] and len(calls) == 1
    saved = run(owner.store.read(user, input_id=original))
    assert saved["events"][-1]["payload"]["reply_diagnostic"]["stage"] == "consent"


def test_parallel_clients_do_not_generate_twice(qdb, natural_questions, monkeypatch):
    calls = _mock(monkeypatch, "busy", _GOOD)
    user, original, owner, failed = _start(qdb, natural_questions, monkeypatch, "free", _FIELDS)
    _tier(qdb, user, "plus")
    _visible(monkeypatch, user)
    process = owner._process

    async def overlap(owner_id, snapshot):
        with pytest.raises(ThreadStoreError, match="thread_conflict"):
            await _retry(owner, user, failed, "other-client")
        active = await owner.get(user, original)
        assert not active["can_retry"]
        with pytest.raises(ThreadStoreError, match="retry_not_available"):
            await _retry(owner, user, active, "second-press")
        return await process(owner_id, snapshot)

    monkeypatch.setattr(owner, "_process", overlap)
    result = run(_retry(owner, user, failed))
    assert result["current_observation"] and len(calls) == 2
