"""No send. Check the actual feed/Web triggers and the one-use FCM permit."""
import json
from uuid import uuid4

import pytest

from ops.cloud_run.live.test_initial import app, draft, person, sessions  # noqa: F401


def register(db, uid, *, push=True):
    viewer = person(db)
    db.conn.execute("update public.profiles set push_enabled=%s where id=%s", [push, viewer])
    db.conn.execute("insert into public.myprofile_links(viewer_user_id,owner_user_id) values(%s,%s)", [viewer, uid])
    db.conn.execute("""insert into public.web_push_subscriptions(owner_id,endpoint,p256dh,auth_secret,vapid_key_id)
        values(%s,%s,repeat('a',87),repeat('b',22),repeat('c',64))""",
        [viewer, "https://synthetic.invalid/" + str(viewer)])
    return viewer


def submit(conn, uid, *, notify=True, insight=False):
    record = {**draft(), "notify_followers": notify, "memo": "not-in-feed"}
    record["emotion_details"][0]["extra"] = "must-not-leak"
    if insight:
        record["emotions"] = ["自己理解"]
        record["emotion_details"][0]["type"] = "自己理解"
    key = uuid4()
    response, = conn.execute("select public.emlis_cloud_save(%s,%s,%s,null,null,false)",
                             [uid, key, json.dumps(record)]).fetchone()
    assert response["queued"]
    return key


def take(conn):
    return conn.execute("select public.emlis_cloud_take_effect(%s,%s,false)", [uuid4(),uuid4()]).fetchone()[0]


def reserve(conn, item):
    return conn.execute("select public.emlis_cloud_notify(%s,%s,true)",
                        [item["p_input_id"],item["p_token"]]).fetchone()[0]


def test_permission_and_once(app):
    import psycopg

    db, first, other = app
    uid = person(db)
    viewer = register(db, uid)
    muted = register(db, uid)
    disabled = register(db, uid, push=False)
    denied = register(db, uid)
    blocked = register(db, uid)
    key = submit(first, uid)
    register(db, uid)  # Joined too late to receive this input.
    assert take(first)["p_kind"] == "map"
    assignment = take(first)
    assert assignment["p_kind"] == "notify"
    assert "not-in-feed" not in str(assignment)
    db.conn.execute("""insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled)
                     values(%s,%s,false)""",[muted,uid])
    db.conn.execute("""insert into public.follow_author_visibility_overrides(
                        author_user_id,follower_user_id,can_receive_emotion_notifications)
                        values(%s,%s,false)""", [uid,denied])
    db.conn.execute("insert into public.user_blocks(blocker_user_id,blocked_user_id) values(%s,%s)", [blocked,uid])
    assert set(reserve(other, assignment)) == {str(viewer), str(disabled)}
    with pytest.raises(psycopg.errors.SerializationFailure):
        reserve(first, assignment)
    rows = first.execute("select viewer_user_id,items from public.friend_emotion_feed").fetchall()
    assert {row[0] for row in rows} == {viewer,disabled}
    assert all(row[1] == draft()["emotion_details"] for row in rows)
    assert first.execute("select owner_id,source_id from public.web_push_events").fetchall()==[(viewer,key)]
    queue = first.execute("select job_type,payload from public.astor_jobs").fetchall()
    assert len(queue)==4 and "not-in-feed" not in str(queue) and "must-not-leak" not in str(queue)
    job, stamp = first.execute("""update public.astor_jobs set status='running',attempts=1,worker_id='a'
        where job_type='send_fcm_push_v1' returning job_key,updated_at""").fetchone()
    check = "select public.emlis_cloud_dispatch(%s,%s,%s,%s,%s)"
    assert other.execute(check,[job,'b',stamp,uid,viewer]).fetchone() == (False,)
    assert first.execute(check,[job,'a',stamp,uid,viewer]).fetchone() == (True,)
    assert other.execute(check,[job,'a',stamp,uid,viewer]).fetchone() == (False,)


def test_opt_out_stop_and_edit(app):
    import psycopg

    db, first, other = app
    uid = person(db)
    register(db,uid)
    key = submit(first,uid)
    assert take(first)["p_kind"] == "map"
    original = take(first)
    db.conn.execute("update emlis_delivery.effects set expires_at=now()-interval '1 second' where kind='notify'")
    recovered = take(other)
    assert recovered["p_kind"]=="notify" and recovered["p_token"]!=original["p_token"]
    with pytest.raises(psycopg.errors.SerializationFailure):
        reserve(first,original)
    db.conn.execute("update public.emotions set memo='edited' where id=%s",[key])
    with pytest.raises(psycopg.errors.SerializationFailure):
        reserve(other,recovered)
    submit(first,uid,notify=False)
    submit(first,uid,insight=True)
    assert first.execute("select count(*) from emlis_delivery.effects where kind='notify'").fetchone() == (1,)
    assert not first.execute("select from public.friend_emotion_feed").fetchall()
    assert not first.execute("select from public.astor_jobs").fetchall()


