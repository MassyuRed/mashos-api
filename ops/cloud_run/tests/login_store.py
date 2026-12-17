"""Web login rehearsal only. Real candidate routes and disposable PostgreSQL 17.

Run in a fresh test process. The caller provides synthetic auth and owns the
browser transport. No URL, password, SQL or table name comes from the browser.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import runpy
import secrets
import tempfile
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException
import httpx
from psycopg import sql
from psycopg.types.json import Jsonb
import pytest

from web_graph_data import DB, isolated_pg

TESTS = Path(__file__).resolve().parent
OPS = TESTS.parent
ROOT = OPS.parents[1]
FIELDS = "id,created_at,emotions,emotion_details,emotion_strength_avg,memo,memo_action,category,is_secret"


def _rest_uri(writer):
    """Only the signed service_role can access diary data through PostgREST."""
    assert writer.info.dbname == DB and writer.info.hostaddr == "127.0.0.1"
    password = secrets.token_hex(32)
    writer.execute("set password_encryption='scram-sha-256'")
    writer.execute(sql.SQL("create role authenticator login noinherit password {}")
                   .format(sql.Literal(password)))
    writer.execute("grant service_role to authenticator with inherit false")
    assert writer.execute("""
        select pg_has_role('authenticator', 'service_role', 'SET'),
               pg_has_role('authenticator', 'service_role', 'USAGE'),
               has_table_privilege('authenticator', 'public.emotions', 'select'),
               has_function_privilege('authenticator',
                   'public.emlis_submit_once(uuid,uuid,jsonb,uuid,text)', 'execute')
    """).fetchone() == (True, False, False, False)
    return f"postgres://authenticator:{password}@127.0.0.1:{writer.info.port}/{DB}?sslmode=disable"


def _install(writer, reader, users, *, rest):
    from cutover_fixture import MIGRATIONS, existing_sql, install_sql
    from test_cutover_postgres import BOOT, SOURCES
    from tier_fixture import tier_sql

    # Same catalog layout, grants and receipt-expiry SQL as the cutover test.
    writer.execute(BOOT)
    for name in SOURCES:
        writer.execute((MIGRATIONS / name).read_text(encoding="utf-8"))
    writer.execute(tier_sql())
    writer.execute(existing_sql(native=True))
    writer.execute(install_sql())
    for user, tier in users.items():
        assert str(UUID(user)) == user and tier in ("free", "plus", "premium")
        writer.execute("insert into auth.users values (%s)", (user,))
        writer.execute("insert into public.profiles(id,subscription_tier) values (%s,%s)", (user, tier))
    uri = _rest_uri(writer) if rest else None
    for conn in (writer, reader):
        conn.execute("set time zone 'UTC'")
        conn.execute("set role service_role")
    assert reader.execute("show transaction_read_only").fetchone() == ("on",)
    return uri


class LoginStore:
    def __init__(self, writer, reader, users, rest_uri):
        self._writer, self._reader = writer, reader
        self.owner_id, self.other_id = users
        self.rest_uri = rest_uri
        self.restart()

    def restart(self):
        """Replace the ASGI app. PostgreSQL and Python modules survive this."""
        import api_emotion_history_search as history
        import api_emotion_submit as submit

        self.app = FastAPI()
        submit.register_emotion_submit_routes(self.app)
        history.register_emotion_history_search_routes(self.app)
        return self.app

    def counts(self):
        return dict(self._reader.execute("""
            select u.id::text, count(e.id) from auth.users u
            left join public.emotions e on u.id=e.user_id group by u.id
        """))

    def verify_saved(self, owner_id, key, body, input_id):
        """Check the Web's UTC input and v7 receipt from a separate DB session."""
        receipt = UUID(key)
        assert receipt.version == 7
        issued = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=receipt.int >> 80)
        created = datetime.fromisoformat(body["created_at"])
        assert created.utcoffset() == timedelta(0)
        assert body["send_friend_notification"] is body["is_secret"] is False
        assert self._reader.execute("""
            select e.created_at, e.memo, e.memo_action, e.emotions, e.emotion_details,
                   e.category, e.is_secret, r.expires_at, j.state, j.ready_at is not null
            from public.emotions e
            join recovery_model.receipts r on r.owner_id=e.user_id and r.input_id=e.id
            join recovery_model.jobs j on j.input_id=e.id
            where e.user_id=%s and r.submission_id=%s and e.id=%s
        """, (owner_id, key, input_id)).fetchall() == [
            (created.replace(tzinfo=None), body["memo"], body["memo_action"],
             [item["type"] for item in body["emotions"]], body["emotions"], body["category"],
             False, issued + timedelta(hours=48), "queued", True)]
        assert self._reader.execute("""
            select kind, state from recovery_model.effects where input_id=%s order by kind
        """, (input_id,)).fetchall() == [(k, "pending") for k in
                                        ("account", "global", "ingest", "map", "ranking", "snapshot")]

    async def _rpc(self, name, payload, **kwargs):
        proof = payload["p_submission_id"], payload["p_fingerprint"]
        if name == "emlis_submit_once":
            result = self._writer.execute("select public.emlis_submit_once(%s,%s,%s,%s,%s)",
                (payload["p_user_id"], payload["p_input_id"], Jsonb(payload["p_record"]), *proof))
        else:
            assert name == "emlis_read_submission"
            result = self._reader.execute("select public.emlis_read_submission(%s,%s,%s)",
                                          (payload["p_user_id"], *proof))
        return httpx.Response(200, json=result.fetchone()[0])

    async def _history(self, *, params):
        # Support only the exact unfiltered Web history request. Use the
        # route's own owner constraint, never the expected test identity.
        args = dict(params)
        owner = args["user_id"].removeprefix("eq.")
        assert len(params) == 5 and args == {
            "select": FIELDS, "user_id": "eq." + owner, "offset": "0", "limit": "51",
            "order": "created_at.desc,id.desc"}
        rows = self._reader.execute("""
            select to_jsonb(t) from (
                select id,created_at,emotions,emotion_details,emotion_strength_avg,
                       memo,memo_action,category,is_secret
                from public.emotions where user_id=%s
                order by created_at desc,id desc limit %s offset %s
            ) t
        """, (owner, int(args["limit"]), int(args["offset"])))
        return httpx.Response(200, json=[row for row, in rows])

    async def _tier(self, user_id, **kwargs):
        from subscription import SubscriptionTier
        return SubscriptionTier(self._reader.execute(
            "select public.subscription_effective_tier(%s)", (user_id,)).fetchone()[0])


