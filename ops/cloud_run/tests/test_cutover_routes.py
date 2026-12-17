"""Repeat the routing and access checks on the candidate image sources, offline."""
import asyncio
import os
import re
from unittest.mock import patch

from ops.cloud_run.tests.test_cutover_payments import api, release  # noqa: F401
from ops.cloud_run.tests.test_cors_candidate import KEYED, PIECE, MAP

PUBLIC = ("/healthz", "/app/bootstrap")
MEMBER = ("/ranking/emotions", "/ranking/emotions/self", "/nexus/emotion-ranking",
          "/piece/library", "/account/web-push/config")
RETIRED = ("/ranking/input_count", "/profile-create/questions", "/mymodel/qna/discoveries/history")
ROUTES = (("/emotion/submit", "POST", KEYED), ("/emotion/piece/preview", "POST", PIECE),
          ("/emotion/piece/save", "POST", PIECE), ("/emotion/piece/id/visibility", "PATCH", PIECE),
          ("/emotion/piece/id", "DELETE", KEYED), ("/self-structure/latest?ensure=false&background=true", "GET", MAP))


def test_access(api):
    async def run():
        async with api.client as client:
            for status, paths in [(200, PUBLIC), (401, MEMBER), (410, RETIRED)]:
                for path in paths:
                    response = await client.get(path)
                    assert response.status_code == status, (path, response.status_code)
                    assert "location" not in response.headers
                    assert response.json() and b'onrender.com' not in response.content.lower()
    asyncio.run(run())


def test_actual_web_origins(api):
    from start_api import build_app
    import httpx
    origins = ("https://emlis.app", PREVIEW)
    assert re.fullmatch(r"https://emlis-web-git-[a-z0-9-]+\.vercel\.app", PREVIEW)
    async def run():
        with patch.dict(os.environ, MYMODEL_CORS_ORIGINS=",".join(origins)):
            app = build_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="https://api.invalid", trust_env=False) as client:
            for origin in (*origins, "https://emlis.app.example.org", PREVIEW+".example.org",
                           "https://another-preview.vercel.app", "http://emlis.app", "null"):
                for path, method, keys in ROUTES:
                    res = await client.options(path, headers={"origin": origin,
                        "access-control-request-method": method,
                        "access-control-request-headers": ", ".join(sorted(keys))})
                    if origin in origins:
                        assert res.status_code == 200 and res.headers.get("access-control-allow-origin")==origin
                        assert keys <= {v.strip().lower() for v in res.headers["access-control-allow-headers"].split(",")}
                        assert method in res.headers["access-control-allow-methods"].split(", ")
                    else:
                        assert res.status_code == 403 and "access-control-allow-origin" not in res.headers
        await api.client.aclose()
    asyncio.run(run())


PREVIEW = os.environ.get("EMLIS_PREVIEW_TEST_ORIGIN","https://emlis-web-git-qa.vercel.app")


def test_owner_probe_on_actual_tokyo_release(api):
    """Exercise the precise checks used on first opening against the pinned FastAPI app."""
    from pathlib import Path
    import runpy
    guard = runpy.run_path(str(Path(__file__).resolve().parents[1] / "provision/api_access.py"))

    async def run():
        async with api.client as client:
            loop = asyncio.get_running_loop()
            visited = []

            def fetch(url, method, headers):
                assert method in ("GET", "OPTIONS")
                assert not any(k.lower() in ("authorization", "cookie") for k in headers)
                coro = client.request(method, url, headers=headers, follow_redirects=False)
                result = asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=10)
                visited.append((method, result.status_code))
                return result.status_code, result.headers, result.content

            await asyncio.to_thread(guard["probe"], "https://api.invalid", ["https://web.invalid"], fetch)
            assert visited == ([("GET", 200)] * 2 + [("GET", 401)] * 6 + [("GET", 410)] * 3
                               + [("OPTIONS", 200), ("OPTIONS", 403)])
    asyncio.run(run())
