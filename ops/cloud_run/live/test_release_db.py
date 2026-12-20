"""No URL, test data only. Each test starts its own PostgreSQL 17 cluster."""
from uuid import uuid4

import pytest

from ops.cloud_run.live.release_db import HERE, PINS, RPC, sql
from ops.cloud_run.live.test_initial import person, save
from ops.cloud_run.tests.test_claim_race import sessions  # noqa: F401


@pytest.fixture
def old(sessions, monkeypatch):
    monkeypatch.syspath_prepend(str(HERE.parents[0] / "tests"))
    monkeypatch.syspath_prepend(str(HERE.parents[2] / "ai/tests"))
    from test_cutover_postgres import BOOT, SOURCES, MIGRATIONS, existing_sql, tier_sql
    from ops.cloud_run.recover_db import Db

    sessions.admin.execute("alter role service_role rename to placebo_role")
    sessions.admin.execute("create database rollout")
    admin, worker, client = [sessions.connect("rollout") for _ in range(3)]
    db = Db(admin)
    db.script(BOOT)
    for filename in SOURCES:
        db.script((MIGRATIONS / filename).read_text())
    db.script(tier_sql())
    db.script(existing_sql(native=True))
    db.script("alter table public.myprofile_links add column created_at timestamptz default now()")
    worker.execute("set role service_role")
    uid = person(db)
    admin.execute("insert into public.emotions(user_id,memo) values (%s,'架空の既存入力')", (uid,))
    return admin, worker, client, uid


def unchanged(admin):
    assert admin.execute("""select to_regnamespace('emlis_delivery') is null,
        not exists(select from pg_proc where proname like 'emlis_cloud_%'
              or proname='emlis_keep_aggregate_deadline'),
        not exists(select from pg_trigger where tgname='emlis_keep_aggregate_deadline')""").fetchone() == (
            True, True, True)
    assert admin.execute("select memo from public.emotions").fetchall() == [("架空の既存入力",)]


def test_probe_and_apply(old):
    admin, worker, client, uid = old
    for _ in range(2):
        admin.execute(sql())
        unchanged(admin)
    with admin.transaction():
        admin.execute(sql())
        unchanged(admin)
        admin.execute(sql("install"))
        unchanged(client)
    assert admin.execute("select memo from public.emotions").fetchall() == [("架空の既存入力",)]
    assert not worker.execute("select from emlis_delivery.initial").fetchall()
    assert save(worker, uid)["queued"]


