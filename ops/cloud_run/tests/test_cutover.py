"""Serialized, reversible Emlis cutover on synthetic, pre-populated Q3. No hosted DB."""
import asyncio
from contextlib import contextmanager
import importlib
import json
from pathlib import Path
import sys
from uuid import uuid4

import pytest

from cutover_fixture import existing, install_sql, script, switch_sql, READ, WRITE, TRIGGERS
from test_atomic_save import SUBMIT, LOOKUP, execute, data
from test_coexist import model
from test_dispatch import install, process_one, seed, take
from test_initial_job_runtime import candidate
from test_initial_reply_stop import BODY
from test_post_save import sql, TAKE, BEGIN, ATOMIC, SNAPSHOT, COMMIT, queue as aggregate
from test_recovery_model import rows


def controls(db, active):
    entries = rows(db, """select proname,has_function_privilege('service_role',oid,'execute') as server,
        has_function_privilege('anon',oid,'execute') as anon,
        has_function_privilege('authenticated',oid,'execute') as signed,prosecdef
        from pg_proc where pronamespace='public'::regnamespace and proname=any($1::text[])""",
        list(READ + WRITE))
    assert len(entries) == len(READ + WRITE)
    for entry in entries:
        assert entry["server"] is (active or entry["proname"] in READ)
        assert not (entry["anon"] or entry["signed"] or entry["prosecdef"])
    triggers = rows(db, """select tgname,tgenabled from pg_trigger
        where tgrelid in ('public.emlis_input_threads'::regclass,'public.emlis_thread_events'::regclass)
        and not tgisinternal""")
    assert {t["tgname"]:t["tgenabled"] for t in triggers} == {
        **{name:"O" if active else "D" for names in TRIGGERS.values() for name in names},
        "analysis_threads_changed":"O", "analysis_events_changed":"O"}
    assert not rows(db, """select relname from pg_class where relnamespace='recovery_model'::regnamespace
        and relkind='r' and (not relrowsecurity or has_table_privilege('anon',oid,'select')
          or has_table_privilege('authenticated',oid,'select'))""")


def switch(db, *, active, error=None, interrupt=False):
    result = script(db, switch_sql(candidate=active, interrupt=interrupt))
    assert result.get("code") == error, result
    controls(db, not active if error else active)


@contextmanager
def legacy_owner(db):
    """Use the unpatched 840c2559 store and service, including the original answer RPC."""
    from test_emlis_natural_reply_application import _active_application_owner
    from test_emlis_natural_question_application import FINAL
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply

    async def respond(material):
        answered = json.loads(material.material_json).get("current_answers")
        return NaturalReply(FINAL if answered else BODY, "synthetic", material.source_prefix_ref)

    with pytest.MonkeyPatch.context() as patch:
        old = Path(__file__).resolve().parents[3] / "ai/services/ai_inference"
        patch.syspath_prepend(str(old))
        for name in ("emlis_thread_store", "emlis_thread_service"):
            patch.delitem(sys.modules, name)
            module = importlib.import_module(name)
            assert Path(module.__file__) == old / (name + ".py")
        patch.setattr(sys.modules["emlis_thread_store"], "sb_post_rpc", db.rpc)
        owner = _active_application_owner(patch, respond, "paid")
        assert not hasattr(owner, "run_initial_job")
        yield owner


def snapshot(db):
    return {t: rows(db, f"select * from public.{t} order by 1")
            for t in ("emotions", "emlis_input_threads", "emlis_thread_events", "astor_jobs")}


def open_fixture(db):
    existing(db)
    with legacy_owner(db) as owner:
        user, key = seed(db, "free")
        original = asyncio.run(owner.start(user, key))
    assert original["state"] == "COMPLETED"
    rows(db, """insert into public.astor_jobs(job_key,job_type,user_id,priority)
               values('old','snapshot_generate_v1',$1,90)""", user)
    before = snapshot(db)
    assert script(db, install_sql(interrupt=True)).get("code") == "P9922"
    assert not rows(db, "select from pg_namespace where nspname='recovery_model'")
    assert before == snapshot(db)
    # Even an overload would be ambiguous for a named PostgREST call.
    rows(db, "create function public.emlis_queue_aggregate(int) returns int language sql as 'select $1'")
    assert script(db, install_sql()).get("code") == "P9921"
    rows(db, "drop function public.emlis_queue_aggregate(int)")
    result = script(db, install_sql())
    assert "code" not in result, result
    controls(db, True)
    assert before == snapshot(db)
    assert not rows(db, "select from recovery_model.jobs")
    assert not rows(db, "select from recovery_model.effects")
    assert not rows(db, "select from recovery_model.attempt_stages")
    assert take(db) is None and sql(db, TAKE) is None
    return user, key, original


