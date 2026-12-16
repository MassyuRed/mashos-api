"""Full candidate API, in-process ASGI. No sockets, credentials or live services."""
import asyncio
import os
from pathlib import Path
import runpy
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4


def test_web_origins(tmp_path):
    ops = Path(__file__).resolve().parents[1]
    stage = runpy.run_path(str(ops / "stage.py"))
    target = tmp_path / "api"
    stage["stage"](ops.parents[1], "api", target, candidate=True)
    subprocess.run([sys.executable, "-P", "-B", __file__, str(target)],
                   cwd=tmp_path, env={"PATH": os.environ["PATH"]}, check=True, timeout=90)


WEB = "https://web.invalid"
PREVIEW = "https://preview.invalid:8443"
FOREIGN = "https://web.invalid.other.invalid"
SUBMIT = "/emotion/submit"
COMMON = {"authorization", "content-type", "x-platform"}
KEYED = COMMON | {"idempotency-key"}
PIECE = KEYED | {"x-piece-" + name for name in (
    "image-policy", "image-quota", "publication", "palette", "decoration-palette",
    "color-palette", "layout-edit", "plus-editor")}
MAP = COMMON | {"x-watashi-map-" + name for name in (
    "renderer", "continuation", "continuation-items", "continuation-status", "retained-read")}


async def probe():
    import httpx
    from start_api import build_app

    def client(origins):
        if origins is None:
            os.environ.pop("MYMODEL_CORS_ORIGINS", None)
        else:
            os.environ["MYMODEL_CORS_ORIGINS"] = origins
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=build_app()),
                                 base_url="https://api.invalid", trust_env=False)

    async def preflight(api, origin, method="POST", path=SUBMIT, headers=KEYED):
        return await api.options(path, headers={
            "Origin": origin, "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": ", ".join(sorted(headers))})

    def denied(response):
        assert response.status_code == 403 and "access-control-allow-origin" not in response.headers

    def approved(response, origin):
        assert response.headers["access-control-allow-origin"] == origin
        assert "origin" in response.headers["vary"].lower()

    for setting in (None, "", "*", WEB + ",*", WEB + ",", WEB + "/path", WEB + "/",
                    "http://web.invalid", "null", "https://user@web.invalid", WEB + ":65536"):
        async with client(setting) as api:
            denied(await preflight(api, WEB))
            assert (await api.get("/healthz")).status_code == 200

    async with client(WEB + ", " + PREVIEW) as api:
        import api_emotion_submit as route
        import emotion_submit_service as submit
        import emlis_thread_factory as factory
        import supabase_client
        from home_gateway import command_gateway

        # Exercise the real middleware, endpoint and submission proof. Replace
        # only identity, downstream calls, storage and side effects in this child.
        key, user = str(uuid4()), str(uuid4())
        provider = AsyncMock(side_effect=AssertionError("unexpected generation"))
        factory.application_thread_service = lambda: SimpleNamespace(
            response_profile="natural_reply.v1", natural_reply_source=provider)
        route._resolve_user_id_from_token = AsyncMock(return_value=user)
        route._ensure_supabase_config = lambda: None
        submit.invalidate_prefix = AsyncMock()
        command_gateway.execute_cache_invalidation = AsyncMock()
        submit._start_post_submit_background_tasks = Mock()
        submit.get_subscription_tier_for_user = AsyncMock(return_value=submit.SubscriptionTier.FREE)
        seen = []

        async def rpc(name, payload, **kwargs):
            assert name == "emlis_submit_once" and payload["p_user_id"] == user
            seen.append(payload["p_submission_id"])
            return httpx.Response(200, json={"inserted": {
                **payload["p_record"], "id": payload["p_input_id"], "user_id": user},
                "submission_id": payload["p_submission_id"], "initial_queued": True})

        supabase_client.sb_post_rpc = rpc
        for origin in (WEB, PREVIEW):
            for path, verb, names in (
                (SUBMIT, "POST", KEYED), ("/emotion/piece/preview", "POST", PIECE),
                ("/emotion/piece/save", "POST", PIECE), ("/emotion/piece/id/visibility", "PATCH", PIECE),
                ("/emotion/piece/id", "DELETE", KEYED), ("/self-structure/latest?ensure=false&background=true", "GET", MAP)):
                response = await preflight(api, origin, verb, path, names)
                assert response.status_code == 200
                approved(response, origin)
                assert names <= {n.strip().lower() for n in
                                 response.headers["access-control-allow-headers"].split(",")}
                assert verb in response.headers["access-control-allow-methods"].split(", ")

        body = {"emotions": [{"type": "平穏", "strength": "medium"}], "category": ["仕事"],
                "memo": "会議の資料を読み直した。", "notify_friends": False}
        headers = {"Authorization": "Bearer synthetic", "X-Platform": "web",
                   "Idempotency-Key": key, "Accept": "application/json"}
        for origin in (FOREIGN, "https://other.invalid", "null", WEB + ":8443", "http://web.invalid"):
            denied(await preflight(api, origin))
            denied(await api.post(SUBMIT, headers={**headers, "Origin": origin}, json=body))
        denied(await api.post(SUBMIT, headers=[("Origin", WEB), ("Origin", FOREIGN)], json=body))
        denied(await api.post(SUBMIT, headers={"Origin": FOREIGN, "Content-Type": "text/plain"},
                              content="synthetic"))
        for origin in (WEB, None):
            response = await api.post(SUBMIT, json=body, headers={"Origin": origin} if origin else {})
            assert response.status_code == 401
            if origin:
                approved(response, origin)
        route._resolve_user_id_from_token.assert_not_awaited()
        assert not seen
        response = await api.post(SUBMIT, json=body, headers={**headers, "Origin": WEB})
        assert response.status_code == 200 and seen == [key]
        approved(response, WEB)
        route._resolve_user_id_from_token.assert_awaited_once_with("synthetic")
        provider.assert_not_awaited()
        assert key not in response.text and key not in str(response.headers)
        bad = await api.post(SUBMIT, json=body, headers={**headers, "Origin": WEB,
                                                        "Idempotency-Key": "invalid"})
        assert bad.status_code == 400 and seen == [key]
        approved(bad, WEB)
        native = await api.post(SUBMIT, json=body, headers={**headers, "X-Platform": "ios"})
        assert native.status_code == 200 and seen == [key, key]
        assert "access-control-allow-origin" not in native.headers


if __name__ == "__main__":
    os.environ.clear()
    os.environ.update(PYTHON_DOTENV_DISABLED="1", HOME="/nonexistent",
                      COCOLON_EMLIS_THREAD_MODE="active", COCOLON_EMLIS_THREAD_RELEASE_APPROVED="true",
                      ACTIVE_USERS_MIDDLEWARE_ENABLED="false")
    blocked = []

    def audit(event, args):
        if event == "socket.bind" and args[1][:2] == ("::1", 0):
            raise OSError("IPv6 loopback probe disabled")
        if event in {"socket.bind", "socket.connect", "socket.getaddrinfo", "socket.sendto"}:
            blocked.append(event)
            raise AssertionError("network access disabled")

    sys.addaudithook(audit)
    sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
    asyncio.run(probe())
    assert not blocked
