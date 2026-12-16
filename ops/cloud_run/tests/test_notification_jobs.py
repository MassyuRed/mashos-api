"""Notification transactions with real pinned follow checks and Web Push trigger."""
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

import pytest

from notification_fixture import existing_notifications_sql
from test_aggregate_jobs import queue
from test_atomic_save import data, execute, SAVE
from test_recovery_model import model, rows


@pytest.fixture(scope="module")
def with_feed(queue):
    sql = existing_notifications_sql() + "\n" + Path(__file__).with_name("notification_jobs.sql").read_text()
    queue.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
    queue.proc.stdin.flush()
    result = json.loads(queue.proc.stdout.readline())
    assert "code" not in result, result
    return queue


@pytest.fixture
def db(with_feed):
    rows(with_feed, "begin")
    try:
        yield with_feed
    finally:
        rows(with_feed, "rollback")


def follow(db, owner, *, enabled=True):
    viewer = str(uuid4())
    rows(db, "insert into auth.users values ($1)", viewer)
    rows(db, "insert into public.profiles(id,subscription_tier,push_enabled) values ($1,'free',$2)", viewer, enabled)
    rows(db, "insert into public.myprofile_links values ($1,$2)", viewer, owner)
    rows(db, """insert into public.web_push_subscriptions(owner_id,endpoint,p256dh,auth_secret,vapid_key_id)
        values ($1,'https://synthetic.invalid/'||$1::uuid,repeat('a',87),repeat('b',22),repeat('c',64))""", viewer)
    return {"viewer_user_id": viewer, "push_enabled": True}


def claim(db, *, stamp="2026-12-16T03:04:05.123456Z", secret=False, atomic=True):
    request = data(db, "plus")
    owner, key = request["p_user_id"], request["p_input_id"]
    request["p_record"].update(notify_followers=True, created_at=stamp, is_secret=secret,
        memo="synthetic_private_739", emotion_details=[{"type": "平穏", "strength": "medium", "memo": "synthetic_private_739"}])
    result = execute(db, SAVE, request)
    assert "code" not in result, result
    rows(db, "update public.profiles set display_name='架空' where id=$1", owner)
    rows(db, "update recovery_model.effects set available_at=now()+interval '1 hour' where kind<>'notify'")
    task = rows(db, "select public.emlis_effect_take() as task")[0]["task"]
    assert task["p_input_id"] == key and task["p_kind"] == "notify"
    suffix = "_atomic" if atomic else ""
    assert rows(db, f"select public.emlis_effect_begin{suffix}($1,'notify',$2) as material",
                key, task["p_token"])[0]["material"]
    return owner, key, task["p_token"]


def reserve(db, key, token, recipients):
    result = db.query("select public.emlis_queue_notification($1,$2,$3) as ok",
                      [key, token, json.dumps(recipients)], "service_role", error_message=True)
    assert "code" not in result, result
    return result["rows"][0]["ok"]


def status(db, key):
    return rows(db, "select state from recovery_model.effects where kind='notify' and input_id=$1", key)[0]["state"]


def test_one_transaction_and_replay(db):
    rows(db, "set local timezone='Asia/Tokyo'")
    owner, key, token = claim(db)
    recipient = follow(db, owner)
    viewer = recipient["viewer_user_id"]
    assert reserve(db, key, token, [recipient])
    assert not reserve(db, key, token, [recipient])
    assert status(db, key) == "queued"
    assert rows(db, """select owner_name,items,created_at='2026-12-16 03:04:05.123456+00'::timestamptz as same
        from public.friend_emotion_feed""") == [
        {"owner_name": "架空", "items": [{"type": "平穏", "strength": "medium"}], "same": True}]
    assert rows(db, "select owner_id,actor_id,kind,source_id from public.web_push_events") == [
        {"owner_id": viewer, "actor_id": owner, "kind": "emotion_log", "source_id": key}]
    jobs = rows(db, "select * from public.astor_jobs")
    assert len(jobs) == 3 and "synthetic_private" not in str(jobs)
    push = next(j for j in jobs if j["job_type"] == "send_fcm_push_v1")
    digest = sha256(f"{owner}:{key}:{viewer}".encode()).hexdigest()
    assert push["job_key"] == f"fcm_push:emotion_log_once:{digest}"
    assert (push["user_id"], push["status"], push["max_attempts"]) == (owner, "queued", 1)
    assert push["payload"]["body"] == "架空さんが『平穏（中）』を入力しました"
    assert push["payload"]["recipient_user_ids"] == [viewer]


