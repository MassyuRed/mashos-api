"""Check the live candidate with the packaged matcher and a new local PG17 cluster."""
from copy import deepcopy
import json
import runpy
import shutil
from uuid import uuid4

import pytest

from ops.cloud_run.live.test_initial import app, person  # noqa: F401
from ops.cloud_run.tests.test_claim_race import sessions  # noqa: F401
from ops.cloud_run.tests.test_local_data import BASE, OPS, STAGE, load_module

STAMP = "2026-12-16T07:01:02.123456+09:00"
MEMO = "手放せない" * 30


@pytest.fixture
def matcher(tmp_path, monkeypatch):
    for name in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "ASTOR_STRUCTURE_PATTERNS_BACKEND",
                 "ASTOR_STRUCTURE_PATTERNS_TABLE"):
        monkeypatch.delenv(name, raising=False)
    modules = ["astor_patterns", "astor_structure_matcher", "astor_analysis_insight", "astor_core"]
    for file in [BASE + "/" + name + ".py" for name in modules] + ["ai/data/config/astor_structure_dict.json"]:
        (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(OPS.parents[1] / file, tmp_path / file)
    STAGE["apply_candidate"](tmp_path, ["astor_core.py", "astor_patterns.py"], "no_local_data.patch")
    for name in modules:
        load_module(monkeypatch, name, tmp_path / BASE / (name + ".py"))
    yield runpy.run_path(str(OPS / "pattern_effects.py"))["_compute"]
    assert not (tmp_path / "ai/data/raw").exists()
    assert not (tmp_path / "ai/data/state").exists()


@pytest.fixture
def db(app):
    database, service, _ = app
    return database.conn, service, person(database)


def reserve(admin, service, uid):
    key = uuid4()
    draft = dict(emotions=["不安"], receive_emlis_questions=True, notify_followers=True,
                 created_at=STAMP, memo=MEMO, is_secret=True, emotion_strength_avg=3.0,
                 emotion_details=[{"type":"不安","strength":"strong"}])
    service.execute("select public.emlis_cloud_save(%s,%s,%s,null,null,false)",
                    [uid,key,json.dumps(draft)])
    assert not admin.execute("select from emlis_delivery.effects where kind='notify'").fetchall()
    # Reserve unrelated aggregate tasks so this test runs only the ingest branch.
    admin.execute("update emlis_delivery.effects set state='done' where kind<>'ingest'")
    job = service.execute("select public.emlis_cloud_take_effect(%s,%s,false)",[uuid4(),uuid4()]).fetchone()[0]
    assert job["p_kind"] == "ingest" and job["p_input_id"] == str(key)
    assert job["material"] == payload(uid)
    return key, job["p_token"]


def snapshot(service, job):
    return service.execute("select public.emlis_cloud_pattern_snapshot(%s,%s)", job).fetchone()[0]


def commit(service, job, revision, data):
    return service.execute("select public.emlis_cloud_pattern_commit(%s,%s,%s,%s)",
                           (*job, revision, json.dumps(data))).fetchone()[0]


def payload(uid):
    return dict(user_id=str(uid),created_at=STAMP,emotion_details=[{"type":"不安","strength":"strong"}],
                memo=MEMO,avg_strength=3.0,is_secret=True)


def test_competing_snapshots_privacy_and_replay(db, matcher):
    import psycopg
    admin, service, uid = db
    assert admin.execute("""
        select has_function_privilege('anon',oid,'execute'),
               has_function_privilege('authenticated',oid,'execute'),prosecdef from pg_proc
            where proname in ('emlis_cloud_pattern_snapshot','emlis_cloud_pattern_commit')
        """).fetchall() == [(False,False,False)] * 2
    a, b = reserve(admin,service,uid), reserve(admin,service,uid)
    initial, race = snapshot(service,a), snapshot(service,b)
    assert initial["revision"] != race["revision"]
    desired = matcher(payload(uid),initial["structures"])
    assert desired["執着"]["stats"]["count"] == 1
    for field, wrong in (("is_secret",False),("memo_excerpt","changed"),("ts","2001-01-01"),("unapproved","data")):
        invalid = deepcopy(desired)
        invalid["執着"]["triggers"][-1][field] = wrong
        assert not commit(service,a,initial["revision"],invalid)
    assert not commit(service,a,race["revision"],desired)
    assert commit(service,a,initial["revision"],desired)
    with pytest.raises(psycopg.errors.SerializationFailure):
        commit(service,a,initial["revision"],desired)
    assert not commit(service,b,race["revision"],desired)
    current = snapshot(service,b)
    advanced = matcher(payload(uid),current["structures"])
    invalid = deepcopy(advanced)
    invalid["執着"]["triggers"][0]["is_secret"] = False
    assert not commit(service,b,current["revision"],invalid)
    assert commit(service,b,current["revision"],advanced)
    result = admin.execute("select structures from public.mymodel_structure_patterns").fetchone()[0]
    assert result == advanced and result["執着"]["stats"]["count"] == 2
    assert all(t["is_secret"] and t["memo_excerpt"] == MEMO[:80] for t in result["執着"]["triggers"])
    assert admin.execute("select count(*) from emlis_delivery.effects where state='done' and kind='ingest'").fetchone() == (2,)


def test_no_match_and_rolling_window(db, matcher):
    admin, service, uid = db
    a = reserve(admin,service,uid)
    assert commit(service,a,snapshot(service,a)["revision"],{})
    assert not admin.execute("select from public.mymodel_structure_patterns").fetchall()
    old = {"執着":{"triggers":[{"ts":str(i)} for i in range(50)],"stats":{"count":80}},
           "legacy":{"kept":True}}
    admin.execute("insert into public.mymodel_structure_patterns values (%s,%s,now())",(uid,json.dumps(old)))
    b = reserve(admin,service,uid)
    view = snapshot(service,b)
    updated = matcher(payload(uid),view["structures"])
    assert not commit(service,b,view["revision"],{"執着":updated["執着"]})
    assert commit(service,b,view["revision"],updated)
    assert updated["執着"]["triggers"][0] == {"ts":"1"}
    assert updated["執着"]["stats"]["count"] == 81


@pytest.mark.parametrize("change", ["toggle", "edit", "delete"])
def test_pending_pattern_cannot_restore_changed_input(db, matcher, change):
    import psycopg
    admin, service, uid = db
    job = reserve(admin,service,uid)
    old = snapshot(service,job)
    projected = matcher(payload(uid),old["structures"])
    operation = {
        "toggle": "update public.emotions set is_secret=false where id=%s",
        "edit": "update public.emotions set memo='updated' where id=%s",
        "delete": "delete from public.emotions where id=%s",
    }[change]
    admin.execute(operation,[job[0]])
    with pytest.raises(psycopg.errors.SerializationFailure):
        commit(service,job,old["revision"],projected)
    assert not admin.execute("select from public.mymodel_structure_patterns").fetchall()


def test_expired_during_write_rolls_back_both_changes(db, matcher):
    import psycopg
    admin, service, uid = db
    job = reserve(admin,service,uid)
    view = snapshot(service,job)
    desired = matcher(payload(uid),view["structures"])
    # Move only the isolated effect clock during the first write. A failed
    # close of the lease must roll back even a new pattern row.
    admin.execute("""
        create function expire_ingest() returns trigger language plpgsql as $$
        begin
            update emlis_delivery.effects set expires_at=clock_timestamp()-interval '1 second'
                where kind='ingest';
            return new;
        end $$;
        create trigger expire_ingest after insert on public.mymodel_structure_patterns
            for each row execute function expire_ingest();
    """)
    with pytest.raises(psycopg.errors.SerializationFailure):
        commit(service,job,view["revision"],desired)
    assert not admin.execute("select from public.mymodel_structure_patterns").fetchall()
    assert snapshot(service,job) == view


def test_worker_does_not_reapply_after_commit_ack_is_lost(db, matcher, monkeypatch):
    import asyncio
    import sys
    from types import SimpleNamespace
    from ops.cloud_run.live.transport import process_effect

    admin, service, uid = db
    key, _ = reserve(admin,service,uid)
    admin.execute("update emlis_delivery.effects set expires_at=now()-interval '1 minute' where kind='ingest'")
    monkeypatch.syspath_prepend(str(OPS))
    monkeypatch.setitem(sys.modules, "emlis_thread_store", SimpleNamespace(ThreadStoreError=RuntimeError))
    calls = []

    async def rpc(name, args):
        calls.append(name)
        if name == "emlis_cloud_take_effect":
            return service.execute("select public.emlis_cloud_take_effect(%s,%s,%s)",
                                   (args["p_worker_id"],args["p_request_id"],args["p_recover"])).fetchone()[0]
        job = (args["p_input_id"],args["p_token"])
        assert job[0] == str(key)
        if name == "emlis_cloud_pattern_snapshot":
            return snapshot(service,job)
        assert name == "emlis_cloud_pattern_commit"
        assert commit(service,job,args["p_revision"],args["p_structures"])
        raise TimeoutError("synthetic loss after commit")

    worker = SimpleNamespace(_rpc=rpc)
    assert asyncio.run(process_effect(worker,asyncio.Event())) == "uncertain"
    assert asyncio.run(process_effect(worker,asyncio.Event())) == "idle"
    assert calls == ["emlis_cloud_take_effect","emlis_cloud_pattern_snapshot",
                     "emlis_cloud_pattern_commit","emlis_cloud_take_effect"]
    saved = admin.execute("select structures from public.mymodel_structure_patterns").fetchone()[0]
    assert saved["執着"]["stats"]["count"] == 1
