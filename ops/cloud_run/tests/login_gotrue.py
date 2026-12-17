"""Networkless CI. Real Supabase Auth, two isolated PG17 clusters and staged API routes.

Local HTTP prefix mapping and real PostgREST. No hosted keys, providers, email or OTPs.
"""
import asyncio
import base64
from collections import Counter
import hmac
import json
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
from login_postgrest import rest_server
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
            "GOTRUE_JWT_SECRET": secrets.token_hex(32), "GOTRUE_JWT_EXP": "16",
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


def local_key(secret):
    """Short-lived service identity, accepted only by this networkless DB fixture."""
    def encode(raw):
        return base64.urlsafe_b64encode(raw).rstrip(b"=")
    def part(obj):
        return encode(json.dumps(obj, separators=(",", ":")).encode())
    claims = {"role": "service_role", "exp": int(time.time()) + 180}
    data = part({"alg": "HS256", "typ": "JWT"}) + b"." + part(claims)
    return (data + b"." + encode(hmac.digest(secret.encode(), data, "sha256"))).decode()


@contextmanager
def gateway(auth, rest, key):
    """Forward only the API's allowed paths to the two local upstreams."""
    verified, calls = set(), Counter()
    allowed = {("GET", "/emotions"), ("POST", "/rpc/subscription_effective_tier"),
               ("POST", "/rpc/emlis_submit_once"), ("POST", "/rpc/emlis_read_submission")}

    class Prefix(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def request_upstream(self):
            token = self.headers.get("Authorization", "")
            api_key = self.headers.get("apikey", "")
            if self.command == "GET" and self.path == "/auth/v1/user":
                if api_key not in (key, "fictional-key") or not token.startswith("Bearer "):
                    return self.send_error(403)
                result = auth.get("/user", headers={"Authorization": token})
                if result.status_code == 200:
                    verified.add(result.json()["id"])
            else:
                local = self.path.removeprefix("/rest/v1")
                path = local.partition("?")[0]
                size = int(self.headers.get("Content-Length", "0"))
                if (not self.path.startswith("/rest/v1/") or (self.command, path) not in allowed
                        or api_key != key or token != "Bearer " + key or not 0 <= size <= 16384
                        or self.headers.get("Transfer-Encoding")):
                    calls["denied"] += 1
                    return self.send_error(403)
                headers = {"Authorization": token}
                if self.headers.get("Content-Type"):
                    headers["Content-Type"] = self.headers["Content-Type"]
                result = rest.request(self.command, local, content=self.rfile.read(size), headers=headers)
                if not result.is_success:
                    print("Local REST failure", path, result.status_code, file=sys.__stderr__)
                    calls["failed"] += 1
                calls[path] += 1
                if path == "/rpc/emlis_submit_once" and calls[path] == 1 and result.is_success:
                    # Lose the first upstream result after COMMIT. The candidate
                    # must read the receipt, never perform a second write here.
                    return self.send_error(503)
            self.send_response(result.status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(result.content)))
            self.end_headers()
            self.wfile.write(result.content)

        do_GET = do_POST = request_upstream

    with ThreadingHTTPServer(("127.0.0.1", 3181), Prefix) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield verified, calls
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


async def exercise(auth):
    first, second = sign_in(auth, "owner"), sign_in(auth, "other")
    owner, other = first["user"]["id"], second["user"]["id"]
    assert owner != other
    body, key = sample(), new_key()
    query = dict(query=None, order="desc", limit=50, offset=0)
    source = TESTS.parents[2] / "ai/services/ai_inference"
    secret = secrets.token_hex(32)
    service_key = local_key(secret)
    with (
        open_store(users={owner: "free", other: "plus"}, source=source,
                   rest=True, rest_key=service_key) as store,
        rest_server(store.rest_uri, secret) as rest,
        gateway(auth, rest, service_key) as (verified, calls),
    ):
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
            assert calls["/rpc/emlis_submit_once"] == calls["/rpc/emlis_read_submission"] == 1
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
            assert mine["meta"]["applied"]["subscription_tier"] == "free"
            assert foreign["meta"]["applied"]["subscription_tier"] == "plus"
            assert verified == {owner, other}
            assert not calls["failed"] and not calls["denied"]
            assert calls["/rpc/emlis_submit_once"] == calls["/emotions"] == 2
            assert calls["/rpc/emlis_read_submission"] == 1
            assert calls["/rpc/subscription_effective_tier"] >= 2
            store.verify_saved(owner, key, body, saved["id"])
            # Sign-out revokes refresh capability. No instant access JWT revocation is assumed.
            logout = auth.post("/logout?scope=local",
                               headers={"Authorization": "Bearer " + current["access_token"]})
            assert logout.status_code in (200, 204)
            revoked = auth.post("/token?grant_type=refresh_token",
                                json={"refresh_token": current["refresh_token"]})
            assert revoked.status_code in (400, 401) and "access_token" not in revoked.json()

            # Independent, still signed-in account. Let the real issuer expire
            # its access while Auth's previous successful check is still recent.
            expires = second["expires_at"]
            assert 0 < expires - time.time() <= 17
            await asyncio.sleep(max(0, expires + 1 - time.time()))
            expired = auth.get("/user", headers={"Authorization": "Bearer " + second["access_token"]})
            assert expired.status_code in (401, 403)
            before = calls.copy()
            await post("history/search", second, query, 401)
            await post("submit", second, body, 401)
            assert calls == before and store.counts() == {owner: 1, other: 0}
        finally:
            await supabase_client.aclose_async_client()


def main():
    if not __debug__ or os.geteuid() == 0 or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("requires unprivileged networkless runner")
    logging.disable(logging.CRITICAL)
    os.environ["SUPABASE_URL"] = GATEWAY
    with auth_server() as auth:
        asyncio.run(exercise(auth))


if __name__ == "__main__":
    try:
        with open(os.devnull, "w") as quiet, redirect_stdout(quiet), redirect_stderr(quiet):
            main()
    except Exception as error:
        # CI output is public. Do not log server output, users, request bodies or tokens.
        tb = error.__traceback__
        while tb:
            file = Path(tb.tb_frame.f_code.co_filename).name
            if file in ("login_postgrest.py", "login_store.py", "login_gotrue.py"):
                print("Local Auth stopped", file, tb.tb_lineno)
            tb = tb.tb_next
        sys.exit(type(error).__name__)
    print("Emlis Auth, PostgREST, receipt recovery, retry, isolation, logout and expiry passed")