def test_follow_up_registration_and_fanout_rollback(app):
    import psycopg

    db, first, other = app
    uid = person(db)
    register(db, uid)
    # A registration failure cannot leave a saved diary with no worker.
    db.conn.execute("""create function reject_followup() returns trigger language plpgsql as $$
        begin raise exception 'injected'; end $$;
        create trigger reject_effect before insert on emlis_delivery.effects
            for each row when (new.kind='notify') execute function reject_followup();""")
    with pytest.raises(psycopg.errors.RaiseException):
        submit(first,uid)
    for table in ("public.emotions","emlis_delivery.initial","emlis_delivery.effects"):
        assert not db.conn.execute("select from " + table).fetchall()
    db.conn.execute("drop trigger reject_effect on emlis_delivery.effects")
    submit(first,uid)
    assert take(first)["p_kind"] == "map"
    item = take(first)
    # Simulate a missing native reservation after the Web trigger has run.
    db.conn.execute("""create trigger reject_native before insert on emlis_delivery.native
        for each row execute function reject_followup()""")
    with pytest.raises(psycopg.errors.RaiseException):
        reserve(first,item)
    for table in ("public.web_push_events","public.friend_emotion_feed","public.astor_jobs"):
        assert not db.conn.execute("select from " + table).fetchall()
    db.conn.execute("drop trigger reject_native on emlis_delivery.native")
    assert len(reserve(other,item))==1


def test_worker_lost_ack_and_new_mute(app, monkeypatch):
    import asyncio
    import sys
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from ops.cloud_run.live.transport import process_effect

    db, first, other = app
    uid = person(db)
    viewer = register(db, uid)
    submit(first, uid)
    db.conn.execute("update emlis_delivery.effects set state='done' where kind<>'notify'")
    api = SimpleNamespace(FRIEND_EMOTION_FEED_TABLE="friend_emotion_feed",
                          EMOTION_NOTIFICATION_SETTINGS_READ_TABLE="emotion_notification_settings",
                          FCM_PUSH_ENABLED=True, FCM_PUSH_QUEUE_ENABLED=True,
                          _invalidate_emotion_log_receiver_caches=AsyncMock())
    feed = SimpleNamespace(ASTOR_WORKER_QUEUE_ENABLED=True, ASTOR_EMOTION_LOG_FEED_ENQUEUE_ENABLED=True)
    monkeypatch.setitem(sys.modules,"api_emotion_submit",api)
    monkeypatch.setitem(sys.modules,"astor_emotion_log_feed_enqueue",feed)
    monkeypatch.setitem(sys.modules,"emlis_thread_store",SimpleNamespace(ThreadStoreError=RuntimeError))
    invocations = []

    async def rpc(name,args):
        invocations.append(name)
        if name=="emlis_cloud_take_effect":
            return first.execute("select public.emlis_cloud_take_effect(%s,%s,%s)",
                          [args["p_worker_id"],args["p_request_id"],args["p_recover"]]).fetchone()[0]
        assert name=="emlis_cloud_notify" and args["p_push"]
        assert reserve(other,args) == [str(viewer)]
        raise TimeoutError("injected after commit")

    worker = SimpleNamespace(_rpc=rpc)
    with pytest.raises(TimeoutError):
        asyncio.run(process_effect(worker,asyncio.Event()))
    assert asyncio.run(process_effect(worker,asyncio.Event()))=="idle"
    assert invocations.count("emlis_cloud_notify")==1
    assert first.execute("select count(*) from emlis_delivery.native").fetchone()==(1,)
    assert first.execute("select count(*) from public.web_push_events").fetchone()==(1,)
    first.execute("""update public.astor_jobs set status='running',worker_id='a',attempts=1
                  where job_type='send_fcm_push_v1'""")
    db.conn.execute("""insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled)
                     values(%s,%s,false)""",[viewer,viewer])
    assert first.execute("""select public.emlis_cloud_dispatch(job_key,worker_id,updated_at,user_id,%s)
                         from public.astor_jobs where job_type='send_fcm_push_v1'""",
                         [viewer]).fetchone() == (False,)
