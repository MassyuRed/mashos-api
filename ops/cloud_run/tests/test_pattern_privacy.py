"""Offline interleavings around the actual reducer and candidate SQL."""
import json
from pathlib import Path
from uuid import uuid4

import pytest

from cutover_fixture import existing, install_sql, script
from test_coexist import model
from test_pattern_effects import case as reducer, worker
from test_pattern_jobs import save, process, stored, STAMP, COMMIT, sql, statuses
from test_recovery_model import rows

LAYER = Path(__file__).with_name("privacy_model.sql").read_text(encoding="utf-8")
OTHER = "2026-12-16T08:00:00Z"


@pytest.fixture(scope="module")
def privacy(model):
    existing(model)
    for install in (install_sql(), LAYER):
        result = script(model, install)
        assert "code" not in result, result
    return model


@pytest.fixture
def db(privacy, reducer, monkeypatch):
    rows(privacy, "truncate recovery_model.effects")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return privacy


def change(db, owner, key, value):
    result = db.query("update public.emotions set is_secret=$3 where user_id=$1 and id=$2 returning true as ok",
                      [owner, key, value], "service_role", error_message=True)
    assert "code" not in result, result
    return bool(result["rows"])


def branch(db, owner):
    return stored(db, owner)["structures"]["執着"]


def test_legacy_whole_row_overwrite_is_not_allowed(db, reducer):
    owner, first = save(db)
    assert process(db)[0] == "processed"
    old = stored(db, owner)["structures"]
    _, second = save(db, owner, stamp=OTHER)
    assert process(db)[0] == "processed"
    assert not change(db, str(uuid4()), first, False)
    assert change(db, owner, first, False)
    # The precise legacy writer mutates its stale snapshot, then upserts it.
    patterns = reducer[-1]
    store = patterns.StructurePatternsStore()
    store.get_user_patterns = lambda uid: {"structures": old}
    def write(uid, structures):
        result = db.query("""insert into public.mymodel_structure_patterns(user_id,structures)
            values($1,$2) on conflict(user_id) do update set structures=excluded.structures""",
                          [uid, json.dumps(structures)], "service_role")
        assert result.get("code") == "42501"
    store._write = write
    assert store.update_triggers_secret_by_ts(owner, STAMP, False) > 0
    assert branch(db, owner)["stats"]["count"] == 2
    assert [t["is_secret"] for t in branch(db, owner)["triggers"]] == [False, True]
    assert change(db, owner, first, True)
    assert all(t["is_secret"] for t in branch(db, owner)["triggers"])
    assert statuses(db, second)["ingest"] == "processed"


@pytest.mark.parametrize("mutation", ["toggle", "delete", "edit"])
def test_pending_writer_cannot_revive_old_data(db, mutation):
    owner, key = save(db)
    _, trace = process(db, "before")
    stale = trace[-1][1]
    if mutation == "toggle":
        assert change(db, owner, key, False)
    elif mutation == "delete":
        rows(db, "delete from public.emotions where id=$1", key)
    else:
        rows(db, "update public.emotions set memo='訂正' where id=$1", key)
    assert sql(db, COMMIT, **stale) is False
    assert not stored(db, owner)
    if mutation == "toggle":
        assert process(db)[0] == "processed"
        assert branch(db, owner)["triggers"][0]["is_secret"] is False
        assert branch(db, owner)["stats"]["count"] == 1
    else:
        assert statuses(db, key).get("ingest") == (None if mutation=="delete" else "inspect")


@pytest.mark.parametrize("mutation", ["delete", "edit"])
def test_committed_excerpt_is_removed_and_other_history_retained(db, mutation):
    owner, key = save(db)
    assert process(db)[0] == "processed"
    save(db, owner, stamp=OTHER)
    assert process(db)[0] == "processed"
    survivor = branch(db, owner)["triggers"][1]
    rows(db, ("delete from public.emotions" if mutation=="delete" else
              "update public.emotions set memo='訂正'") + " where id=$1", key)
    entry = branch(db, owner)
    assert entry["triggers"] == [survivor] and entry["last_updated"] == OTHER
    assert entry["stats"] == {"count":1,"avg_intensity":3,"avg_score":survivor["score"]}
    assert bool(rows(db,"select from recovery_model.pattern_rebuild where owner_id=$1",owner)) == (mutation=="edit")


def test_timestamp_collision_does_not_publish_sibling(db):
    owner, key = save(db)
    assert process(db)[0] == "processed"
    save(db, owner, stamp="2026-12-15T14:59:59.123000Z")
    assert process(db)[0] == "processed"
    assert change(db, owner, key, False)
    assert all(t["is_secret"] for t in branch(db, owner)["triggers"])
    assert rows(db, "select from recovery_model.pattern_rebuild where owner_id=$1", owner)


