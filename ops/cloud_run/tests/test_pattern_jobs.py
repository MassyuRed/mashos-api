"""Actual staged ASTOR reducer and disposable SQL. Serialized interleavings only."""
import asyncio
import json
from pathlib import Path
from uuid import uuid4

import pytest

from test_aggregate_jobs import queue
from test_atomic_save import SAVE, data, execute
from test_pattern_effects import case as reducer, worker
from test_post_save import (ATOMIC, COMMIT, SNAPSHOT, TAKE, age, isolate, raw_rpc, sql, statuses,
                            worker as dispatcher)
from test_recovery_model import model, rows

STAMP = "2026-12-15T23:59:59.123+09:00"


@pytest.fixture(scope="module")
def patterns(queue):
    script = "\n".join(Path(__file__).with_name(name).read_text()
                       for name in ("pattern_fixture.sql", "pattern_jobs.sql"))
    queue.proc.stdin.write(json.dumps({"sql": script, "script": True}) + "\n")
    queue.proc.stdin.flush()
    result = json.loads(queue.proc.stdout.readline())
    assert "code" not in result, result
    return queue


@pytest.fixture
def db(patterns, reducer, monkeypatch):
    # Use autocommit so failed RPCs roll back their own statement, as in PostgREST.
    rows(patterns, "truncate recovery_model.effects")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return patterns


def save(db, owner=None, *, stamp=STAMP, empty=False):
    req = data(db, "plus") if owner is None else {
        "p_user_id": owner, "p_input_id": str(uuid4()), "p_record": {"receive_emlis_questions": True}}
    r = req["p_record"]
    r.update(created_at=stamp, is_secret=True, memo=None if empty else "手放せない",
             category=["仕事"], emotions=["平穏"] if empty else ["不安", "喜び"],
             emotion_details=([{"type": "平穏", "strength": "weak"}] if empty else
                              [{"type": "不安", "strength": "strong"}, {"type": "喜び", "strength": "weak"}]),
             emotion_strength_avg=1 if empty else 2)
    result = execute(db, SAVE, req)
    assert "code" not in result, result
    isolate(db, req["p_input_id"], "ingest")
    return req["p_user_id"], req["p_input_id"]


def stored(db, user):
    result = rows(db, "select structures,updated_at::text from public.mymodel_structure_patterns where user_id=$1",
                  user)
    return result[0] if result else None


def process(db, cut=None):
    trace = []

    async def rpc(name, args):
        trace.append((name, args))
        if name == COMMIT and cut == "before":
            raise TimeoutError("stop before request")
        value = sql(db, name, **args)
        if name == COMMIT and cut == "after":
            raise TimeoutError("lost response")
        return value

    outcome = asyncio.run(dispatcher.process_effect(rpc, asyncio.Event()))
    return outcome, trace


@pytest.mark.parametrize("cut", ["before", "after"])
def test_worker_recovery_counts_once(db, cut):
    user, key = save(db)
    old = {"執着": {"stats": {"count": 2, "avg_score": 0.43, "avg_intensity": 1.5}, "triggers": []}}
    rows(db, "insert into public.mymodel_structure_patterns(user_id,structures) values($1,$2)",
         user, json.dumps(old))
    outcome, trace = process(db, cut)
    assert outcome == "uncertain" and [name for name, _ in trace] == [TAKE, ATOMIC, SNAPSHOT, COMMIT]
    first = trace[-1][1]
    if cut == "before":
        assert stored(db, user)["structures"] == old and statuses(db, key)["ingest"] == "started"
        assert sql(db, TAKE) is None
        age(db, key)
        outcome, retry = process(db)
        assert outcome == "processed" and retry[-1][1]["p_token"] != first["p_token"]
    saved = stored(db, user)
    assert statuses(db, key)["ingest"] == "processed"
    stats = saved["structures"]["執着"]["stats"]
    assert stats["count"] == 3 and stats["avg_intensity"] == 2
    trigger, = saved["structures"]["執着"]["triggers"]
    assert trigger["ts"] == STAMP and trigger["is_secret"] and trigger["emotion"] == "Anxiety"
    assert stats["avg_score"] == pytest.approx((0.43 * 2 + trigger["score"]) / 3)
    assert not sql(db, COMMIT, **first)
    assert process(db)[0] == "idle" and stored(db, user) == saved