@pytest.mark.parametrize("reason", ["sender", "global", "muted", "block", "reverse_block", "unfollow"])
def test_authority_rechecked_and_selection_exact(db, reason):
    owner, key, token = claim(db)
    recipient = follow(db, owner)
    viewer = recipient["viewer_user_id"]
    if reason == "sender":
        rows(db, """insert into public.follow_author_visibility_overrides
            (author_user_id,follower_user_id,can_receive_emotion_notifications) values ($1,$2,false)""", owner, viewer)
    elif reason in ("global", "muted"):
        rows(db, """insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled)
            values ($1,$2,false)""", viewer, viewer if reason == "global" else owner)
    elif reason == "unfollow":
        rows(db, "delete from public.myprofile_links where viewer_user_id=$1", viewer)
    else:
        first, second = (viewer, owner) if reason == "block" else (owner, viewer)
        rows(db, "insert into public.user_blocks(blocker_user_id,blocked_user_id) values ($1,$2)", first, second)
    assert not reserve(db, key, token, [recipient])
    assert reserve(db, key, token, [])
    assert status(db, key) == "skipped"
    assert not rows(db, "select from public.friend_emotion_feed")
    assert not rows(db, "select from public.astor_jobs")


def test_arbitrary_and_partial_recipients_fail_closed(db):
    owner, key, token = claim(db)
    a, b = follow(db, owner), follow(db, owner)
    for recipients in ([], [a], [a, b, a], [a, {**b, "push_enabled": "yes"}], [a, {**b, "memo": "private"}],
                       [a, {**b, "viewer_user_id": owner}], [a, {**b, "viewer_user_id": str(uuid4())}],
                       [a, {**b, "viewer_user_id": "invalid"}], [a, {**b, "push_enabled": False}], {}):
        assert not reserve(db, key, token, recipients)
    assert not rows(db, "select from public.friend_emotion_feed")
    assert reserve(db, key, token, [b, a])
    assert rows(db, "select count(*)::int n from public.friend_emotion_feed") == [{"n": 2}]


@pytest.mark.parametrize("fault", ["stale", "old_worker", "changed", "offset", "second_input", "timeout", "aged"])
def test_claim_source_and_unique_utc_match(db, fault):
    owner, key, token = claim(db, atomic=fault != "old_worker",
        stamp="2026-12-16T03:04:05.123456" + ("+09:00" if fault == "offset" else "Z"))
    recipient = follow(db, owner)
    if fault == "changed":
        rows(db, "update public.emotions set memo='changed' where id=$1", key)
    elif fault == "second_input":
        rows(db, """insert into public.emotions(id,user_id,created_at)
            select gen_random_uuid(),user_id,created_at from public.emotions where id=$1""", key)
    elif fault == "stale":
        token = str(uuid4())
    elif fault == "timeout":
        rows(db, "update recovery_model.effects set expires_at=now()-interval '1 minute' where kind='notify'")
    elif fault == "aged":
        rows(db, "update recovery_model.effects set enqueue_time=now()-interval '6 minutes' where kind='notify'")
    assert not reserve(db, key, token, [recipient])
    assert not rows(db, "select from public.friend_emotion_feed")
    assert not rows(db, "select from public.astor_jobs")


@pytest.mark.parametrize("fault", ["web_trigger", "fcm_collision", "feed_collision", "refresh_collision", "lost_lease",
                                      "late_unfollow", "late_duplicate"])
