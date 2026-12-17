"""Exercise the pinned Linux Render CLI in a --network=none container.

Only the executable path is supplied. Use fictional credentials, a loopback
server and disposable storage. Neither CLI output nor config leaves the test.
"""
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import re
import runpy
import signal
import socket
import stat
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch


def check(condition):
    if not condition:
        raise ValueError()


def exercise(binary, home):
    cli = runpy.run_path(str(Path(__file__).with_name("measure_login.py")))
    calls = []
    key = "fictional-local-access-only"
    device = "fictional-local-device-only"
    code = "LOCAL-ONLY"

    class Server(HTTPServer):
        def handle_error(self, request, client_address):
            calls.append("error")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            check(self.client_address[0] == "127.0.0.1" and self.headers.get("Host") == host)
            length = int(self.headers.get("Content-Length", "0"))
            check(0 <= length <= 4096)
            body = json.loads(self.rfile.read(length)) if length else {}
            auth = self.headers.get("Authorization")
            calls.append(self.path)
            if self.path == "/v1/device-grant":
                check(not auth and body.get("client_id"))
                reply = dict(device_code=device, user_code=code, expires_in=30, interval=1,
                             verification_uri=origin + "/device-authorization", verification_uri_complete=url)
            elif self.path == "/v1/device-token":
                check(not auth and body.get("device_code") == device
                      and body.get("grant_type") == "urn:ietf:params:oauth:grant-type:device_code")
                # A lifetime >24h prevents an automatic refresh on logout.
                reply = dict(access_token=key, token_type="Bearer", expires_in=172800,
                             refresh_token="fictional-local-refresh-only")
            else:
                check(self.path == "/v1/oauth/revoke" and auth == "Bearer " + key and not length)
                self.send_response(204)
                self.end_headers()
                return
            payload = json.dumps(reply).encode("ascii")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    with Server(("127.0.0.1", 0), Handler) as server:
        host = f"127.0.0.1:{server.server_port}"
        origin = "http://" + host
        url = origin + "/device-authorization/" + code
        api = origin + "/v1/"
        env = cli["environment"](home)
        check(env["HOME"] == str(home) and env["PATH"] == str(home / "empty"))
        check(not {"RENDER_API_KEY", "RENDER_HOST", "RENDER_WORKSPACE"}.intersection(env))
        check(env["RENDER_CLI_DISABLE_ANALYTICS"] == env["RENDER_CLI_DISABLE_UPDATE_NOTIFIER"] == "1")
        env["RENDER_HOST"] = api
        config = home / ".render" / "cli.yaml"
        check(env["RENDER_CLI_CONFIG_PATH"] == str(config))
        check(env["RENDER_CLI_CONFIG_DIR"] == str(config.parent))
        # Keep the real verification path check, substituting only a local origin.
        local_link = re.compile(cli["LINK"].pattern.replace(
            rb"https://dashboard\.render\.com", re.escape(origin.encode("ascii"))))
        check(local_link.fullmatch(url.encode("ascii")))

        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            output = io.StringIO()
            with patch.dict(cli["login"].__globals__, LINK=local_link), \
                    redirect_stdout(output), redirect_stderr(output):
                cli["login"](binary, env)
            check(url in output.getvalue().splitlines() and key not in output.getvalue())
            check(config.is_file() and not config.is_symlink()
                  and stat.S_IMODE(config.stat().st_mode) == 0o600)
            data = config.read_text()
            block, = re.findall(r"(?m)^api:\n((?: +[^\n]+\n)+)", data)
            check(re.findall(r"(?m)^ +key: (.+)$", block) == [key])
            check(re.findall(r"(?m)^ +host: (.+)$", block) == [api])
            # Substitute the host only in the parser's in-memory input. The CLI
            # must see the original loopback config when revoking this fixture.
            adjusted = data.replace("host: " + api, "host: https://api.render.com/v1/")
            with patch.object(Path, "read_text", return_value=adjusted):
                check(cli["session_key"](config) == key)
            check(config.read_text() == data and env["RENDER_HOST"] == api)
            with redirect_stdout(output), redirect_stderr(output):
                cli["logout"](binary, env)
            check(not config.exists() and key not in output.getvalue())
            check(calls == ["/v1/device-grant", "/v1/device-token", "/v1/oauth/revoke"])
        finally:
            server.shutdown()
            thread.join()


def main():
    # Fail closed before executing the CLI if CI forgot network isolation.
    check(sys.platform == "linux" and len(sys.argv) == 2)
    check([name for _, name in socket.if_nameindex()] == ["lo"])
    binary = Path(sys.argv[1]).resolve(strict=True)
    check(binary.is_file() and os.access(binary, os.X_OK))
    signal.alarm(60)
    with TemporaryDirectory(dir="/tmp") as root:
        exercise(binary, Path(root))


if __name__ == "__main__":
    try:
        main()
    except (Exception, SystemExit, KeyboardInterrupt) as exc:
        import traceback
        frames=traceback.extract_tb(exc.__traceback__)
        print("OFFLINE_LOGIN_FAILED",type(exc).__name__,[f.lineno for f in frames])
        raise SystemExit(1) from None
