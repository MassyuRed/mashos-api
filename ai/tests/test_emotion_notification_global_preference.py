"""Exercise the app's global setting and the queue/worker against UUID storage."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
from fastapi import FastAPI

import api_emotion_notification_settings as settings
import api_emotion_submit as submit
import astor_worker as worker
import emotion_follower_visibility as visibility
import fcm_push_queue
from api_relationship_compat import register_relationship_compat_routes
from test_emlis_q2_application import db  # noqa: F401 - isolated PostgreSQL fixture


AUTHOR = "e5ed371b-4301-4b16-a1e5-afc1aa284e32"
ALICE = "9e79b715-efdc-4a78-a7ec-4777885bb9b2"
BOB = "42d60d27-e4c5-4f8f-90c7-61e6e14597e0"
OUTSIDER = "644096d1-2106-42b1-8772-f1c280e35cde"
CREATED_AT = "2026-11-29T00:00:00Z"
GLOBAL = submit.EMOTION_NOTIFICATION_GLOBAL_OWNER_ID
LEGACY_GLOBAL = submit.FRIEND_NOTIFICATION_GLOBAL_OWNER_ID


def test_global_setting_persists_and_gates_the_queued_emotion_notification(db, monkeypatch):
    def sql(query, params=(), role=None):
        result = db.query(query, params, role, error_message=True)
        assert "code" not in result, result
        return result["rows"]

    # Match the production UUID pair and constraints. These are temporary data only.
    sql("""create temporary table settings(
        viewer_user_id uuid not null, owner_user_id uuid not null,
        is_enabled boolean not null, updated_at timestamptz not null,
        primary key (viewer_user_id, owner_user_id))""")
    sql("create temporary table permitted_followers(user_id uuid primary key)")
    sql("insert into permitted_followers values ($1), ($2)", [ALICE, BOB])
    sql("alter table public.profiles add column push_token text, add column push_enabled boolean")
    sql("grant select on public.profiles to service_role")
    for uid in (AUTHOR, ALICE, BOB, OUTSIDER):
        sql("insert into auth.users(id) values ($1)", [uid])
        sql("insert into public.profiles(id,push_token,push_enabled) values ($1,$2,true)", [uid, f"token:{uid}"])
    migration = Path(__file__).resolve().parents[2] / "supabase/migrations/20261130190000_emotion_notification_unique_token_owners.sql"
    definition, grants = migration.read_text().split("$$;", 1)
    sql(definition + "$$")
    for statement in grants.strip().split(";"):
        if statement.strip():
            sql(statement)
    for role in ("anon", "authenticated"):
        denied = db.query("select public.emotion_notification_unique_tokens($1)", ["{" + BOB + "}"],
                          role=role, error_message=True)
        assert denied["code"] == "42501"

    push = {uid: dict(user_id=uid, all=True, emotion=True, follow_request=True, watashi_map=None, theme=None)
            for uid in (ALICE, BOB)}

    async def preferences(name, params, **_):
        current = push[params["p_user_id"]]
        if name == "emlis_push_preferences_update":
            if not params["p_legacy"] or current["all"]:
                current[params["p_field"]] = params["p_enabled"]
        else:
            assert name == "emlis_push_preferences"
        return httpx.Response(200, json=current)

    async def resolve_tokens(name, params, **_):
        assert name == "emlis_emotion_notification_unique_tokens"
        ids = [uid for uid in params["p_recipient_ids"] if push[uid]["all"] and push[uid]["emotion"]]
        rows = sql("select public.emotion_notification_unique_tokens($1) as targets",
                   ["{" + ",".join(ids) + "}"], role="service_role")
        return httpx.Response(200, json=rows[0]["targets"])

    async def settings_read(path, *, params, **_):
        if path == "/rest/v1/friend_notification_settings":
            result = db.query("""select viewer_user_id,owner_user_id,is_enabled from settings
                where viewer_user_id=$1 and owner_user_id=$2 limit 1""",
                [params["viewer_user_id"][3:], params["owner_user_id"][3:]])
            return httpx.Response(400, json=result) if "code" in result else httpx.Response(
                200, json=result["rows"])
        assert path == "/rest/v1/emotion_notification_settings"
        if params["select"] == "owner_user_id,is_enabled":
            rows = sql("""select owner_user_id,is_enabled from settings
                where viewer_user_id=$1 order by owner_user_id""", [params["viewer_user_id"][3:]])
        else:
            assert params["select"] == "viewer_user_id" and params["is_enabled"] == "eq.false"
            viewers = re.findall(r'"([^"]+)"', params["viewer_user_id"])
            condition = params["or"]
            ids = re.findall(r"\.eq\.([a-f0-9-]+)", condition)
            author, *pairs = [str(UUID(uid)) for uid in ids]
            assert pairs == [uid for uid in viewers for _ in range(2)]
            assert condition == "(" + ",".join([
                f"owner_user_id.eq.{author}",
                *(f"and(viewer_user_id.eq.{uid},owner_user_id.eq.{uid})" for uid in viewers),
            ]) + ")"
            rows = sql("""select viewer_user_id from settings where not is_enabled
                and viewer_user_id=any($1::uuid[])
                and (owner_user_id=$2 or owner_user_id=viewer_user_id)""", ["{" + ",".join(viewers) + "}", author])
        return httpx.Response(200, json=rows)

    async def settings_write(path, *, json, prefer):
        assert path == "/rest/v1/friend_notification_settings?on_conflict=viewer_user_id,owner_user_id"
        assert prefer == "resolution=merge-duplicates,return=minimal"
        sql("""insert into settings values ($1,$2,$3,$4)
            on conflict (viewer_user_id,owner_user_id) do update
            set is_enabled=excluded.is_enabled,updated_at=excluded.updated_at""",
            [json[key] for key in ("viewer_user_id", "owner_user_id", "is_enabled", "updated_at")])
        return httpx.Response(201)

    async def permitted_followers(fn, arguments, **_):
        assert fn == "emotion_notification_recipients_allowed"
        assert arguments["p_owner_user_id"] == AUTHOR
        rows = sql("select user_id from permitted_followers")
        return httpx.Response(200, json=[row["user_id"] for row in rows
            if row["user_id"] in arguments["p_viewer_user_ids"]])

    invalidate = AsyncMock()
    feed_insert = AsyncMock(return_value=True)
    enqueue_job = AsyncMock()
    push_send = AsyncMock(return_value={"status": "sent"})
    monkeypatch.setattr(settings, "_resolve_user_id_from_token", AsyncMock(side_effect=lambda token: token))
    monkeypatch.setattr(settings, "sb_post_rpc", preferences)
    monkeypatch.setattr(settings, "_sb_get", settings_read)
    monkeypatch.setattr(settings, "_sb_post", settings_write)
    monkeypatch.setattr(settings, "_invalidate_friend_api_caches", invalidate)
    monkeypatch.setattr(submit, "_ensure_supabase_config", lambda: None)
    monkeypatch.setattr(submit, "FCM_PUSH_ENABLED", True)
    monkeypatch.setattr(submit, "FCM_PUSH_QUEUE_ENABLED", True)
    monkeypatch.setattr(submit, "_sb_get_shared", settings_read)
    monkeypatch.setattr(submit, "_fetch_follow_viewer_ids", AsyncMock(return_value=[ALICE, BOB, OUTSIDER]))
    monkeypatch.setattr(visibility, "sb_post_rpc", permitted_followers)
    monkeypatch.setattr(submit, "_fetch_profile_display_name", AsyncMock(return_value="観測者"))
    monkeypatch.setattr(submit, "_insert_emotion_log_feed_rows", feed_insert)
    monkeypatch.setattr(submit, "enqueue_emotion_log_feed_refresh_many", AsyncMock())
    monkeypatch.setattr(fcm_push_queue, "enqueue_job", enqueue_job)
    monkeypatch.setattr(submit, "sb_post_rpc", resolve_tokens)
    monkeypatch.setattr(worker, "_send_fcm_push", push_send)
    monkeypatch.setattr(worker, "_notification_consent", AsyncMock(return_value=True), raising=False)

    app = FastAPI()
    settings.register_emotion_notification_settings_routes(app)
    register_relationship_compat_routes(app)

    async def flow():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="https://test.invalid") as client:
            prefix = "/emotion-notifications/settings"
            alice_auth = {"Authorization": f"Bearer {ALICE}"}
            bob_auth = {"Authorization": f"Bearer {BOB}"}

            assert (await client.get(prefix)).status_code == 401
            assert (await client.post(f"{prefix}/{GLOBAL}", headers=alice_auth,
                json={"is_enabled": False})).json() == {
                    "status": "ok", "owner_user_id": GLOBAL,
                    "friend_user_id": GLOBAL, "is_enabled": False,
                }
            assert (await client.post(f"{prefix}/{ALICE.replace('-', '')}",
                headers=alice_auth, json={"is_enabled": False})).status_code == 400
            assert (await client.get(prefix, headers=alice_auth)).json()["settings"] == [
                {"owner_user_id": GLOBAL, "friend_user_id": GLOBAL, "is_enabled": False}]
            assert (await client.get(prefix, headers=bob_auth)).json()["settings"][0]["is_enabled"]
            options = "/account/push-preferences"
            assert (await client.get(options)).status_code == 401
            for invalid in ({}, {"all": 1}, {"theme": None}, {"all": True, "emotion": False},
                            {"user_id": ALICE, "all": False}):
                assert (await client.patch(options, headers=bob_auth, json=invalid)).status_code == 422
            paused = await client.patch(options, headers=bob_auth, json={"all": False})
            assert paused.json()["all"] is False and paused.json()["emotion"] is True
            # Old clients wrote emotion=false immediately after the master switch.
            await client.post(f"{prefix}/{GLOBAL}", headers=bob_auth, json={"is_enabled": False})
            resumed = await client.patch(options, headers=bob_auth, json={"all": True})
            assert resumed.json()["emotion"] is True
            assert (await client.get(options, headers=alice_auth)).json()["emotion"] is False
            old_read = await client.get("/friends/notification-settings", headers=alice_auth)
            assert old_read.json()["settings"][0]["friend_user_id"] == LEGACY_GLOBAL

            # Bob muted Alice, another permitted follower, leaving Author deliverable.
            assert (await client.post(f"{prefix}/{ALICE}", headers=bob_auth,
                json={"is_enabled": False})).status_code == 200
            await submit._notify_follow_viewers_about_emotion(
                owner_user_id=AUTHOR, created_at=CREATED_AT,
                emotion_details=[{"type": "喜び", "strength": "strong"}])
            assert set(feed_insert.await_args.kwargs["viewer_user_ids"]) == {ALICE, BOB}
            packet = enqueue_job.await_args.kwargs
            assert packet["job_type"] == "send_fcm_push_v1"
            assert set(packet["payload"]["recipient_user_ids"]) == {ALICE, BOB}
            assert packet["payload"]["title"] == "Emlis"
            assert packet["payload"]["event_type"] == "emotion_log"
            assert packet["payload"]["data"] == {"type": "emotion_log", "target": "emotion_log"}

            # A global OFF saved after enqueue must still stop the prior push.
            assert (await client.post(f"{prefix}/{GLOBAL}", headers=bob_auth,
                json={"is_enabled": False})).status_code == 200
            assert (await worker._handle_send_fcm_push_v1(user_id=AUTHOR,
                payload=packet["payload"]))["status"] == "skipped_no_token"
            push_send.assert_not_awaited()

            # Re-enable through the historical route. Only Bob should receive a push.
            assert (await client.post(f"/friends/notification-settings/{LEGACY_GLOBAL}",
                headers=bob_auth, json={"is_enabled": True})).status_code == 200
            delivered = await worker._handle_send_fcm_push_v1(user_id=AUTHOR, payload=packet["payload"])
            assert delivered["status"] == "sent" and delivered["recipient_count"] == 2
            assert delivered["token_count"] == 1
            push_send.assert_awaited_once()
            assert push_send.await_args.kwargs["tokens"] == [f"token:{BOB}"]
            assert push_send.await_args.kwargs["data"] == {
                "type": "emotion_log", "target": "emotion_log", "user_id": BOB,
            }
            assert push_send.await_args.kwargs["title"] == "Emlis"
            assert "喜び" in push_send.await_args.kwargs["body"]

            # A shared token outside the selected queue chunk must block native delivery.
            sql("update public.profiles set push_token=$2,push_enabled=false where id=$1", [OUTSIDER, f"token:{BOB}"])
            push_send.reset_mock()
            assert (await worker._handle_send_fcm_push_v1(user_id=AUTHOR,
                payload=packet["payload"]))["status"] == "skipped_no_token"
            push_send.assert_not_awaited()
            sql("update public.profiles set push_token=null where id=$1", [OUTSIDER])

            assert (await client.post(f"{prefix}/{AUTHOR}", headers=bob_auth,
                json={"is_enabled": False})).status_code == 200
            assert (await worker._handle_send_fcm_push_v1(user_id=AUTHOR,
                payload=packet["payload"]))["status"] == "skipped_no_token"

    asyncio.run(flow())
    assert sql("""select is_enabled from settings where viewer_user_id=$1
        and owner_user_id=viewer_user_id""", [BOB]) == []
