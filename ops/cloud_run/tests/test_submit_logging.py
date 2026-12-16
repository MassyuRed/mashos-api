"""Compare only the three audited paths at 840c2559. All transports are fake."""
import __future__
import ast
import asyncio
from io import StringIO
import logging
from pathlib import Path
import runpy
from types import SimpleNamespace
import time
from unittest.mock import AsyncMock

from fastapi import HTTPException
import httpx
import pytest

FILES = ("api_emotion_submit.py", "supabase_client.py")
BODY = "synthetic_private_response_873"
PATH = "/fixture/synthetic_owner_427"
ERROR = "synthetic_private_timeout_384"


@pytest.fixture(scope="module")
def versions(tmp_path_factory):
    staging = runpy.run_path(str(Path(__file__).resolve().parents[1] / "stage.py"))
    repo = Path(__file__).resolve().parents[3]
    work = tmp_path_factory.mktemp("submit-logging")
    source = work / staging["INFERENCE"]
    source.mkdir(parents=True)
    baseline = {}
    for name in FILES:
        data = staging["git"](repo, "show", f'{staging["SHARED"]}:{staging["INFERENCE"]}/{name}')
        (source / name).write_bytes(data)
        baseline[name] = data
    staging["apply_candidate"](work, list(FILES), "submit_logging.patch")
    return baseline, {name: (source / name).read_bytes() for name in FILES}


def exercise(files, case):
    output = StringIO()
    logger = logging.Logger("isolated")
    logger.addHandler(logging.StreamHandler(output))
    response = httpx.Response(503, text=BODY)
    request = AsyncMock(side_effect=[httpx.ReadTimeout(ERROR), response])
    ns = dict(logger=logger, HTTPException=HTTPException, httpx=httpx, time=time,
              _ensure_supabase_config=lambda: None, _sb_post_shared=AsyncMock(return_value=response),
              ensure_supabase_config=lambda: None, sb_service_role_headers_json=dict,
              SUPABASE_URL="https://invalid.test", _merge_prefer=lambda h, p: h,
              get_async_client=AsyncMock(return_value=SimpleNamespace(request=request)),
              record_supabase_call=lambda **kw: None, _build_retry_count=lambda: 1,
              _retry_delay_seconds=lambda i: 0, asyncio=asyncio)
    for name, data in files.items():
        tree = ast.parse(data)
        tree.body = [f for f in tree.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and f.name in {"_insert_emotion_row", "_is_retryable_method", "sb_request",
                                    "sb_get", "sb_count"}]
        exec(compile(tree, name, "exec", flags=__future__.annotations.compiler_flag), ns)
    if case == "insert":
        with pytest.raises(HTTPException) as exc:
            asyncio.run(ns["_insert_emotion_row"](
                user_id=PATH, emotions=[], emotion_details=[], emotion_strength_avg=None,
                memo=BODY, memo_action=None, category=None, created_at="2026-12-16T00:00:00Z",
                is_secret=True))
        assert (exc.value.status_code, exc.value.detail) == (502, "Failed to save emotion log")
        ns["_sb_post_shared"].assert_awaited_once()
    else:
        if case == "count":
            assert asyncio.run(ns["sb_count"](PATH, params={})) == 0
        else:
            assert asyncio.run(ns["sb_request"]("GET", PATH)) is response
        assert request.await_count == 2
    return output.getvalue()


@pytest.mark.parametrize("case,markers", [
    ("insert", [BODY]), ("retry", [PATH, ERROR]), ("count", [BODY, PATH, ERROR])])
def test_response_and_transport_details_excluded(versions, case, markers):
    before, after = (exercise(source, case) for source in versions)
    assert all(value in before for value in markers)
    assert all(value not in after for value in (BODY, PATH, ERROR))
    assert ("attempt=1/2" if case == "retry" else "status=503") in after
