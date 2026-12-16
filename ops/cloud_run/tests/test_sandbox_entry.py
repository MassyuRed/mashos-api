"""Staged child verification and in-memory probes, with no listener or external calls."""
import asyncio
import json
from pathlib import Path
import runpy
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

HERE = Path(__file__).resolve().parents[1]
ENTRY = HERE / "sandbox_entry.py"


@pytest.fixture
def server(monkeypatch):
    run = Mock()
    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace(run=run))
    monkeypatch.setenv("PORT", "8787")
    return run


def probe(app, method="GET", path="/healthz", query=b"", raw=None):
    scope = {"type": "http", "method": method, "path": path, "query_string": query,
             "raw_path": raw or path.encode(), "headers": [(b"authorization", b"private-marker")]}
    send, receive = AsyncMock(), AsyncMock(side_effect=AssertionError("read request input"))
    asyncio.run(app(scope, receive, send))
    receive.assert_not_awaited()
    start, body = [call.args[0] for call in send.await_args_list]
    assert start["type"] == "http.response.start" and body["type"] == "http.response.body"
    assert dict(start["headers"])[b"cache-control"] == b"no-store"
    assert b"private-marker" not in repr((start, body)).encode()
    return start["status"], body["body"]


@pytest.mark.parametrize("role", ["api", "worker", "push", "daily"])
def test_real_staged_candidate(role, tmp_path, server, capfd, monkeypatch):
    root = HERE.parents[1]
    stage = runpy.run_path(str(HERE / "stage.py"))["stage"]
    out = tmp_path / role
    stage(root, role, out, candidate=True)
    if role != "api":
        monkeypatch.delenv("PORT")
    main = runpy.run_path(str(ENTRY))["main"]
    main.__globals__["ROOT"] = out
    main()  # Real, sanitized verify.py in a child. Uvicorn is the only fake.
    if role == "api":
        server.assert_called_once()
        (app,), options = server.call_args
        assert options["host"] == "0.0.0.0" and options["port"] == 8787
        assert not options["access_log"] and not options["proxy_headers"]
        assert options["ws"] == "none" and options["lifespan"] == "off"
        assert probe(app) == (200, b'{"status":"ok"}')
        for path in ("/", "/docs", "/openapi.json", "/emotion/submit",
                     "/subscription/web/webhook", "/healthz/private-marker"):
            assert probe(app, path=path) == (404, b"")
        for method in ("HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"):
            assert probe(app, method=method) == (404, b"")
        assert probe(app, query=b"q=private-marker") == (404, b"")
        assert probe(app, raw=b"/%68ealthz") == (404, b"")
        server.reset_mock()
        (out / "start_api.py").write_text("raise RuntimeError('private-marker')\n")
        with pytest.raises(SystemExit, match="^Sandbox startup failed$"):
            main()
    server.assert_not_called()
    captured = capfd.readouterr()
    assert "private-marker" not in captured.out + captured.err


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    entry = runpy.run_path(str(ENTRY))
    main = entry["main"]
    main.__globals__["ROOT"] = tmp_path
    manifest = {"role": "api", "runtime_argv": None, "commit": "a" * 40,
                "candidate_patches": {name: "b" * 64 for name in entry["PATCHES"]["api"]}}
    child = Mock()
    monkeypatch.setattr(subprocess, "run", child)

    def invoke(**changes):
        (tmp_path / "manifest.json").write_text(json.dumps({**manifest, **changes}))
        main()

    return invoke, child


@pytest.mark.parametrize("changes", [
    {"role": "not-a-role"}, {"role": "worker"}, {"runtime_argv": ["python", "start_api.py"]},
    {"candidate_patches": {}}, {"candidate_patches": ["no_local_data.patch"]},
    {"candidate_patches": {name: "b" * 64 for name in ("no_local_data.patch", "submit_logging.patch",
                                                      "cors_candidate.patch", "rollback_key_guard.patch")}},
])
def test_non_candidates_never_start(isolated, server, changes):
    invoke, child = isolated
    with pytest.raises(SystemExit, match="^Sandbox startup failed$"):
        invoke(**changes)
    child.assert_not_called()
    server.assert_not_called()


@pytest.mark.parametrize("port", [None, "", "0", "65536", " 80", "80.0", "+80", "８０"])
def test_requires_port(isolated, server, monkeypatch, port):
    if port is None:
        monkeypatch.delenv("PORT")
    else:
        monkeypatch.setenv("PORT", port)
    invoke, child = isolated
    with pytest.raises(SystemExit):
        invoke()
    child.assert_not_called()
    server.assert_not_called()


@pytest.mark.parametrize("failure", [subprocess.CalledProcessError(1, "private-marker"),
                                     subprocess.TimeoutExpired("private-marker", 120), None])
def test_child_must_confirm_success(isolated, server, monkeypatch, failure):
    monkeypatch.setenv("PRIVATE_SETTING", "private-marker")
    invoke, child = isolated
    child.side_effect = failure
    child.return_value.stdout = b"private-marker\n"
    with pytest.raises(SystemExit, match="^Sandbox startup failed$"):
        invoke()
    child.assert_called_once()
    (command,), options = child.call_args
    assert command == [sys.executable, "-B", "verify.py"]
    assert options["env"] == {"PYTHON_DOTENV_DISABLED": "1"}
    assert options["check"] and options["timeout"] > 0
    assert options["stdin"] == options["stderr"] == subprocess.DEVNULL
    assert options["stdout"] == subprocess.PIPE
    server.assert_not_called()
