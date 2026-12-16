"""Offline operator review only, with the existing reservation and Web trigger."""
import json
from pathlib import Path
from uuid import uuid4

import pytest

from test_aggregate_jobs import queue
from test_notification_jobs import claim, follow, reserve, status, with_feed
from test_recovery_model import model, rows


@pytest.fixture(scope="module")
def operator(with_feed):
    path = Path(__file__).resolve().parents[1] / "notification_reconcile.sql"
    # Narrow synthetic copy of the four columns read by the distribution worker.
    rows(with_feed, """create table public.report_distribution_user_settings(
        user_id uuid primary key, notification_enabled boolean not null,
        delivery_time_local text not null, timezone_name text not null)""")
    with_feed.proc.stdin.write(json.dumps({"sql": path.read_text(), "script": True}) + "\n")
    with_feed.proc.stdin.flush()
    result = json.loads(with_feed.proc.stdout.readline())
    assert "code" not in result, result
    return with_feed


@pytest.fixture
def db(operator):
    rows(operator, "begin")
    try:
        yield operator
    finally:
        rows(operator, "rollback")


def review(db, key, recipients):
    return rows(db, "select recovery_model.notification_review($1,$2) as tag",
                key, json.dumps(recipients))[0]["tag"]


def restore(db, key, recipients, tag):
    return rows(db, "select recovery_model.notification_restore($1,$2,$3) as ok",
                key, json.dumps(recipients), tag)[0]["ok"]


def held(db, legacy=False, *, capture=True, count=1):
    owner, key, token = claim(db, atomic=not legacy)
    recipients = [follow(db, owner) for _ in range(count)]
    if capture and not legacy:
        record = "select recovery_model.notification_capture($1,$2,$3) as ok"
        assert rows(db, record, key, token, json.dumps(recipients)) == [{"ok": True}]
        assert rows(db, record, key, token, json.dumps(recipients)) == [{"ok": False}]
    # Interrupt BEFORE reservation. Use the real budget and expiry path.
    for attempt in range(3):
        rows(db, "update recovery_model.effects set expires_at=now()-interval '1 minute' where kind='notify'")
        task = rows(db, "select public.emlis_effect_take() as task")[0]["task"]
        if legacy or attempt == 2:
            assert not task
            break
        assert rows(db, "select public.emlis_effect_begin_atomic($1,'notify',$2) as payload",
                    key, task["p_token"])[0]["payload"]
    assert status(db, key) == "inspect"
    return owner, key, recipients


def evidence(db, name, sub=None):
    return rows(db, "select recovery_model.notification_evidence($1,$2) as verdict", name, sub)[0]["verdict"]


def test_restore_only_one_uncommitted_reservation(db):
    _, key, recipients = held(db)
    tag = review(db, key, recipients)
    assert tag and not restore(db, key, recipients, "0" * 64)
    assert restore(db, key, recipients, tag)
    assert status(db, key) == "queued" and review(db, key, recipients) is None
    assert not restore(db, key, recipients, tag)
    assert len(rows(db, "select from public.astor_jobs")) == 3
    assert len(rows(db, "select from public.friend_emotion_feed")) == 1
    assert len(rows(db, "select from public.web_push_events")) == 1
    assert rows(db, "select attempts from recovery_model.effects where kind='notify'") == [{"attempts": 3}]


@pytest.mark.parametrize("fault", ["legacy", "removed", "edit", "disabled", "global", "sender", "blocked",
                                   "reverse_block", "unfollow", "late", "changed_viewers", "existing", "bridge"])
def test_hold_on_denial_ambiguous_or_expired(db, fault):
    owner, key, recipients = held(db, legacy=fault == "legacy")
    viewer = recipients[0]["viewer_user_id"]
    tag = review(db, key, recipients)
    if fault == "legacy":
        assert tag is None
        return
    assert tag
    if fault in ("global", "sender", "bridge"):
        rows(db, """insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled)
            values($1,$2,false)""", viewer, viewer if fault == "global" else owner)
        if fault == "bridge":
            rows(db, """create or replace view public.emotion_notification_settings as select
                 viewer_user_id,owner_user_id,is_enabled from public.friend_notification_settings where false""")
            assert rows(db, "select recovery_model.notification_settings_match() as ok") == [{"ok": False}]
    elif fault in ("blocked", "reverse_block"):
        pair = (viewer, owner) if fault == "blocked" else (owner, viewer)
        rows(db, "insert into public.user_blocks(blocker_user_id,blocked_user_id) values ($1,$2)", *pair)
    elif fault == "changed_viewers":
        follow(db, owner)
    elif fault == "existing":
        rows(db, """insert into public.friend_emotion_feed(viewer_user_id,owner_user_id,owner_name,items,created_at)
            select $1,$2,'fixture','[]',requested_at from recovery_model.effects where kind='notify'""", viewer, owner)
    else:
        rows(db, {"disabled": "update public.profiles set push_enabled=false",
                  "removed": "delete from public.emotions",
                  "edit": "update public.emotions set memo='updated'",
                  "late": "update recovery_model.effects set enqueue_time=now()-interval '6 minutes'",
                  "unfollow": "delete from public.myprofile_links"}[fault])
    assert review(db, key, recipients) is None
    before = rows(db, "select job_key from public.astor_jobs")
    assert not restore(db, key, recipients, tag)
    assert rows(db, "select job_key from public.astor_jobs") == before


