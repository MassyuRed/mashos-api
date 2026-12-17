"""Networkless CI. Real Supabase Auth, two isolated PG17 clusters and staged API routes.

Only the /auth/v1 prefix removal and the record store's SQL transport substitute
for Supabase infrastructure. No hosted keys, external providers, email or OTPs.
"""
import asyncio
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time

import httpx
from psycopg import sql

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
from login_store import open_store
from login_store_check import new_key, sample
from web_graph_data import isolated_pg

AUTH = "http://127.0.0.1:9999"
GATEWAY = "http://127.0.0.1:3181"


@contextmanager
def auth_server():
    """Create the Auth schema and role in a cluster separate from the record fixture."""
    with isolated_pg(Path(os.environ["EMLIS_TEST_PG_BIN"])) as (db, _):
        # Auth grants SELECT to the postgres role. This cluster's bootstrap
        # user is fixture, so create the non-login grant target explicitly.
        db.execute("create role postgres nologin")
        password = secrets.token_hex(32)
        role = "supabase_auth_admin"
        db.execute(sql.SQL("create role supabase_auth_admin login noinherit createrole password {}")
                   .format(sql.Literal(password)))
        db.execute("create schema auth authorization supabase_auth_admin")
        db.execute(sql.SQL("grant create on database {} to supabase_auth_admin")
                   .format(sql.Identifier(db.info.dbname)))
        db.execute("alter role supabase_auth_admin set search_path = auth")
        endpoint = f"127.0.0.1:{db.info.port}/{db.info.dbname}?sslmode=disable"
        env = {
            "API_EXTERNAL_URL": AUTH,
            "GOTRUE_API_HOST": "127.0.0.1", "GOTRUE_API_PORT": "9999",
            "GOTRUE_DB_DRIVER": "postgres",
            "GOTRUE_DB_DATABASE_URL": f"postgres://{role}:{password}@{endpoint}",
            "GOTRUE_DB_MIGRATIONS_PATH": "/usr/local/etc/auth/migrations",
            "GOTRUE_SITE_URL": GATEWAY, "GOTRUE_EXTERNAL_EMAIL_ENABLED": "true",
            "GOTRUE_MAILER_AUTOCONFIRM": "true", "GOTRUE_JWT_AUD": "authenticated",
            "GOTRUE_JWT_SECRET": secrets.token_hex(32), "GOTRUE_JWT_EXP": "3600",
        }
        with tempfile.TemporaryFile() as diagnostic, subprocess.Popen(
                ["/usr/local/bin/auth"], cwd="/tmp", env=env, stdin=subprocess.DEVNULL,
                stdout=diagnostic, stderr=subprocess.STDOUT) as process:
            try:
                deadline = time.monotonic() + 45
                with httpx.Client(base_url=AUTH, trust_env=False, timeout=2) as client:
                    while True:
                        if process.poll() is not None or time.monotonic() >= deadline:
                            # Never copy logs: only fixed categories before the first signup.
                            diagnostic.seek(0)
                            output = diagnostic.read(2**20).decode(errors="replace").lower()
                            categories = ("migrat", "permission denied", "role", "does not exist",
                                          "connection refused", "authentication failed", "schema",
                                          "not found", "configuration", "invalid", "required",
                                          "unrecognized", "panic", "read-only", "database",
                                          "extension", "timeout", "already exists", "environment")
                            print("Local Auth startup", [c for c in categories if c in output],
                                  file=sys.__stderr__)
                            raise RuntimeError("Auth startup")
                        try:
                            if client.get("/health").status_code == 200:
                                break
                        except httpx.TransportError:
                            pass
                        time.sleep(.15)
                    yield client
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


@contextmanager
def gateway(client):
    """Map one fixed URL to GoTrue /user without supplying or interpreting any identity."""
    verified = set()

    class Prefix(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            token = self.headers.get("Authorization", "")
            if (self.path != "/auth/v1/user" or self.headers.get("apikey") != "fictional-key"
                    or not token.startswith("Bearer ")):
                self.send_error(403)
                return
            result = client.get("/user", headers={"Authorization": token})
            if result.status_code == 200:
                verified.add(result.json()["id"])
            self.send_response(result.status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(result.content)))
            self.end_headers()
            self.wfile.write(result.content)

    with ThreadingHTTPServer(("127.0.0.1", 3181), Prefix) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield verified
        finally:
            server.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive()


