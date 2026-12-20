"""Exercise handoff checks only on a throwaway local PostgreSQL cluster."""
from uuid import uuid4

import psycopg
import pytest

from ops.cloud_run.live.release_db import HERE, sql
from ops.cloud_run.live.test_release_db import old, sessions  # noqa: F401


def snapshot(admin):
    with admin.transaction():
        admin.execute("set transaction read only")
        cursor = admin.execute((HERE / "handoff_snapshot.sql").read_text())
        return dict(zip([col.name for col in cursor.description],cursor.fetchone(),strict=True))


def test_switch(old):
    admin,worker,client,uid = old
    admin.execute(sql("stage"))
    result = snapshot(admin)
    assert result["source_sha256"] == "0d946f7ca2de2a295f6ba4e5d27af12a64eeb2fb2c024caef90f4867c16bb430"
    assert result["routines"] == 13 and result["aggregate_trigger"] == "D"
    for key,val in result.items():
        if key not in ("routines","aggregate_trigger","source_sha256"):
            assert val == 0
    admin.execute(sql("resume"))
    active = snapshot(admin)
    assert active == {**result,"server_access":12,"aggregate_trigger":"O"}
    admin.execute(sql("pause"))
    assert snapshot(admin) == result


def test_uncertain(old):
    admin,worker,client,uid = old
    admin.execute(sql("install"))
    admin.execute("""insert into public.astor_jobs(job_key,job_type,user_id,status,run_after)
                   values('processing','test',%s,'running',now()),('later','test',%s,'queued',now()+interval '1 hour'),
                         ('due','test',%s,'queued',now()-interval '1 hour')""",[uid]*3)
    ticket=uuid4()
    admin.execute("""insert into emlis_delivery.schedule(job,slot_at,attempt,acquired_at,hold_until)
                    values('push',now(),%s,now(),now()+interval '4 minutes')""",[ticket])
    admin.execute("""insert into emlis_delivery.push_bundle(user_id,distribution_key,attempt,acquired_at)
                    values(%s,'2026-12-17',%s,now())""",[uid,ticket])
    result = snapshot(admin)
    assert all(result[k]==1 for k in ("running","deferred","due","slots_unconfirmed","bundles_unconfirmed"))
    assert str(uid) not in str(result) and str(ticket) not in str(result)
    admin.execute("update emlis_delivery.schedule set finished_at=now()")
    again=snapshot(admin)
    assert again == {**result,"slots_unconfirmed":0}


def test_uncertain_native_unbounded_by_failure_window(old):
    admin, worker, client, uid = old
    admin.execute(sql("stage"))
    admin.execute("""insert into public.astor_jobs(job_key,job_type,user_id,status,last_error,updated_at)
                  values('one','send_fcm_push_v1',%s,'failed','native_dispatch_unconfirmed',now()-interval '2 days'),
                        ('two','send_fcm_push_v1',%s,'running','native_dispatch_unconfirmed',now()),
                        ('other','send_fcm_push_v1',%s,'failed','other',now())""", [uid]*3)
    result = snapshot(admin)
    assert result["native_unconfirmed"] == 2 and result["failed_24h"] == 1
    admin.execute("update public.astor_jobs set last_error=null, status='done' where job_key='two'")
    assert snapshot(admin)["native_unconfirmed"] == 1


def test_marker_after_clean_snapshot_blocks_both_directions(old):
    admin, worker, _, uid = old
    admin.execute(sql("stage"))
    worker.execute("""insert into public.astor_jobs(job_key,job_type,user_id,status,run_after)
                      values ('later','snapshot_generate_v1',%s,'queued',now()+interval '1 day')""", (uid,))
    for action, grants, trigger in (("resume", 0, "D"), ("pause", 12, "O")):
        clean = snapshot(admin)
        assert clean["native_unconfirmed"] == 0 and clean["deferred"] == 1
        assert (clean["server_access"], clean["aggregate_trigger"]) == (grants, trigger)
        # A separate worker records an uncertain outcome after the operator's
        # sample. This job has no matching row in the new notification ledger.
        worker.execute("""insert into public.astor_jobs(job_key,job_type,user_id,status,last_error,updated_at)
                          values (%s,'send_fcm_push_v1',%s,'failed','native_dispatch_unconfirmed',
                                  now()-interval '2 days')""", (action, uid))
        with pytest.raises(psycopg.errors.RaiseException, match="Unconfirmed native delivery"):
            admin.execute(sql(action))
        assert snapshot(admin) == {**clean, "native_unconfirmed": 1}
        # Simulate a separately confirmed receipt. The transition itself must
        # neither retry the delivery nor clear its marker.
        worker.execute("""update public.astor_jobs set status='done', last_error=null
                          where job_key=%s and last_error='native_dispatch_unconfirmed'""", (action,))
        admin.execute(sql(action))
    final = snapshot(admin)
    assert final["deferred"] == 1 and final["server_access"] == 0 and final["aggregate_trigger"] == "D"


