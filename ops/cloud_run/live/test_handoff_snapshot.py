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
