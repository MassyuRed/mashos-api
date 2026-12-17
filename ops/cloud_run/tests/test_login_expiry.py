"""Clock-boundary checks for both staged API profiles. No external credentials."""
import asyncio
import base64
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

STAGE = runpy.run_path(str(Path(__file__).resolve().parents[1] / "stage_login.py"))["stage"]


def fake(exp):
    data = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return "fixture." + data + ".fixture"


@pytest.mark.parametrize("rollback", [False, True])
def test_verified_lifetime(tmp_path, monkeypatch, rollback):
    source = STAGE(tmp_path / "login", rollback=rollback)
    monkeypatch.syspath_prepend(str(source))
    spec = spec_from_file_location("login_bound", source / "supabase_auth_token_cache.py")
    cache = module_from_spec(spec)
    spec.loader.exec_module(cache)
    now = [1000.0]
    cache.time = SimpleNamespace(time=lambda: now[0])
    cache._CACHE_TTL, cache._NEG_TTL, cache._VERIFY_ENABLED = 60, 10, True
    cache._verify_with_supabase = AsyncMock(side_effect=["verified", None, "verified", "verified"])
    resolve = cache.resolve_user_id_verified_cached
    short = fake(1002)
    assert asyncio.run(resolve(short)) == "verified"
    now[0] = 1001.99
    assert asyncio.run(resolve(short)) == "verified"
    assert cache._verify_with_supabase.await_count == 1
    now[0] = 1002.0
    assert asyncio.run(resolve(short)) is None
    assert asyncio.run(resolve(short)) is None
    assert cache._verify_with_supabase.await_count == 2
    assert cache._verified_cache_deadline(fake(5000), 1000) == 1060
    for token in ("opaque", "bad.!.format", fake(None), fake(True), fake("1001"),
                  fake(0), fake(999), fake(1000), "a" * 16385):
        assert cache._verified_cache_deadline(token, 1000) == 1000
    for _ in range(2):
        assert asyncio.run(resolve("opaque")) == "verified"
    assert cache._verify_with_supabase.await_count == 4
    assert all(len(key) == 64 for key in cache._CACHE)