def test_client_roles_cannot_read_or_recreate_cache(db):
    for role in ("authenticated", "anon"):
        for table in ("public.mymodel_structure_patterns", "recovery_model.pattern_rebuild"):
            assert db.query("select * from "+table, [], role).get("code") == "42501"
            assert db.query("delete from "+table, [], role).get("code") == "42501"
        assert rows(db, """select bool_or(has_function_privilege($1::name,oid,'execute')) as allowed
            from pg_proc where proname in ('pattern_source_changed','reject_legacy_patterns',
            'emlis_pattern_commit','emlis_pattern_snapshot')""", role) == [{"allowed": False}]


def test_truncated_history_is_never_reconstructed_from_tail(db):
    owner, key = save(db)
    _, trace = process(db, "before")
    commit = trace[-1][1]
    commit["p_structures"]["執着"]["stats"]["count"] = 80
    assert sql(db, COMMIT, **commit)
    rows(db, "delete from public.emotions where id=$1", key)
    assert "執着" not in stored(db, owner)["structures"]
    assert rows(db, "select from recovery_model.pattern_rebuild where owner_id=$1", owner)


def test_owner_delete_only_after_rls_admission(db):
    owner, key = save(db)
    assert process(db)[0] == "processed"
    # Test-only source policies. No actual auth token, grant to cache or service key.
    rows(db, "begin")
    try:
        rows(db, """create policy fixture_owner on public.emotions for all to authenticated
             using(user_id::text=current_setting('offline.owner',true))""")
        for current, expected in ((str(uuid4()), []), (owner,[{"removed":True}])):
            rows(db, "select set_config('offline.owner',$1,true)", current)
            result = db.query("delete from public.emotions where id=$1 returning true as removed",
                              [key], "authenticated",error_message=True)
            assert "code" not in result, result
            assert result["rows"] == expected
            assert bool(stored(db,owner)["structures"]) == (current!=owner)
    finally:
        rows(db, "rollback")
    assert branch(db,owner)["stats"]["count"] == 1


def test_legacy_control_loses_other_input_without_write_guard(db):
    owner, key = save(db)
    assert process(db)[0] == "processed"
    stale = stored(db, owner)["structures"]
    save(db, owner, stamp=OTHER)
    assert process(db)[0] == "processed"
    assert branch(db, owner)["stats"]["count"] == 2
    rows(db, "begin")
    try:
        # Undo just the two experimental triggers within this transaction.
        rows(db, "alter table public.emotions disable trigger fixture_refresh_patterns")
        rows(db, "alter table public.mymodel_structure_patterns disable trigger fixture_no_direct_patterns")
        assert change(db, owner, key, False)
        for entry in stale.values():
            for trigger in entry["triggers"]:
                if trigger["ts"] == STAMP:
                    trigger["is_secret"] = False
        result = db.query("""insert into public.mymodel_structure_patterns(user_id,structures)
            values($1,$2) on conflict(user_id) do update set structures=excluded.structures""",
                          [owner, json.dumps(stale)], "service_role")
        assert "code" not in result
        assert branch(db, owner)["stats"]["count"] == 1
    finally:
        rows(db, "rollback")
    assert branch(db, owner)["stats"]["count"] == 2


def test_legacy_timestamp_without_a_claim_never_authorizes_publication(db):
    owner, key = save(db)
    assert change(db, owner, key, False)
    assert process(db)[0] == "processed"
    assert not branch(db, owner)["triggers"][0]["is_secret"]
    rows(db, "delete from recovery_model.effects where input_id=$1", key)
    assert change(db, owner, key, True)
    assert branch(db, owner)["triggers"][0]["is_secret"]
    assert change(db, owner, key, False)
    assert branch(db, owner)["triggers"][0]["is_secret"]
    assert rows(db, "select from recovery_model.pattern_rebuild where owner_id=$1", owner)


def test_unzoned_legacy_sibling_with_offset_cannot_be_published(db):
    owner, original = save(db)
    assert process(db)[0] == "processed"
    rows(db, "delete from recovery_model.effects where input_id=$1", original)
    _, sibling = save(db, owner, stamp="2026-12-15T14:59:59.123Z", empty=True)
    process(db)
    assert len(branch(db, owner)["triggers"]) == 1
    assert change(db, owner, sibling, False)
    assert branch(db, owner)["triggers"][0]["is_secret"]
    assert rows(db, "select from recovery_model.pattern_rebuild where owner_id=$1", owner)