def test_marker_blocks_immediate_install_but_not_staging(old):
    admin, worker, _, uid = old
    worker.execute("""insert into public.astor_jobs(job_key,job_type,user_id,status,last_error)
                      values ('ambiguous','send_fcm_push_v1',%s,'done','native_dispatch_unconfirmed')""",
                   (uid,))
    with pytest.raises(psycopg.errors.RaiseException, match="Unconfirmed native delivery"):
        admin.execute(sql("install"))
    assert admin.execute("select to_regnamespace('emlis_delivery') is null").fetchone() == (True,)
    admin.execute(sql("stage"))
    closed = snapshot(admin)
    assert closed["native_unconfirmed"] == 1 and closed["server_access"] == 0


def review(db, digest=None):
    from ops.cloud_run.live.release_db import web_review
    with db.transaction():
        db.execute("set transaction read only")
        cursor = db.execute(web_review(digest))
        return dict(zip([c.name for c in cursor.description], cursor.fetchone(), strict=True))


def pruned(db, uid):
    db.execute("""insert into public.astor_jobs(job_type,job_key,user_id,payload,status,
                      attempts,max_attempts,created_at,started_at,finished_at,run_after,updated_at)
                  select 'send_web_push_v1','web_push:'||id::text,%s,jsonb_build_object('event_id',id),
                         'done',case when n=1 then 2 else 1 end,5,t,t,t,t,t
                  from (select n,gen_random_uuid() as id,
                            timestamptz '2026-12-10 10:00:00+09'+n*interval '1 hour' as t
                        from generate_series(1,5) n) as x""", (uid,))


def test_review_is_optional_only_for_the_unchanged_set(old):
    admin, worker, client, uid = old
    admin.execute(sql("stage"))
    assert review(admin)["web_handoff_ok"]
    pruned(worker, uid)
    before = review(admin)
    digest = before["review_digest"]
    assert digest and before["blocked"] and not before["web_handoff_ok"]
    assert before["old_done_without_receipt"] == before["mismatched_jobs"] == 5
    assert str(uid) not in str(before)
    for action, access in [("resume", 0), ("pause", 12)]:
        for value in (None, "0"*64):
            with pytest.raises(psycopg.errors.RaiseException, match="Web Push"):
                admin.execute(sql(action, reviewed=value))
            assert snapshot(admin)["server_access"] == access
        admin.execute("set timezone to 'America/Los_Angeles'")
        assert review(admin, digest) == dict(before, web_handoff_ok=True)
        admin.execute(sql(action, reviewed=digest))
        assert review(admin) == before
    assert worker.execute("select count(*) from public.astor_jobs where status='done'").fetchone() == (5,)
    assert not worker.execute("select from public.web_push_deliveries").fetchall()
    # A replacement with the same count, shape and dates does not match the review.
    worker.execute("""with changed as (select gen_random_uuid() as id)
        update public.astor_jobs set job_key='web_push:'||id::text, payload=jsonb_build_object('event_id',id)
        from changed where attempts=2""")
    changed = review(admin, digest)
    assert changed["consistent"] and changed["review_digest"] != digest and not changed["web_handoff_ok"]
    with pytest.raises(psycopg.errors.RaiseException, match="Web Push"):
        admin.execute(sql("resume", reviewed=digest))
    # Even disappearance of all five cannot reuse a previous decision.
    admin.execute("delete from public.astor_jobs")
    assert not review(admin, digest)["web_handoff_ok"]