def test_no_partial_feed_web_or_queue_on_late_failure(db, fault):
    owner, key, token = claim(db)
    recipients = [follow(db, owner), follow(db, owner)]
    last = max(r["viewer_user_id"] for r in recipients)
    if fault == "web_trigger":
        # The pinned trigger suppresses its own exceptions. The caller must
        # detect a missing web job and roll back even the earlier recipient.
        rows(db, f"""alter table public.astor_jobs add constraint reject_web
            check(job_type<>'send_web_push_v1' or user_id<>'{last}'::uuid)""")
    elif fault == "feed_collision":
        rows(db, """insert into public.friend_emotion_feed(viewer_user_id,owner_user_id,owner_name,items,created_at)
            select $1,user_id,'existing','[]'::jsonb,created_at at time zone 'UTC' from public.emotions where id=$2""",
            last, key)
    elif fault in ("late_unfollow", "late_duplicate"):
        # A trigger in this disposable fixture changes a condition during the loop.
        statement = ("delete from public.myprofile_links where viewer_user_id=new.viewer_user_id;"
                     if fault == "late_unfollow" else
                     "insert into public.emotions(id,user_id,created_at) values "
                     "(gen_random_uuid(),new.owner_user_id,new.created_at at time zone 'UTC');")
        rows(db, f"""create function public.late_change() returns trigger language plpgsql security definer as $$
              begin {statement} return new; end $$""")
        rows(db, """create trigger fixture_change after insert on public.friend_emotion_feed for each row
            execute function public.late_change()""")
    elif fault == "lost_lease":
        rows(db, """create function public.fixture_lose_claim() returns trigger language plpgsql as $$
            begin update recovery_model.effects set expires_at=now() where kind='notify'; return new; end $$""")
        rows(db, """create trigger fixture_lose_claim after insert on public.friend_emotion_feed for each row
            execute function public.fixture_lose_claim()""")
    else:
        digest = sha256(f"{owner}:{key}:{last}".encode()).hexdigest()
        name = ("fcm_push:emotion_log_once:" + digest if fault == "fcm_collision"
                else "friend_feed_refresh_v1:" + last)
        rows(db, """insert into public.astor_jobs(job_key,job_type,user_id,status)
            values($1,'send_fcm_push_v1',$2,'done')""", name, owner)
    def before_after():
        return [rows(db, f"select * from public.{table}") for table in
                ("astor_jobs", "friend_emotion_feed", "web_push_events", "web_push_deliveries")]
    before = before_after()
    assert not reserve(db, key, token, recipients)
    assert before == before_after() and status(db, key) == "started"
    assert not rows(db, "select from recovery_model.notification_links")


@pytest.mark.parametrize("mode,expected", [
    ("push_off", []), ("no_subscription", ["send_fcm_push_v1"]), ("fcm_off", ["send_web_push_v1"]),
    ("secret_with_explicit_emotion_opt_in", ["send_fcm_push_v1"])])
def test_push_switches_do_not_publish_the_memo(db, mode, expected):
    owner, key, token = claim(db, secret=mode == "secret_with_explicit_emotion_opt_in")
    r = follow(db, owner, enabled=mode != "push_off")
    if mode == "no_subscription":
        rows(db, "delete from public.web_push_subscriptions")
    r["push_enabled"] = mode != "fcm_off"
    assert reserve(db, key, token, [r])
    jobs = rows(db, "select job_type,payload from public.astor_jobs where job_type<>'refresh_friend_feed_v1'")
    assert [j["job_type"] for j in jobs] == expected
    assert "synthetic_private" not in str(jobs)
    assert rows(db, "select items from public.friend_emotion_feed") == [
        {"items": [{"type": "平穏", "strength": "medium"}]}]


def test_rpc_is_service_role_only(db):
    for role in ("anon", "authenticated"):
        assert rows(db, """select has_function_privilege($1,
            'public.emlis_queue_notification(uuid,uuid,jsonb)','execute') as allowed""", role) == [{"allowed": False}]