def test_conflict_rolls_back_every_recipient(db):
    owner, key, recipients = held(db, count=2)
    tag = review(db, key, recipients)
    assert tag
    rows(db, """insert into public.astor_jobs(job_key,job_type,user_id)
             values('friend_feed_refresh_v1:'||$1::text,'fixture',gen_random_uuid())""",
         max(r["viewer_user_id"] for r in recipients))
    assert not restore(db, key, recipients, tag)
    assert not rows(db, "select from public.friend_emotion_feed")
    assert not rows(db, "select from public.web_push_events")
    assert len(rows(db, "select from public.astor_jobs")) == 1 and status(db, key) == "inspect"


@pytest.mark.parametrize("state", ["unknown", "claimed", "accepted", "failed", "retry"])
def test_ambiguous_or_partial_attempt_never_rearmed(db, state):
    owner, key, token = claim(db)
    recipient = follow(db, owner)
    assert reserve(db, key, token, [recipient])
    native = rows(db, """update public.astor_jobs set status='failed',attempts=1,last_error='emotion_delivery_partial'
             where job_type='send_fcm_push_v1' returning job_key""")[0]["job_key"]
    web = rows(db, """update public.astor_jobs set status='done' where job_type='send_web_push_v1'
                      returning job_key""")[0]["job_key"]
    sub = rows(db, """insert into public.web_push_deliveries(event_id,subscription_id,state,claim_id,attempts)
                   select w.id,s.id,$1,gen_random_uuid(),5 from public.web_push_events w,
                       public.web_push_subscriptions s returning subscription_id""", state)[0]["subscription_id"]
    assert evidence(db, native) == "hold_partial"
    assert evidence(db, web, sub) == {"unknown": "hold_unknown", "claimed": "hold_claimed",
          "accepted": "provider_accepted", "failed": "hold_failed", "retry": "hold_exhausted"}[state]
    assert evidence(db, web, str(uuid4())) == "hold_missing"
    assert not restore(db, key, [recipient], "0" * 64)
    assert review(db, key, [recipient]) is None
    rows(db, "update public.astor_jobs set last_error='emotion_delivery_unconfirmed' where job_key=$1", native)
    assert evidence(db, native) == "hold_unknown"
    rows(db, "update public.astor_jobs set payload='{}' where job_key=$1", native)
    assert evidence(db, native) == "hold_inconsistent"
    rows(db, "delete from public.web_push_subscriptions")
    assert evidence(db, web, sub) == "hold_missing"
    assert rows(db, "select status from public.astor_jobs where job_key=$1", native) == [{"status": "failed"}]


def test_no_exposed_operator_method(db):
    for role in ("service_role", "anon", "authenticated"):
        assert rows(db, """select proname from pg_proc where pronamespace='recovery_model'::regnamespace
                   and proname in ('notification_settings_match','notification_review',
                       'notification_restore','notification_evidence','notification_setting_version','notification_capture')
                   and has_function_privilege($1,oid,'execute')""", role) == []


@pytest.mark.parametrize("change", ["report_off", "time", "zone", "scope", "replace_device", "mute", "block"])
def test_handoff_detects_same_count_different_settings(db, change):
    owner, key, recipients = held(db)
    viewer = recipients[0]["viewer_user_id"]
    rows(db, "insert into public.report_distribution_user_settings values($1,true,'00:00','Asia/Tokyo')", viewer)
    read = "select recovery_model.notification_setting_version($1,$2) as value"
    previous = rows(db, read, owner, viewer)[0]["value"]
    assert previous and rows(db, read, owner, viewer)[0]["value"] == previous
    tag = review(db, key, recipients)
    assert tag
    if change == "mute":
        rows(db, """insert into public.friend_notification_settings(viewer_user_id,owner_user_id,is_enabled)
             values($1,$1,false)""", viewer)
    elif change == "block":
        rows(db, "insert into public.user_blocks(blocker_user_id,blocked_user_id) values($1,$2)", viewer, owner)
    else:
        rows(db, {"report_off": "update public.report_distribution_user_settings set notification_enabled=false",
                  "time": "update public.report_distribution_user_settings set delivery_time_local='12:00'",
                  "zone": "update public.report_distribution_user_settings set timezone_name='UTC'",
                  "scope": "update public.web_push_subscriptions set vapid_key_id=repeat('f',64)",
                  "replace_device": "update public.web_push_subscriptions set id=gen_random_uuid()"}[change])
    assert rows(db, read, owner, viewer)[0]["value"] != previous
    assert not restore(db, key, recipients, tag)
    assert not rows(db, "select from public.astor_jobs")

@pytest.mark.parametrize("mode", ["no_checkpoint", "new_target"])
def test_missing_initial_recipient_proof_cannot_be_recreated(db, mode):
    owner, key, recipients = held(db, capture=mode != "no_checkpoint")
    if mode == "new_target":
        recipients.append(follow(db, owner))
    assert review(db, key, recipients) is None
    assert rows(db, "select recovery_model.notification_capture($1,$2,$3) as ok",
                key, str(uuid4()), json.dumps(recipients)) == [{"ok": False}]
    assert not restore(db, key, recipients, "f" * 64)
    assert status(db, key) == "inspect" and not rows(db, "select from public.astor_jobs")