def test_server_only_pause_resume_and_prior_trigger(old):
    import psycopg

    admin, worker, client, uid = old
    old_job = """insert into public.astor_jobs(job_key,job_type,user_id,payload,run_after) values
        ('snapshot:'||%s::text||':global:internal','snapshot_generate_v1',%s,
         '{"trigger":"emotion_submit","debounce_seconds":20}', now()+interval '1 hour') returning run_after"""
    old_update = """update public.astor_jobs set payload=payload,
                 run_after=run_after+interval '1 hour' returning run_after"""
    before = worker.execute(old_job, (uid, uid)).fetchone()[0]
    admin.execute(sql("install"))
    assert worker.execute(old_update).fetchone()[0] == before
    for role in ("anon", "authenticated"):
        client.execute("set role " + role)
        for query in ("select public.emlis_cloud_take(gen_random_uuid(),gen_random_uuid(),false)",
                      "select public.emlis_cloud_schedule('push',gen_random_uuid(),false)",
                      "select * from emlis_delivery.submissions"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                client.execute(query)
        client.execute("reset role")
    enabled = """select count(*) from pg_proc where proname=any(%s)
                 and has_function_privilege('service_role', oid,'execute')"""
    names = [["emlis_cloud_" + k for k in RPC]]
    assert admin.execute(enabled, names).fetchone() == (12,)
    admin.execute(sql("pause"))
    assert admin.execute(enabled, names).fetchone() == (0,)
    after = worker.execute(old_update).fetchone()[0]
    assert (after - before).total_seconds() == 3600
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        save(worker, uid)
    admin.execute(sql("resume"))
    assert admin.execute(enabled, names).fetchone() == (12,)
    assert worker.execute(old_update).fetchone()[0] == after
    assert save(worker, uid)["queued"]
    with pytest.raises(psycopg.errors.RaiseException, match="Unfinished"):
        admin.execute(sql("pause"))
    assert admin.execute(enabled, names).fetchone() == (12,)


def test_job_uncertainty_refuses_pause(old):
    import psycopg

    admin, worker, client, uid = old
    admin.execute(sql("install"))
    ticket = uuid4()
    worker.execute("""insert into emlis_delivery.schedule(job,slot_at,attempt,acquired_at,hold_until)
        values ('push', now(), %s, now(), now()+interval '4 minutes')""", (ticket,))
    with pytest.raises(psycopg.errors.RaiseException, match="Unfinished"):
        admin.execute(sql("pause"))
    worker.execute("""insert into emlis_delivery.push_bundle(user_id,distribution_key,attempt,acquired_at)
                        values (%s,'2026-12-17',%s,now())""", (uid, ticket))
    worker.execute("update emlis_delivery.schedule set finished_at=now()")
    with pytest.raises(psycopg.errors.RaiseException, match="Unfinished"):
        admin.execute(sql("pause"))
    worker.execute("update emlis_delivery.push_bundle set finished_at=now()")
    admin.execute(sql("pause"))
    assert worker.execute("select count(*) from emlis_delivery.push_bundle").fetchone() == (1,)


def test_hostile_default_grant_and_late_failure(old):
    import psycopg

    admin, worker, client, uid = old
    admin.execute("create role outsider")
    admin.execute("alter default privileges in schema public grant execute on functions to outsider")
    for op in ("rehearse", "install"):
        with pytest.raises(psycopg.errors.RaiseException, match="policy mismatch"):
            admin.execute(sql(op))
        unchanged(admin)
    admin.execute("alter default privileges in schema public revoke execute on functions from outsider")
    with pytest.raises(psycopg.errors.DivisionByZero):
        admin.execute(sql("install").replace("notify pgrst,'reload schema';", "perform 1/0;"))
    unchanged(admin)
    # Re-raising, not swallowing, the same SQLSTATE before the last check.
    with pytest.raises(psycopg.Error, match="Injected failure") as fail:
        admin.execute(sql().replace("completed := true;",
                                    "raise exception 'Injected failure' using errcode='P9D01';"))
    assert fail.value.sqlstate == "P9D01"
    unchanged(admin)


def test_refuse_incompatible_state(old):
    import psycopg

    admin, worker, client, uid = old
    admin.execute("revoke insert on public.friend_emotion_feed from service_role")
    with pytest.raises(psycopg.errors.RaiseException, match="friend_emotion_feed"):
        admin.execute(sql())
    unchanged(admin)
    admin.execute("grant insert on public.friend_emotion_feed to service_role")
    admin.execute("alter table public.friend_emotion_feed disable trigger web_push_from_emotion_log")
    with pytest.raises(psycopg.errors.RaiseException, match="Missing dependency"):
        admin.execute(sql())
    unchanged(admin)
    admin.execute("alter table public.friend_emotion_feed enable trigger web_push_from_emotion_log")
    admin.execute("create function public.emlis_cloud_take() returns int language sql as $$select 7$$")
    with pytest.raises(psycopg.errors.RaiseException, match="Conflicting"):
        admin.execute(sql())
    assert admin.execute("select public.emlis_cloud_take()").fetchone() == (7,)
    admin.execute("drop function public.emlis_cloud_take()")
    unchanged(admin)


def test_inflight_writer_and_drain(old):
    import psycopg

    admin, worker, client, uid = old
    with worker.transaction():
        worker.execute("update public.astor_jobs set status='running' where false")
        for op in ("rehearse", "install"):
            with pytest.raises(psycopg.errors.LockNotAvailable):
                admin.execute(sql(op))
            unchanged(admin)
    worker.execute("""insert into public.astor_jobs(job_key,job_type,user_id,status)
                      values ('active','test',%s,'running')""", (uid,))
    with pytest.raises(psycopg.errors.RaiseException, match="Drain"):
        admin.execute(sql("install"))
    unchanged(admin)
    admin.execute(sql())
    unchanged(admin)
    assert worker.execute("select status from public.astor_jobs").fetchall() == [("running",)]


def test_pin_and_mode_guards(monkeypatch):
    assert len(PINS) == 8 and len(RPC) == 12
    assert "notify pgrst" not in sql()
    assert sql("install").count("notify pgrst") == 1
    assert all("\ncommit;" not in sql(mode).lower() for mode in ("install", "rehearse"))
    with pytest.raises(ValueError):
        sql("other")
    monkeypatch.setitem(PINS, "cron/bundle.sql", "0" * 64)
    with pytest.raises(ValueError, match="Review changed"):
        sql()


def test_stage_with_old_app_and_default_grants(old):
    import psycopg

    admin, worker, client, uid = old
    # Simulate the Supabase owner. Explicit grants let a non-superuser exercise
    # the whole staged DDL; public defaults deliberately include both clients.
    admin.execute("""
        create role postgres bypassrls;
        grant create on database rollout to postgres;
        grant usage,create on schema public to postgres;
        grant usage on schema auth,moderation_internal to postgres;
        grant references on auth.users to postgres;
        grant select,insert,update,delete,references on all tables in schema public to postgres;
        alter table public.astor_jobs owner to postgres;
        alter default privileges for role postgres in schema public
            grant execute on functions to anon,authenticated,service_role;
    """)
    admin.execute("set role postgres")
    insert_job = """insert into public.astor_jobs(job_key,job_type,user_id,payload,status,run_after) values
        ('snapshot:'||%s::text||':global:internal','snapshot_generate_v1',%s,
         '{"trigger":"emotion_submit","debounce_seconds":20}','queued', now()) returning run_after"""
    original = worker.execute(insert_job, (uid, uid)).fetchone()[0]
    worker.execute("""insert into public.astor_jobs(job_key,job_type,user_id,status)
                      values ('active','test',%s,'running')""", (uid,))
    old_acl = """select relname,relacl from pg_class where relnamespace='public'::regnamespace
                 order by relname"""
    prior = admin.execute(old_acl).fetchall()
    admin.execute(sql())
    unchanged(admin)
    with admin.transaction():
        admin.execute(sql("stage"))
        unchanged(client)
    assert admin.execute(old_acl).fetchall() == prior
    assert worker.execute("select status from public.astor_jobs where job_key='active'").fetchone() == ("running",)
    inspect = """select count(*),count(*) filter(where
                 has_function_privilege('service_role',oid,'execute')
                 or has_function_privilege('anon',oid,'execute')
                 or has_function_privilege('authenticated',oid,'execute'))
                 from pg_proc where proname=any(%s)"""
    names = [["emlis_cloud_" + k for k in RPC]]
    trigger = """select tgenabled from pg_trigger where tgrelid='public.astor_jobs'::regclass
               and tgname='emlis_keep_aggregate_deadline'"""
    assert admin.execute(inspect, names).fetchone() == (12, 0)
    assert admin.execute(trigger).fetchone() == ("D",)
    with pytest.raises(psycopg.errors.RaiseException, match="Conflicting"):
        admin.execute(sql("stage"))
    with pytest.raises(psycopg.errors.RaiseException, match="Drain"):
        admin.execute(sql("resume"))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        save(worker, uid)
    # Old application writes, queue updates and running work all continue.
    worker.execute("insert into public.emotions(user_id,memo) values (%s,'架空の旧経路入力')", (uid,))
    assert worker.execute("select count(*) from public.emotions").fetchone() == (2,)
    worker.execute("update public.astor_jobs set status='done' where job_key='active'")
    updated = worker.execute("""update public.astor_jobs set payload=payload,
                 run_after=run_after+interval '1 hour' where status='queued' returning run_after""").fetchone()[0]
    assert (updated-original).total_seconds() == 3600
    for name in ("initial", "submissions", "effects", "native", "schedule", "push_bundle"):
        assert not worker.execute("select from emlis_delivery." + name).fetchall()
    admin.execute(sql("resume"))
    assert admin.execute(inspect, names).fetchone() == (12, 12)
    assert admin.execute(trigger).fetchone() == ("O",)
    admin.execute(sql("pause"))
    assert admin.execute(inspect, names).fetchone() == (12, 0)
    assert admin.execute(trigger).fetchone() == ("D",)
    admin.execute(sql("resume"))
    assert save(worker, uid)["queued"]