def sign_in(auth, name):
    account = {"email": name + "@emlis.invalid", "password": secrets.token_urlsafe(32) + "A2!"}
    enrolled = auth.post("/signup", json=account)
    assert enrolled.status_code == 200
    assert enrolled.json()["user"]["email_confirmed_at"]
    login = auth.post("/token?grant_type=password", json=account)
    assert login.status_code == 200
    session = login.json()
    assert session["user"]["id"] == enrolled.json()["user"]["id"]
    return session


async def exercise(auth, verified):
    first, second = sign_in(auth, "owner"), sign_in(auth, "other")
    owner, other = first["user"]["id"], second["user"]["id"]
    assert owner != other
    body, key = sample(), new_key()
    query = dict(query=None, order="desc", limit=50, offset=0)
    source = TESTS.parents[2] / "ai/services/ai_inference"
    with open_store(users={owner: "free", other: "free"}, source=source) as store:
        import supabase_client

        async def post(path, session, data, status=200):
            headers = {"X-Platform": "web", "Authorization": "Bearer " + session["access_token"]}
            if path == "submit":
                headers["Idempotency-Key"] = key
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=store.app),
                                         base_url="http://fixture", trust_env=False) as api:
                response = await api.post("/emotion/" + path, headers=headers, json=data)
                assert response.status_code == status
                return response.json()

        try:
            for path, data in (("submit", body), ("history/search", query)):
                await post(path, {"access_token": "invalid-session"}, data, 401)
            assert store.counts() == {owner: 0, other: 0}
            saved = await post("submit", first, body)
            store.verify_saved(owner, key, body, saved["id"])
            refreshed = auth.post("/token?grant_type=refresh_token",
                                  json={"refresh_token": first["refresh_token"]})
            assert refreshed.status_code == 200
            current = refreshed.json()
            assert current["user"]["id"] == owner
            store.restart()
            assert (await post("submit", current, body))["id"] == saved["id"]
            assert store.counts() == {owner: 1, other: 0}
            mine = await post("history/search", current, query)
            item, = mine["items"]
            assert mine["user_id"] == owner and item["id"] == saved["id"]
            assert item["memo"] == body["memo"] and item["emotion_details"] == body["emotions"]
            foreign = await post("history/search", second, dict(query, user_id=owner))
            assert foreign["user_id"] == other and not foreign["items"]
            assert verified == {owner, other}
            # Sign-out revokes refresh capability. No instant access JWT revocation is assumed.
            logout = auth.post("/logout?scope=local",
                               headers={"Authorization": "Bearer " + current["access_token"]})
            assert logout.status_code in (200, 204)
            revoked = auth.post("/token?grant_type=refresh_token",
                                json={"refresh_token": current["refresh_token"]})
            assert revoked.status_code in (400, 401) and "access_token" not in revoked.json()
        finally:
            await supabase_client.aclose_async_client()


def main():
    if not __debug__ or os.geteuid() == 0 or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("requires unprivileged networkless runner")
    logging.disable(logging.CRITICAL)
    os.environ["SUPABASE_URL"] = GATEWAY
    with auth_server() as auth, gateway(auth) as verified:
        asyncio.run(exercise(auth, verified))


if __name__ == "__main__":
    try:
        with open(os.devnull, "w") as quiet, redirect_stdout(quiet), redirect_stderr(quiet):
            main()
    except Exception as error:
        # CI output is public. Do not log server output, users, request bodies or tokens.
        tb = error.__traceback__
        while tb:
            if tb.tb_frame.f_code.co_filename == __file__:
                print("Local Auth stopped at line", tb.tb_lineno)
            tb = tb.tb_next
        sys.exit(type(error).__name__)
    print("Emlis local Auth, save, retry, isolation and logout passed")
