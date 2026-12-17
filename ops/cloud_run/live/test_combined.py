"""Run a single source tree as an ASGI API and as a supervised worker, offline."""
import asyncio
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4


def test_integrated_runtime(tmp_path):
    from ops.cloud_run.live.combined import build, INFERENCE, OPS, STAGE, REPOSITORY

    root = tmp_path / "both"
    pinned, modified = build(root)
    assert {INFERENCE / name for name in (
        "api_emotion_submit.py", "app.py", "initial_submission.py", "astor_worker.py",
        "initial_worker.py", "emlis_cloud_transport.py", "emotion_notification.py",
    )} <= set(modified)
    for path, content in STAGE["blobs"](REPOSITORY, pinned, f"{INFERENCE}/requirements.txt",
                                       STAGE["TARGETS"]["api"][1]):
        if INFERENCE in Path(path).parents:
            continue
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    shutil.copyfile(OPS / "start_api.py", root / "start_api.py")
    subprocess.run([sys.executable, "-B", "-P", str(Path(__file__).resolve()), str(root)],
                   cwd=root, env={"PATH":os.environ["PATH"], "PYTHONPATH":os.getenv("PYTHONPATH","")},
                   check=True, timeout=90)


def offline():
    os.environ.clear()
    os.environ.update(PYTHON_DOTENV_DISABLED="1", HOME="/nonexistent",
                      COCOLON_EMLIS_THREAD_MODE="active", COCOLON_EMLIS_THREAD_RELEASE_APPROVED="true",
                      ACTIVE_USERS_MIDDLEWARE_ENABLED="false", MYMODEL_CORS_ORIGINS="https://web.invalid")
    attempts = []

    def audit(event, args):
        if event == "socket.bind" and args[1][:2] == ("::1", 0):
            raise OSError("IPv6 unavailable")
        if event in {"socket.bind", "socket.connect", "socket.getaddrinfo", "socket.sendto"}:
            attempts.append(event)
            raise AssertionError("Network disabled")

    sys.addaudithook(audit)
    return attempts


async def exercise_api(app):
    import httpx
    import api_emotion_submit as route
    import emotion_submit_service as service
    import supabase_client
    from home_gateway import command_gateway

    actor, key = str(uuid4()),str(uuid4())
    route._resolve_user_id_from_token = AsyncMock(return_value=actor)
    route._ensure_supabase_config = lambda: None
    service.invalidate_prefix = AsyncMock()
    service._start_post_submit_background_tasks = Mock()
    command_gateway.execute_cache_invalidation = AsyncMock()
    service.get_subscription_tier_for_user = AsyncMock(return_value=service.SubscriptionTier.FREE)
    calls = []

    async def gateway(name, args, **kwargs):
        calls.append(name)
        assert args["p_user_id"] == actor and args["p_submission_id"] == key
        assert args["p_record"]["notify_followers"] is False
        return httpx.Response(200, json={"inserted": {**args["p_record"], "user_id": actor,
                              "id":args["p_input_id"]}, "queued":True, "first_request":True})

    supabase_client.sb_post_rpc = gateway
    async with httpx.AsyncClient(base_url="https://api.invalid",
                                 transport=httpx.ASGITransport(app=app),trust_env=False) as client:
        assert (await client.get("/healthz")).status_code == 200
        assert (await client.get("/emotion/piece/history")).status_code == 401
        origin = "https://web.invalid"
        headers = {"origin":origin,"authorization":"Bearer synthetic","idempotency-key":key,"x-platform":"web"}
        path = "/emotion/submit"
        args = {"emotions":[{"type":"平穏","strength":"medium"}],"memo":"資料を読み直した。",
                "category":["仕事"], "notify_friends":False}
        response = await client.options(path,headers={"origin":origin,"access-control-request-method":"POST",
                      "access-control-request-headers":"authorization,idempotency-key,x-platform,content-type"})
        assert response.status_code == 200 and response.headers["access-control-allow-origin"]==origin
        assert "idempotency-key" in response.headers["access-control-allow-headers"].lower()
        for rejected in ("null", "https://web.invalid.other.invalid", "http://web.invalid", "https://other.invalid"):
            assert (await client.post(path, headers={**headers,"origin":rejected}, json=args)).status_code==403
        assert not calls
        response = await client.post(path, headers=headers, json=args)
        assert response.status_code == 200 and key not in response.text
        assert calls == ["emlis_cloud_save"]
        service._start_post_submit_background_tasks.assert_not_called()


def exercise_worker(service):
    import astor_worker
    import initial_worker
    import emotion_notification
    import aggregate_effects
    import pattern_effects

    assert callable(emotion_notification.settle_once)
    assert callable(aggregate_effects.queue_aggregate)
    assert callable(pattern_effects.process_pattern)
    entered = []

    async def supervise(owner, stop_event, aggregate_loop, *, post_save_loop):
        assert owner is service and aggregate_loop is astor_worker._aggregate_loop
        stop_event.set()
        await post_save_loop(stop_event)
        entered.append(True)

    initial_worker.supervise = supervise
    astor_worker.main()
    assert entered == [True]


if __name__ == "__main__":
    blocked = offline()
    root = Path(sys.argv[1]).resolve()
    sys.path.insert(0,str(root))
    from start_api import build_app
    application = build_app()
    import emlis_thread_factory

    owner = SimpleNamespace(response_profile="natural_reply.v1",enforce_application_policy=True,
                            natural_reply_source=AsyncMock(),paid_question_policy=True,store=object())
    emlis_thread_factory.application_thread_service = lambda: owner
    asyncio.run(exercise_api(application))
    exercise_worker(owner)
    owner.natural_reply_source.assert_not_awaited()
    assert not blocked and not (root / "ai/data/raw").exists()