def test_new_web_delivery_must_be_confirmed_and_locked(old):
    admin, worker, client, uid = old
    admin.execute(sql("stage"))
    pruned(worker, uid)
    digest = review(admin)["review_digest"]
    event, device = uuid4(), uuid4()
    worker.execute("""insert into public.web_push_subscriptions
        (id,owner_id,endpoint,p256dh,auth_secret,vapid_key_id,registered_at)
        values(%s,%s,'https://example.invalid/mock',repeat('a',87),repeat('b',22),repeat('c',64),
               now()-interval '2 hours')""", (device, uid))
    worker.execute("""insert into public.web_push_events(id,owner_id,actor_id,kind,source_id)
        values (%s,%s,%s,'follow_request',gen_random_uuid())""", (event, uid, uid))
    worker.execute("""insert into public.astor_jobs(job_key,job_type,user_id,status,payload)
        values ('web_push:'||%s::text,'send_web_push_v1',%s,'done',jsonb_build_object('event_id',%s::uuid))""",
                   (event, uid, event))
    query = sql("resume", reviewed=digest)
    for state in (None, "claimed", "retry", "failed", "unknown"):
        if state:
            worker.execute("""insert into public.web_push_deliveries
                (event_id,subscription_id,state,claim_id,attempts) values(%s,%s,%s,gen_random_uuid(),1)
                on conflict (event_id,subscription_id) do update set state=excluded.state""",
                           (event, device, state))
        assert not review(admin, digest)["web_handoff_ok"]
        with pytest.raises(psycopg.errors.RaiseException, match="Web Push"):
            admin.execute(query)
        assert snapshot(admin)["server_access"] == 0
    worker.execute("update public.web_push_deliveries set state='accepted'")
    assert review(admin, digest)["web_handoff_ok"]
    worker.execute("update public.astor_jobs set last_error='web_push_finish_unconfirmed' where job_key=%s",
                   ("web_push:" + str(event),))
    with pytest.raises(psycopg.errors.RaiseException, match="Web Push"):
        admin.execute(query)
    worker.execute("update public.astor_jobs set last_error=null where job_key=%s", ("web_push:" + str(event),))
    for table in ("web_push_events", "web_push_deliveries", "web_push_subscriptions"):
        with worker.transaction():
            worker.execute("lock table public." + table + " in row exclusive mode")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                admin.execute(query)
    admin.execute(query)
    worker.execute("update public.web_push_deliveries set state='unknown'")
    with pytest.raises(psycopg.errors.RaiseException, match="Web Push"):
        admin.execute(sql("pause", reviewed=digest))
    assert snapshot(admin)["server_access"] == 12


def test_review_scope_and_visibility(old):
    admin, worker, client, uid = old
    pruned(worker, uid)
    digest = review(admin)["review_digest"]
    assert digest
    admin.execute("""grant select on public.astor_jobs,public.web_push_events,public.web_push_subscriptions,
                  public.web_push_deliveries to authenticated""")
    client.execute("set role authenticated")
    filtered = review(client, digest)
    assert filtered["filtered"] and not filtered["review_digest"] and not filtered["web_handoff_ok"]
    with pytest.raises(psycopg.errors.RaiseException, match="Web Push"):
        admin.execute(sql("install"))
    admin.execute(sql("stage"))
    for mutation in ("updated_at='2026-12-14 00:00:00+09'", "attempts=2", "last_error='uncertain'",
                     "created_at='2026-12-09 23:59:59+09'", "status='queued'"):
        with admin.transaction(force_rollback=True):
            admin.execute("update public.astor_jobs set " + mutation)
            assert not review(admin)["review_digest"]
            with pytest.raises(psycopg.errors.RaiseException, match="Web Push"):
                admin.execute(sql("resume", reviewed=digest))
    for mode in ("stage", "rehearse", "install"):
        with pytest.raises(ValueError):
            sql(mode, reviewed=digest)
    for bad in ("", "g"*64, digest + "'", "A"*64, digest + "\n"):
        with pytest.raises(ValueError):
            sql("resume", reviewed=bad)


def test_new_due_or_unrecognized_jobs_and_stale_snapshot(old):
    admin, worker, _, uid = old
    admin.execute(sql("stage"))
    admin.execute("alter table public.astor_jobs alter column run_after drop not null")
    admin.execute("alter table public.astor_jobs drop constraint astor_jobs_status_check")
    for action, access in [("resume", 0), ("pause", 12)]:
        assert snapshot(admin)["due"] == 0
        with admin.transaction():
            admin.execute("set transaction isolation level repeatable read")
            admin.execute("select count(*) from public.astor_jobs")
            worker.execute("""insert into public.astor_jobs(job_key,job_type,user_id,run_after)
                              values('due','test',%s,now())""", (uid,))
            with pytest.raises(psycopg.errors.RaiseException, match="fresh"):
                admin.execute(sql(action))
        for update in ("run_after=now()", "run_after=null", "run_after='infinity'", "status='new_state'"):
            worker.execute("update public.astor_jobs set " + update)
            with pytest.raises(psycopg.errors.RaiseException, match="Drain"):
                admin.execute(sql(action))
            assert snapshot(admin)["server_access"] == access
        worker.execute("update public.astor_jobs set status='queued',run_after=now()+interval '1 hour'")
        admin.execute(sql(action))
        assert snapshot(admin)["deferred"] == 1
        admin.execute("delete from public.astor_jobs")