def test_no_match_closes_only_the_receipt(db):
    user, key = save(db, empty=True)
    assert process(db)[0] == "processed" and statuses(db, key)["ingest"] == "processed"
    assert stored(db, user) is None


@pytest.mark.parametrize("fault", ["source", "revision", "edited", "expired", "token"])
def test_stale_claim_cannot_replace_history(db, fault):
    user, key = save(db)
    if fault == "edited":
        rows(db, "insert into public.mymodel_structure_patterns(user_id) values($1)", user)
    _, trace = process(db, "before")
    commit = trace[-1][1]
    if fault == "source":
        rows(db, "update public.emotions set is_secret=false where id=$1", key)
    elif fault == "revision":
        rows(db, "insert into public.mymodel_structure_patterns(user_id) values($1)", user)
    elif fault == "edited":
        # Another writer changed the structures, even without updating the timestamp.
        rows(db, "update public.mymodel_structure_patterns set structures=$1 where user_id=$2",
             json.dumps({"執着": {"stats": {"count": 7}}}), user)
    elif fault == "expired":
        age(db, key)
    else:
        commit["p_token"] = str(uuid4())
    old = stored(db, user)
    assert sql(db, COMMIT, **commit) is False
    assert stored(db, user) == old and statuses(db, key)["ingest"] == "started"
    snapshot = sql(db, SNAPSHOT, p_token=commit["p_token"], p_input_id=key)
    if fault in ("revision", "edited"):
        assert snapshot["revision"] != commit["p_revision"]
    else:
        assert snapshot is None


def test_same_user_overlapping_claims_preserve_budget(db):
    user, key = save(db)
    _, trace = process(db, "before")
    _, second = save(db, user, stamp="2026-12-16T00:00:00.002Z")
    for _ in range(4):
        claim = sql(db, TAKE)
        assert claim["p_input_id"] == second and sql(db, ATOMIC, **claim) is None
        assert rows(db, """update recovery_model.effects set available_at=now()
                    where input_id=$1 and kind='ingest' returning attempts,state""", second) == [
            {"attempts": 0, "state": "pending"}]
    assert sql(db, COMMIT, **trace[-1][1])
    assert process(db)[0] == "processed"
    assert all(statuses(db, i)["ingest"] == "processed" for i in (key, second))
    entry = stored(db, user)["structures"]["執着"]
    assert entry["stats"]["count"] == 2
    assert [t["ts"] for t in entry["triggers"]] == [STAMP, "2026-12-16T00:00:00.002Z"]


@pytest.mark.parametrize("existing", [False, True])
def test_atomic_permissions_and_late_receipt_rollback(db, existing):
    user, key = save(db)
    if existing:
        rows(db, "insert into public.mymodel_structure_patterns(user_id,structures) values($1,$2)",
             user, json.dumps({"執着": {"stats": {"count": 7}}}))
    old = stored(db, user)
    _, trace = process(db, "before")
    for role in ("anon", "authenticated"):
        for name, body in trace[1:]:
            assert raw_rpc(db, name, body, role)["code"] == "42501"
    rows(db, """create function recovery_model.expire_pattern() returns trigger language plpgsql as $$
          begin update recovery_model.effects set expires_at=now()-interval '1 minute' where kind='ingest';
          return new; end $$""")
    rows(db, """create trigger expire_pattern after insert or update on public.mymodel_structure_patterns
          for each row execute function recovery_model.expire_pattern()""")
    try:
        result = raw_rpc(db, COMMIT, trace[-1][1])
        assert result.get("message") == "Structure claim expired", result
        assert stored(db, user) == old and statuses(db, key)["ingest"] == "started"
    finally:
        rows(db, "drop trigger expire_pattern on public.mymodel_structure_patterns")
        rows(db, "drop function recovery_model.expire_pattern()")
    assert sql(db, COMMIT, **trace[-1][1])
    assert stored(db, user)["structures"]["執着"]["stats"]["count"] == (8 if existing else 1)
