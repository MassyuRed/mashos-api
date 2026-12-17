"""Run in a fresh process per candidate. The only SQL target is the isolated test cluster."""
from pathlib import Path
import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from ops.cloud_run.live.cron.test_schedule import install, clock
from ops.cloud_run.tests.test_claim_race import sessions  # noqa: F401


@pytest.mark.skipif(not os.getenv("EMLIS_TEST_CANDIDATE"), reason="Run separately for a pinned push or worker candidate")
def test_delivery(sessions, monkeypatch):
    role = os.environ["EMLIS_TEST_ROLE"]
    assert role in ("push","worker")
    root = Path(os.environ["EMLIS_TEST_CANDIDATE"]).resolve()
    monkeypatch.syspath_prepend(str(root/"ai/services/ai_inference"))
    for key in tuple(os.environ):
        monkeypatch.delenv(key)
    for key, value in dict(PYTHON_DOTENV_DISABLED="1", HOME="/nonexistent", CLOUD_RUN_JOB="emlis-push",
                           CLOUD_RUN_TASK_COUNT="1", CLOUD_RUN_TASK_INDEX="0", CLOUD_RUN_TASK_ATTEMPT="0").items():
        monkeypatch.setenv(key, value)

    def deny(*args, **kwargs):
        raise AssertionError("No outbound requests")
    monkeypatch.setattr("socket.socket.connect", deny)
    monkeypatch.setattr("socket.socket.sendto", deny)
    monkeypatch.setattr("socket.getaddrinfo", deny)
    import app
    import api_emotion_submit as api
    import supabase_client as sb
    from ops.cloud_run.live.cron import test_schedule
    assert Path(api.__file__).resolve().parent == root / "ai/services/ai_inference"

    admin, db, other = install(sessions)
    admin.execute("""create table public.profiles(id uuid primary key, push_enabled boolean, push_token text);
        grant select on public.profiles to service_role""")
    migration = Path(test_schedule.__file__).resolve().parents[4] / "supabase/migrations/20261130190000_emotion_notification_unique_token_owners.sql"
    admin.execute(migration.read_text())
    uid, actor = str(uuid4()), str(uuid4())
    admin.execute("insert into auth.users values (%s),(%s)",[uid,actor])
    admin.execute("insert into public.profiles values (%s,true,' unique-device '),(%s,false,null)", [uid,actor])
    assert db.execute("""select has_function_privilege('anon',oid,'execute'),
        has_function_privilege('authenticated',oid,'execute'),
        has_function_privilege('service_role',oid,'execute'),prosecdef
        from pg_proc where proname='emotion_notification_unique_tokens'""").fetchall()==[(False,False,True,False)]

    fail = False
    async def rpc(name, data, **kwargs):
        if name == "emotion_notification_unique_tokens":
            assert data["p_recipient_ids"] == [uid]
            if fail:
                return httpx.Response(503, json={})
            value = db.execute("select public.emotion_notification_unique_tokens(%s::uuid[])",[[uid]]).fetchone()[0]
        elif name == "emlis_cloud_schedule":
            value = db.execute("select public.emlis_cloud_schedule(%s,%s,%s)",
                  [data["p_role"],data["p_attempt"],data["p_finish"]]).fetchone()[0]
        else:
            assert name == "emlis_cloud_bundle"
            value = db.execute("select public.emlis_cloud_bundle(%s,%s,%s,%s)",
                  [data["p_attempt"],data["p_user_id"],data["p_distribution_key"],data["p_finish"]]).fetchone()[0]
        return httpx.Response(200,json=value)
    monkeypatch.setattr(sb,"sb_post_rpc",rpc)
    monkeypatch.setattr(api,"sb_post_rpc",rpc,raising=False)
    monkeypatch.setattr(api,"_sb_get_shared",deny)
    send = AsyncMock(return_value={"status":"sent","success":1,"failure":0})
    ack = AsyncMock()

    if role=="push":
        import api_cron_distribution as cron
        row = {"user_id":uid,"distribution_key":"2026-12-17","report_family":"reflection","created_at":"2026-12-17T01:00:00Z"}
        store = SimpleNamespace(list_pending_candidates=AsyncMock(return_value=[row]),mark_bundle_delivered=ack)
        monkeypatch.setattr(cron,"ReportDistributionPushStore",lambda: store)
        prefs = {uid: {"notification_enabled":True}}
        monkeypatch.setattr(cron,"ReportDistributionSettingsStore",lambda: SimpleNamespace(fetch_settings_map_for_users=AsyncMock(return_value=prefs)))
        original_due = cron.is_bundle_due_for_settings
        monkeypatch.setattr(cron,"is_bundle_due_for_settings",lambda **kw: True)
        monkeypatch.setattr(cron,"_send_fcm_push",send)
        def invoke():
            result = asyncio.run(app.run_report_distribution_push_once(
                body=app.ReportDistributionPushBatchRequest(limit=300,dry_run=False)))
            return "error" if result.errors else "sent" if result.sent else "skipped"
    else:
        import astor_worker as worker
        monkeypatch.setattr(worker,"_send_fcm_push",send)
        def invoke():
            try:
                result = asyncio.run(worker._handle_send_fcm_push_v1(user_id=actor,payload={
                    "body":"fixture","title":"Emlis","recipient_mode":"user_ids",
                    "event_type":"generic","recipient_user_ids":[uid],"data":{}}))
            except RuntimeError:
                return "error"
            return "sent" if result["status"]=="sent" else "skipped"

    def permits():
        return db.execute("select count(*) from emlis_delivery.push_bundle").fetchone()[0]

    for enabled, shared, expected in ((False,False,{}),(True,True,{}),(None,False,{uid:"unique-device"}),(True,False,{uid:"unique-device"})):
        admin.execute("update public.profiles set push_enabled=%s where id=%s",[enabled,uid])
        admin.execute("update public.profiles set push_token=%s where id=%s",["unique-device" if shared else None,actor])
        assert asyncio.run(api._fetch_push_tokens_for_users([uid])) == expected

    clock(db,"2026-12-17T00:00:00Z")
    fail = True
    assert invoke()=="error"
    assert not permits() and not send.await_count and not ack.await_count
    clock(db,"2026-12-17T00:05:00Z")
    fail = False
    assert invoke()=="sent"
    assert send.await_count==1 and send.await_args.kwargs["tokens"]==["unique-device"]
    if role=="push":
        assert permits()==1 and ack.await_count==1
        clock(db,"2026-12-17T00:10:00Z")
        assert invoke()=="error" and send.await_count==1
        # Lost provider acknowledgement. A later slot cannot dispatch a second copy.
        clock(db,"2026-12-17T00:15:00Z")
        row["distribution_key"]="2026-12-18"
        send.side_effect=TimeoutError("synthetic")
        assert invoke()=="error" and send.await_count==2
        clock(db,"2026-12-17T00:20:00Z")
        send.side_effect=None
        assert invoke()=="error" and send.await_count==2 and permits()==2 and ack.await_count==1
        # Last check at 09:00 JST. No scan at 09:05, 09:10 or 09:15 while
        # moving the schedule. Use the shipped local-time predicate, not a stub.
        monkeypatch.setattr(cron, "is_bundle_due_for_settings", original_due)
        row.update(distribution_key="2026-12-19", created_at="2026-12-19T00:02:00Z")
        prefs[uid].update(delivery_time_local="09:05", timezone_name="Asia/Tokyo")
        def tick(stamp):
            clock(db,stamp)
            return asyncio.run(app.run_report_distribution_push_once(
                body=app.ReportDistributionPushBatchRequest(limit=300, dry_run=False, now_iso=stamp)))
        send.reset_mock()
        ack.reset_mock()
        result = tick("2026-12-19T00:20:00Z")
        assert result.sent == 1 and not result.errors and send.await_count == ack.await_count == 1
        assert send.await_args.kwargs["tokens"] == ["unique-device"]
        # Even stale candidate reads cannot deliver the same bundle twice.
        tick("2026-12-19T00:25:00Z")
        assert send.await_count == ack.await_count == 1
        # New candidate, delivery time still ahead, then the user opts out.
        row.update(distribution_key="2026-12-20", created_at="2026-12-20T00:02:00Z")
        prefs[uid]["delivery_time_local"] = "09:35"
        result = tick("2026-12-20T00:20:00Z")
        assert result.skipped == 1 and send.await_count == ack.await_count == 1
        prefs[uid]["notification_enabled"] = False
        result = tick("2026-12-20T00:35:00Z")
        assert result.skipped == 1 and send.await_count == 1 and ack.await_count == 2
        assert ack.await_args.kwargs["payload"]["send_status"] == "suppressed_disabled"
    else:
        admin.execute("update public.profiles set push_enabled=false where id=%s",[uid])
        assert invoke()=="skipped" and send.await_count==1
