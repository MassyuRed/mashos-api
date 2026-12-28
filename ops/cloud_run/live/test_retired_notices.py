"""Run the handoff's real notification query against an isolated queue."""
from ops.cloud_run.live.release_db import HERE
from ops.cloud_run.live.test_release_db import old, sessions  # noqa: F401


def test_only_terminal_direct_or_validated_unregistered_is_retired(old):
    conn, _, _, uid = old
    conn.execute("create schema emlis_delivery")
    conn.execute("create table emlis_delivery.native(job_key text primary key, dispatched_at timestamptz)")
    conn.execute("insert into emlis_delivery.native values ('missing',now())")
    for key, job, status, dispatched, attempts, code in [
        ('expired', 'send_fcm_push_v1', 'failed', True, 1, 'native_fcm_unregistered'),
        ('verified', 'send_fcm_push_v1', 'failed', True, 1, 'old:validation_unregistered'),
        ('uncertain', 'send_fcm_push_v1', 'failed', True, 1, 'native_dispatch_unconfirmed'),
        ('other', 'send_fcm_push_v1', 'failed', True, 1, 'http_404'),
        ('web', 'send_web_push_v1', 'failed', True, 1, 'native_fcm_unregistered'),
        ('unspent', 'send_fcm_push_v1', 'failed', False, 1, 'native_fcm_unregistered'),
        ('retry', 'send_fcm_push_v1', 'failed', True, 0, 'native_fcm_unregistered'),
        ('unknown', 'send_fcm_push_v1', 'failed', True, 1, None),
        ('done', 'send_fcm_push_v1', 'done', True, 1, None),
    ]:
        conn.execute("insert into emlis_delivery.native values (%s,case when %s then now() end)", [key, dispatched])
        conn.execute("""insert into public.astor_jobs
                  (job_key,job_type,user_id,status,attempts,max_attempts,last_error,updated_at,run_after)
                  values(%s,%s,%s,%s,%s,1,%s,now(),now())""",[key,job,uid,status,attempts,code])
    conn.execute("delete from emlis_delivery.native where job_key = 'verified'")
    script = (HERE / 'handoff_snapshot.sql').read_text()
    result = conn.execute("with expired_fcm as (" + script.split("), expired_fcm as (")[1].split("), grants as (")[0]
        + ") select " + script.split("as effects_open,")[1].split("as failed_24h_for_review")[0] +
        ", queue.failed_24h from queue").fetchone()
    assert result == (7, 1, 6, 8)