@pytest.fixture(scope="module")
def prepared(candidate):
    return candidate, open_fixture(candidate)


@pytest.mark.parametrize("kind,status", [
    ("send_fcm_push_v1", "queued"), ("send_fcm_push_v1", "running"),
    ("send_fcm_push_v1", "failed"), ("send_web_push_v1", "queued"),
    ("snapshot_generate_v1", "running"),
])
def test_busy_or_uncertain_delivery_blocks_rollback(prepared, kind, status):
    db, (user, _, _) = prepared
    key = ("fcm_push:emotion_log_once:" if kind == "send_fcm_push_v1" else "unrelated:") + str(uuid4())
    rows(db, """insert into public.astor_jobs(job_key,job_type,user_id,status,attempts,max_attempts)
              values($1,$2,$3,$4,1,1)""", key, kind, user, status)
    try:
        switch(db, active=False, error="P9920")
        assert rows(db, "select status from public.astor_jobs where job_key=$1", key) == [{"status":status}]
    finally:
        rows(db, "delete from public.astor_jobs where job_key=$1", key)


def drain(db, user):
    seen = set()
    while job := sql(db, TAKE):
        kind = job["p_kind"]
        assert sql(db, ATOMIC if kind == "ingest" else BEGIN, **job)["user_id"] == user
        assert kind not in seen
        seen.add(kind)
        if kind == "ingest":
            # No matches. Use the same revision and atomic completion as a real worker.
            claim = {k: v for k, v in job.items() if k != "p_kind"}
            snap = sql(db, SNAPSHOT, **claim)
            assert sql(db, COMMIT, **claim, p_revision=snap["revision"], p_structures=snap["structures"])
        else:
            assert aggregate(db, job, user)
    assert seen == {"map","snapshot","ranking","account","global","ingest"}


def test_paid_question_survives_old_new_old_new(prepared, monkeypatch):
    from test_emlis_natural_question_application import THREE
    from test_emlis_q2_application import answer
    db, (prior_user, prior_key, prior) = prepared
    run = asyncio.run
    owner, provider, _ = install(db, monkeypatch)
    assert run(owner.get(prior_user, prior_key))["timeline"] == prior["timeline"]
    req = data(db, "plus")
    req.update(p_submission_id=str(uuid4()), p_fingerprint="b"*64)
    req["p_record"].update(memo=THREE, memo_action="", emotions=["不安"],
                           emotion_details=[{"type":"不安", "strength":"medium"}])
    user, key = req["p_user_id"], req["p_input_id"]
    saved = execute(db, SUBMIT, req)
    assert saved["rows"][0]["result"]["initial_queued"], saved
    switch(db, active=False, error="P9920")
    assert run(process_one(owner)) == "question"
    provider.assert_not_awaited()
    initial = run(owner.get(user, key))
    assert initial["state"] == "AWAITING_ANSWER"
    switch(db, active=False, error="P9920")  # only post-save work remains
    drain(db, user)
    before = snapshot(db)
    switch(db, active=False, interrupt=True, error="P9922")
    assert snapshot(db) == before
    switch(db, active=False)
    assert snapshot(db) == before
    assert execute(db, SUBMIT, req)["code"] == "42501"
    assert execute(db, LOOKUP, req)["rows"][0]["result"]["inserted"]["id"] == key
    assert db.query("select public.emlis_initial_take()", [], "service_role")["code"] == "42501"
    with legacy_owner(db) as old:
        reopened = run(old.get(user, key))
        assert reopened["pending_question"] == initial["pending_question"]
        final = run(answer(old, user, reopened))
        assert final["state"] == "COMPLETED" and final["answer_saved"]
        new_user, new_key = seed(db, "free")
        new = run(old.start(new_user, new_key))
        assert new["state"] == "COMPLETED"
    assert not rows(db, "select from recovery_model.jobs where input_id=$1", new_key)
    switch(db, active=True)
    for u, k, expected in ((prior_user,prior_key,prior),(user,key,final),(new_user,new_key,new)):
        assert run(owner.get(u, k))["timeline"] == expected["timeline"]
    assert execute(db, SUBMIT, {**req,"p_input_id":str(uuid4())})["rows"] == saved["rows"]
    assert take(db) is None and sql(db, TAKE) is None
    assert len(rows(db, "select id from public.emotions where user_id=$1", user)) == 1
    provider.assert_not_awaited()