@contextmanager
def open_store(resolve=None, users=None, *, source=None, rest=False, rest_key=None):
    """Pass resolve=None to retain the API's own bearer extraction/verification."""
    if not __debug__ or os.geteuid() == 0 or "K_SERVICE" in os.environ:
        raise RuntimeError("local rehearsal only")
    binaries = Path(os.environ["EMLIS_TEST_PG_BIN"]).resolve(strict=True)
    if users is None:
        users = {str(uuid4()): "free", str(uuid4()): "free"}
    assert len(users) == 2
    with tempfile.TemporaryDirectory(prefix="emlis-login-") as folder, pytest.MonkeyPatch.context() as patch:
        for key in tuple(os.environ):
            if key.startswith(("PG", "EMLIS_", "COCOLON_", "RUNPOD_", "STRIPE_")):
                patch.delenv(key)
        patch.setenv("PYTHON_DOTENV_DISABLED", "1")
        if rest:
            assert isinstance(rest_key, str) and rest_key.strip()
            auth = "http://127.0.0.1:3181"
            patch.setenv("NO_PROXY", "127.0.0.1")
            patch.setenv("no_proxy", "127.0.0.1")
        else:
            auth = os.getenv("SUPABASE_URL", "https://127.0.0.1:3180")
            assert auth in ("https://127.0.0.1:3180", "http://127.0.0.1:3181")
        patch.setenv("SUPABASE_URL", auth)
        patch.setenv("SUPABASE_SERVICE_ROLE_KEY", rest_key if rest else "fictional-key")
        patch.setenv("SUPABASE_ANON_KEY", "fictional-key")
        if source is None:
            stage = runpy.run_path(str(OPS / "stage.py"))
            dest = Path(folder) / "api"
            stage["stage"](ROOT, "api", dest, candidate=True)
            # The HTTPS delivery candidate also includes the reviewed retirement.
            runpy.run_path(str(OPS / "retire_input_secret.py"))["retire"](dest)
            source = dest / stage["INFERENCE"]
        source = Path(source).resolve(strict=True)
        assert not (source / "api_emotion_secret.py").exists()
        patch.syspath_prepend(str(ROOT / "ai/tests"))
        patch.syspath_prepend(str(source))
        import api_emotion_history_search as history
        import api_emotion_submit as submit
        import emlis_thread_factory as factory
        import emotion_submit_service as service
        import initial_submission
        import supabase_client
        from home_gateway import command_gateway
        from test_emlis_natural_reply_application import _active_application_owner

        for module in (history, submit, factory, service, initial_submission, supabase_client):
            assert Path(module.__file__).resolve().parent == source

        if resolve is not None:
            async def resolve_token(token):
                user = await resolve("Bearer " + token)
                if user not in users:
                    raise HTTPException(401, "Invalid test session")
                return user
            for route in (submit, history):
                patch.setattr(route, "_resolve_user_id_from_token", resolve_token)

        provider = AsyncMock(side_effect=AssertionError("worker inference disabled"))
        owner = _active_application_owner(patch, provider, "paid")
        patch.setattr(factory, "application_thread_service", lambda: owner)
        patch.setattr(factory, "schedule_initial_reply", Mock())
        patch.setattr(submit, "_sb_post_shared", AsyncMock(side_effect=AssertionError("legacy insert")))
        patch.setattr(service, "_start_post_submit_background_tasks", Mock())
        patch.setattr(service, "invalidate_prefix", AsyncMock())
        patch.setattr(command_gateway, "execute_cache_invalidation", AsyncMock())
        with isolated_pg(binaries) as (writer, reader):
            uri = _install(writer, reader, users, rest=rest)
            store = LoginStore(writer, reader, users, uri)
            if not rest:
                patch.setattr(supabase_client, "sb_post_rpc", store._rpc)
                patch.setattr(history, "_sb_get_emotions", store._history)
                for route in (service, history):
                    patch.setattr(route, "get_subscription_tier_for_user", store._tier)
            assert store.counts() == dict.fromkeys(users, 0)
            yield store
            provider.assert_not_called()
            factory.schedule_initial_reply.assert_not_called()
            service._start_post_submit_background_tasks.assert_not_called()
            submit._sb_post_shared.assert_not_called()
