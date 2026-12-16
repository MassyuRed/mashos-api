"""Prove uniqueness on enrolled attempts without indexing existing Q3 history.

Q2_PGLITE_MODULE=/absolute/path/to/@electric-sql/pglite \
    python -B -m pytest -p no:cacheprovider -q ops/cloud_run/tests/test_stage_scope.py
"""
import asyncio
import json
from pathlib import Path
from uuid import uuid4

import pytest

from test_coexist import model  # standard Q3, before any candidate objects
from test_dispatch import install, process_one, ready, seed
from test_initial_job_runtime import candidate
from test_recovery_model import rows

KEYS = ("NATURAL_REPLY_CALL_STARTED", "NATURAL_REPLY_RECEIVED", "OBSERVATION")
CLONE = """insert into public.emlis_thread_events
           (id,thread_id,seq,kind,round_index,operation_id,attempt_id,payload)
           select gen_random_uuid(),thread_id,seq+$2,kind,round_index,operation_id,attempt_id,payload
           from public.emlis_thread_events where thread_id=$1 and seq<100
             and (case when kind='OBSERVATION' then kind else payload->>'stage' end)=$3
           returning id"""
MARKERS = "select stage from recovery_model.attempt_stages where thread_id=$1 order by stage"


def _duplicate(db, thread, offset):
    for stage in KEYS:
        result = db.query(CLONE, [thread, offset, stage], "service_role")
        assert len(result.get("rows", [])) == 1


def _events(db, thread):
    return rows(db, "select * from public.emlis_thread_events where thread_id=$1 order by seq", thread)


@pytest.fixture(scope="module")
def installed(candidate):
    """Build synthetic duplicates in Q3, then layer the candidate over them."""
    db = candidate
    import emlis_thread_store
    from test_emlis_natural_reply_application import _active_application_owner
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply
    from test_initial_reply_stop import BODY

    async def reply(material):
        return NaturalReply(BODY, "synthetic", material.source_prefix_ref)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(emlis_thread_store, "sb_post_rpc", db.rpc)
        owner = _active_application_owner(patch, reply, "paid")
        user, key = seed(db, "free")
        legacy = asyncio.run(owner.start(user, key))["thread_id"]
        _duplicate(db, legacy, 100)
        before = _events(db, legacy)
        # Control: the original unconditional index prevented installation.
        rejected = db.query("""create unique index test_previous_global_key on public.emlis_thread_events
          (thread_id,attempt_id,(case when kind='OBSERVATION' then 'OBSERVATION' else payload->>'stage' end))
          where kind='OBSERVATION' or payload->>'stage' in ('NATURAL_REPLY_CALL_STARTED','NATURAL_REPLY_RECEIVED')""")
        assert rejected.get("code") == "23505"
        rows(db, "create temp table offline_recovery_fixture(dummy int)")
        for name in ("recovery_model.sql", "paid_model.sql", "admitted_model.sql", "dispatch.sql",
                     "initial_job_rpc.sql", "coexist.sql", "safety_model.sql", "post_dispatch.sql"):
            script = Path(__file__).with_name(name).read_text(encoding="utf-8")
            db.proc.stdin.write(json.dumps({"script": True, "sql": script}) + "\n")
            db.proc.stdin.flush()
            result = json.loads(db.proc.stdout.readline())
            assert "code" not in result, result
        assert _events(db, legacy) == before
        assert not rows(db, "select 1 from recovery_model.attempt_stages")
        yield db, legacy, owner


def test_legacy_duplicates_and_future_exclusions(installed):
    db, legacy, owner = installed
    _duplicate(db, legacy, 200)
    assert not rows(db, MARKERS, legacy)
    # Simulate a separately imported, unregistered input.
    rows(db, "alter table public.emotions disable trigger fixture_enqueue")
    try:
        user, key = seed(db, "free")
    finally:
        rows(db, "alter table public.emotions enable trigger fixture_enqueue")
    excluded = asyncio.run(owner.start(user, key))["thread_id"]
    _duplicate(db, excluded, 100)
    assert not rows(db, MARKERS, excluded)
    assert db.query("update public.emlis_thread_events set attempt_id=$2 where thread_id=$1 "
                    "and seq>=100 returning id", [excluded, str(uuid4())], "service_role")["rows"]
    assert not rows(db, MARKERS, excluded)


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
def test_claim_markers_atomic_and_scoped(installed, monkeypatch, tier):
    db, _, _ = installed
    user, key = seed(db, tier)
    assert ready(db, user, key)
    owner, provider, _ = install(db, monkeypatch)
    assert asyncio.run(process_one(owner)) == "complete"
    provider.assert_awaited_once()
    saved = asyncio.run(owner.get(user, key))
    thread = saved["thread_id"]
    assert rows(db, MARKERS, thread) == [{"stage": stage} for stage in KEYS]
    before = _events(db, thread)
    # The original receipt remains intact when the attempted copy rolls back.
    duplicate = db.query(CLONE, [thread, 100, "NATURAL_REPLY_RECEIVED"], "service_role")
    assert duplicate.get("code") == "23505"
    changed = db.query("update public.emlis_thread_events set attempt_id=gen_random_uuid() "
                       "where thread_id=$1 and kind='OBSERVATION'", [thread], "service_role")
    assert changed.get("code") == "23514"
    assert _events(db, thread) == before
    assert asyncio.run(owner.get(user, key))["current_observation"] == saved["current_observation"]
    rows(db, "delete from public.emotions where id=$1", key)
    assert not _events(db, thread) and not rows(db, MARKERS, thread)


def test_stage_store_privileges(installed):
    db, _, _ = installed
    table = "recovery_model.attempt_stages"
    assert rows(db, "select relrowsecurity from pg_class where oid=$1::regclass", table) == [
        {"relrowsecurity": True}]
    for role in ("service_role", "authenticated", "anon"):
        for permission in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            allowed = rows(db, "select has_table_privilege($1,$2,$3) as ok", role, table, permission)
            assert allowed == [{"ok": role == "service_role" and permission == "INSERT"}]