def test_user_deletion_on_fallback_is_not_undone(prepared, monkeypatch):
    db, _ = prepared
    run = asyncio.run
    owner, provider, _ = install(db, monkeypatch)
    req = data(db, "plus")
    req.update(p_submission_id=str(uuid4()), p_fingerprint="c"*64)
    user, key = req["p_user_id"], req["p_input_id"]
    assert execute(db, SUBMIT, req)["rows"][0]["result"]["initial_queued"]
    assert run(process_one(owner)) == "complete"
    provider.assert_awaited_once()
    drain(db, user)
    saved = run(owner.get(user, key))
    assert rows(db, "select 1 from recovery_model.attempt_stages where thread_id=$1", saved["thread_id"])
    # Existing trigger targets, limited to the fields used on deletion.
    scenario = str(uuid4())
    rows(db, """insert into public.analysis_if_scenario_sets(id,user_id,source_record_refs,storage)
          values($1,$2,jsonb_build_array($3::text),'{}')""", scenario, user, key)
    rows(db, "insert into public.analysis_saved_route_intents(scenario_set_id,storage) values($1,'{}')", scenario)
    rows(db, """insert into public.analysis_map_interpretation_corrections(user_id,target_context)
          values($1,jsonb_build_object('cohort',jsonb_build_array(jsonb_build_object('record_ref',$2::text))))""",
          user, key)
    rows(db, """insert into public.analysis_observed_artifacts(user_id,source_profile,private_evidence)
          values($1,'cumulative.v1',jsonb_build_object('source_record_refs',jsonb_build_array($2::text)))""",
          user, key)
    switch(db, active=False)
    assert db.query("delete from public.emotions where user_id=$1 and id=$2 returning id",
                    [user, key], "service_role")["rows"] == [{"id":key}]
    assert not rows(db, "select from public.analysis_observed_artifacts where user_id=$1", user)
    assert not rows(db, "select from public.analysis_map_interpretation_corrections where user_id=$1", user)
    for table, ident in (("analysis_if_scenario_sets","id"), ("analysis_saved_route_intents","scenario_set_id")):
        assert rows(db, f"select storage,deleted_at is not null as removed from public.{table} where {ident}=$1",
                    scenario) == [{"storage":None,"removed":True}]
    assert not rows(db, "select from public.emlis_input_threads where original_emotion_id=$1", key)
    assert not rows(db, "select from recovery_model.attempt_stages where thread_id=$1", saved["thread_id"])
    assert rows(db, "select fingerprint,input_id from recovery_model.receipts where owner_id=$1",
                user) == [{"fingerprint":None,"input_id":None}]
    assert execute(db, LOOKUP, req)["rows"][0]["result"] == {"conflict":True}
    switch(db, active=True)
    assert execute(db, SUBMIT, req)["rows"][0]["result"] == {"conflict":True}
    assert not rows(db, "select from public.emotions where user_id=$1", user)
    assert take(db) is None and sql(db, TAKE) is None


@pytest.mark.parametrize("outcome", ["accepted", "unknown", "claimed", "failed", "retry", None])
def test_done_parent_requires_device_evidence(prepared, outcome):
    db, (owner, _, _) = prepared
    actor, source = str(uuid4()), str(uuid4())
    rows(db, "insert into auth.users(id) values ($1)", actor)
    rows(db, "insert into public.profiles(id) values ($1)", actor)
    sub, = rows(db, """insert into public.web_push_subscriptions(owner_id,endpoint,p256dh,auth_secret,vapid_key_id)
        values($1,'https://push.invalid/'||gen_random_uuid(),repeat('a',87),repeat('b',22),repeat('c',64))
        returning id""", owner)
    try:
        assert rows(db, "select public.web_push_enqueue_event('follow_request',$1,$2,$3) as ok",
                    source, actor, owner) == [{"ok": True}]
        event, = rows(db, "select id from public.web_push_events where source_id=$1", source)
        key = "web_push:" + event["id"]
        rows(db, "update public.astor_jobs set status='done' where job_key=$1", key)
        if outcome:
            rows(db, """insert into public.web_push_deliveries(event_id,subscription_id,state,claim_id,attempts)
                values($1,$2,$3,gen_random_uuid(),1)""", event["id"], sub["id"], outcome)
        if outcome == "accepted":
            switch(db, active=False)
            switch(db, active=True)
        else:
            switch(db, active=False, error="P9920")
        actual = rows(db, "select state from public.web_push_deliveries where event_id=$1", event["id"])
        assert actual == ([{"state":outcome}] if outcome else [])
    finally:
        # Discard only this synthetic fixture. Never reclassify or resend a real delivery.
        rows(db, """delete from public.astor_jobs where job_key in
             (select 'web_push:'||id::text from public.web_push_events where source_id=$1)""", source)
        rows(db, "delete from public.web_push_events where source_id=$1", source)
        rows(db, "delete from public.web_push_subscriptions where id=$1", sub["id"])
        rows(db, "delete from auth.users where id=$1", actor)
