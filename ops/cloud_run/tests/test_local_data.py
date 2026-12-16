"""Apply the staged variant to disposable Git snapshots. Use only synthetic records."""
from hashlib import sha1
import importlib.util
import json
import logging
import os
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

OPS = Path(__file__).resolve().parents[1]
STAGE = runpy.run_path(str(OPS / "stage.py"))
BASE = STAGE["INFERENCE"]
MARK = "synthetic-emotion-sealed"
USER = "fake-id-do-not-log"


def load_module(monkeypatch, name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, mod)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def staged(tmp_path_factory):
    root = tmp_path_factory.mktemp("offline") / "candidate"
    STAGE["stage"](OPS.parents[1], "api", root, candidate=True)
    assert "no_local_data.patch" in json.loads((root / "manifest.json").read_text())["candidate_patches"]
    return root


@pytest.fixture
def modules(staged, monkeypatch):
    for name in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "ASTOR_STRUCTURE_PATTERNS_BACKEND",
                 "ASTOR_STRUCTURE_PATTERNS_TABLE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(logging.getLogger("httpx"), "level", logging.INFO)
    patterns = load_module(monkeypatch, "astor_patterns", staged / BASE / "astor_patterns.py")
    matcher = SimpleNamespace(match=lambda _: [SimpleNamespace(key="key", score=0.5)])
    monkeypatch.setitem(sys.modules, "astor_structure_matcher",
                        SimpleNamespace(StructureMatcher=lambda: matcher))
    monkeypatch.setitem(sys.modules, "astor_analysis_insight",
                        SimpleNamespace(generate_myweb_insight_payload=None))
    core = load_module(monkeypatch, "astor_core", staged / BASE / "astor_core.py")
    yield patterns, core
    assert not (staged / "ai/data/raw").exists()
    assert not list((staged / "ai/data/state").iterdir())


@pytest.mark.parametrize("scenario", ["ok", "missing", "file", "read_error", "bad_row", "bad_json",
                                      "timeout", "write_error"])
def test_no_local_duplicate_or_sensitive_exception(modules, monkeypatch, caplog, scenario):
    patterns, core = modules
    caplog.set_level(logging.INFO)
    if scenario != "missing":
        monkeypatch.setattr(patterns, "SUPABASE_URL", "https://synthetic.invalid")
        monkeypatch.setattr(patterns, "SUPABASE_SERVICE_ROLE_KEY", "fixture")
    if scenario == "file":
        monkeypatch.setattr(patterns, "BACKEND_PREF", "file")
    saved = []

    def respond(request):
        if request.method == "POST":
            saved.append(json.loads(request.content))
            if scenario == "write_error":
                return httpx.Response(503, text=MARK)
            return httpx.Response(201)
        if scenario == "read_error":
            return httpx.Response(502, text=MARK)
        if scenario == "bad_row":
            return httpx.Response(200, json=[{"structures": None}])
        if scenario == "bad_json":
            return httpx.Response(200, text=MARK)
        if scenario == "timeout":
            raise httpx.ReadTimeout(MARK)
        rows = [{"structures": saved[-1]["structures"]}] if saved else []
        return httpx.Response(200, json=rows)

    client = httpx.Client
    fake = Mock(side_effect=lambda **kw: client(transport=httpx.MockTransport(respond),
                                               trust_env=False, **kw))
    monkeypatch.setattr(patterns.httpx, "Client", fake)
    engine = core.AstorEngine()
    fake.assert_not_called()
    req = core.AstorRequest(mode=core.AstorMode.EMOTION_INGEST,
        emotion=core.AstorEmotionPayload(user_id=USER, created_at="2026-01-01T00:00:00Z",
            emotions=[{"type": "喜び", "strength": "medium"}], emotion_strength_avg=2,
            memo=MARK, is_secret=True))
    result = engine.handle(req)
    if scenario == "ok":
        assert result.meta["status"] == "processed"
        assert len(saved) == 1
        trigger = saved[0]["structures"]["key"]["triggers"][0]
        assert trigger["is_secret"] and trigger["memo_excerpt"] == MARK
        assert engine._patterns.update_triggers_secret_by_ts(USER, req.emotion.created_at, False) == 1
        assert saved[-1]["structures"]["key"]["triggers"][0]["is_secret"] is False
    else:
        assert result.meta["status"] == "patterns_unavailable"
        assert len(saved) == int(scenario == "write_error")
        if scenario in {"file", "missing"}:
            fake.assert_not_called()
    output = caplog.text + repr(result.meta)
    assert MARK not in output and USER not in output


@pytest.mark.parametrize("role", ["push", "daily"])
def test_cron_privacy_patch_on_original_modules(tmp_path, role):
    path = os.environ.get("EMLIS_CRON_SOURCES")
    if not path:
        pytest.skip("Provide pinned cron sources")
    original = Path(path) / role
    dest = tmp_path / BASE
    dest.mkdir(parents=True)
    files = {"astor_core.py": "a327474f3f1c1b65d81911aa415aa34c9c4c62e7",
             "astor_patterns.py": "b5f025ba55c82afe8774750be9854ec89f20ec90"}
    for filename, digest in files.items():
        data = (original / filename).read_bytes()
        assert sha1(f"blob {len(data)}\0".encode() + data).hexdigest() == digest
        (dest / filename).write_bytes(data)
    STAGE["apply_candidate"](tmp_path, list(files), "no_local_data.patch")
    for filename in files:
        result = (dest / filename).read_bytes()
        compile(result, filename, "exec")
        assert b"astor_emotions.jsonl" not in result and b"astor_structure_patterns.json" not in result
