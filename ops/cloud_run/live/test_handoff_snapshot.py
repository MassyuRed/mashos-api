"""Exercise the read-only handoff query only on a throwaway local PostgreSQL cluster."""
from ops.cloud_run.live.release_db import HERE, sql
from ops.cloud_run.live.test_release_db import old, sessions  # noqa: F401
from uuid import uuid4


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
