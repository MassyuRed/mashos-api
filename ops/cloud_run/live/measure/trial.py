"""Single-use, synthetic Free first replies in the isolated API image.

Use a dedicated process. Only the caller's async generate(packet) may perform
HTTP I/O. It must return OpenAI-compatible JSON, without retries or logging.
Neither credentials nor client identities are passed to the generator.
"""
import asyncio
from contextlib import ExitStack, asynccontextmanager, contextmanager
from contextvars import ContextVar
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
from statistics import median
import sys
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

import httpx

CANDIDATE = "f88336d171bd1159212b7fc63e7c63c256d228b2"
MODEL = "cocolon-qwen3.5-9b-natural"
ENDPOINT = "https://model.invalid/v1/chat/completions"
MEMO = "会議の資料を読み直した。終わって少し安心した。"
ORIGIN = "https://web.invalid"
SCHEMA = Path(__file__).resolve().with_name("schema.json")
_IN_GENERATOR = ContextVar("in_generator", default=False)


def require(ok, step):
    if not ok:
        raise RuntimeError(step)


def check_package(package, *, role="api", revision=CANDIDATE):
    doc = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    require(doc["commit"] == revision and doc["role"] == role and not doc["candidate_patches"], "candidate")
    for filename, digest in doc["sha256"].items():
        require(sha256((package / filename).read_bytes()).hexdigest() == digest, "image-checksum")


@contextmanager
def application(package, rpc):
    from contextlib import chdir

    network = httpx.AsyncHTTPTransport.handle_async_request

    async def guard(transport, req):
        require(_IN_GENERATOR.get(), "external-http")
        return await network(transport, req)

    def deny(*args, **kwargs):
        raise RuntimeError("unexpected-side-effect")

    async def noop(*args, **kwargs):
        return None

    async def profile(*args, **kwargs):
        return httpx.Response(200, json=[{"display_name": None}])

    async def tier(uid, **kwargs):
        result = await rpc("subscription_effective_tier", {"p_user_id": uid})
        return service.SubscriptionTier(result.json())

    runtime = package / "ai/services/ai_inference"
    with ExitStack() as stack:
        def replace(module, name, fn):
            stack.enter_context(patch.object(module, name, fn))

        replace(httpx.AsyncHTTPTransport, "handle_async_request", guard)
        replace(httpx.HTTPTransport, "handle_request", deny)
        replace(sys, "path", [str(package), *sys.path])
        stack.enter_context(chdir(package))
        from start_api import build_app
        require(Path(sys.modules["start_api"].__file__).resolve().parent == package, "launcher-path")
        app = build_app()
        import api_emotion_submit as submit
        import api_emlis_thread as threads
        import emotion_submit_service as service
        import emlis_thread_factory as factory
        import emlis_ai_context_service as context
        import emlis_thread_store as store
        import initial_worker as worker
        import supabase_client
        from home_gateway import command_gateway

        for module in (submit, threads, service, factory, context, store, worker, supabase_client):
            require(Path(module.__file__).resolve().parent == runtime, "module-path")
        identities = {}

        async def token(value):
            return identities[value]

        async def reader(value):
            require(value.startswith("Bearer "), "authorization")
            return identities[value.removeprefix("Bearer ")]

        replace(submit, "_resolve_user_id_from_token", token)
        replace(submit, "_ensure_supabase_config", lambda: None)
        replace(threads, "_require_user_id", reader)
        replace(service, "get_subscription_tier_for_user", tier)
        replace(context, "sb_get", profile)
        replace(service, "invalidate_prefix", noop)
        replace(command_gateway, "execute_cache_invalidation", noop)
        replace(service, "_start_post_submit_background_tasks", deny)
        replace(store, "sb_post_rpc", rpc)
        replace(supabase_client, "sb_post_rpc", rpc)
        yield app, worker, factory.application_thread_service(), identities


def timings(values):
    ms = sorted(1000 * x for x in values)
    return dict(min=round(ms[0], 1), p50=round(median(ms), 1),
                p95=round(ms[ceil(.95 * len(ms)) - 1], 1), max=round(ms[-1], 1))


async def wave(admin, client, worker, owner, identities, generate, n, limit, *, on_progress=None):
    """Report a single aggregate per attempted wave, including aborted waves.

    The synchronous callback receives a new, closed set of counters. It must
    never receive exceptions, request/response bodies, headers or identifiers.
    A caller's outer time limit cancels the coroutine before becoming a TimeoutError.
    """
    start = perf_counter()
    counts = dict(calls=0, completed=0, reread=0)
    status = "error"
    try:
        async with asyncio.timeout(420 if n == 100 else 240):
            row = await _exercise(admin, client, worker, owner, identities, generate, n, limit, counts)
        status = "ok"
        return row
    except (TimeoutError, asyncio.CancelledError):
        status = "timeout"
        raise
    finally:
        if on_progress is not None:
            on_progress(dict(users=n, status=status, calls=counts["calls"], completed=counts["completed"],
                             reread=counts["reread"], elapsed_ms=round((perf_counter() - start) * 1000)))


async def _exercise(admin, client, worker, owner, identities, generate, n, limit, counts):
    identities.clear()
    identities.update((str(uuid4()), str(uuid4())) for _ in range(n))
    with admin.transaction():
        for uid in identities.values():
            admin.execute("insert into auth.users values (%s)", [uid])
            admin.execute("insert into public.profiles values (%s,'free')", [uid])
    headers = {uid: {"authorization": "Bearer " + key, "origin": ORIGIN, "x-platform": "web"}
               for key, uid in identities.items()}
    saved, records, claimed, replies, visible, calls = {}, {}, {}, {}, {}, {}
    current = ContextVar("fixture_owner")
    active = peak = 0
    stop = asyncio.Event()
    original = type(owner).run_initial_job
    errors = []

    def abort(exc):
        # poll_initial owns its in-flight tasks and normally drains them on
        # stop. This trial has no live writes. Cancel the poller and its
        # outstanding calls immediately on the first error, without retries.
        if not errors:
            errors.append(exc)
            stop.set()
            poller.cancel()

    async def checked(operation, *args):
        # Stop new dispatch in the same loop turn as a failed save or read.
        try:
            await operation(*args)
        except Exception:
            stop.set()
            raise

    async def submit(uid):
        response = await client.post("/emotion/submit", headers={**headers[uid], "idempotency-key": str(uuid4())},
                                     json={"emotions": [{"type": "平穏", "strength": "medium"}],
                                           "memo": MEMO, "category": ["仕事"], "notify_friends": False})
        require(response.status_code == 200 and response.json()["status"] == "ok", "save")
        saved[uid] = perf_counter()
        records[uid] = response.json()["id"]

    async def adapter(req):
        nonlocal active, peak
        require(not stop.is_set(), "stopped")
        uid = current.get()
        require(uid not in calls and req.method == "POST" and str(req.url) == ENDPOINT, "model-call")
        packet = json.loads(req.content)
        require(packet.get("model") == MODEL and MEMO in json.dumps(packet["messages"], ensure_ascii=False),
                "model-packet")
        calls[uid] = None
        active += 1
        peak = max(active, peak)
        token = _IN_GENERATOR.set(True)
        before = perf_counter()
        try:
            counts["calls"] += 1
            result = await generate(packet)
            return httpx.Response(200, json=result)
        except Exception as exc:
            abort(exc)
            raise
        finally:
            calls[uid] = perf_counter() - before
            _IN_GENERATOR.reset(token)
            active -= 1

    async def read(uid, input_id, observation):
        path = "/emlis/threads/by-input/" + input_id
        for attempt in range(2):
            response = await client.get(path, headers=headers[uid])
            require(response.status_code == 200, "read-status")
            body = response.json()
            require(body["original"]["id"] == input_id and body["state"] == "COMPLETED"
                    and body["current_observation"] == observation and observation["text"].strip(), "read-content")
            if attempt == 0:
                visible[uid] = perf_counter()
        counts["reread"] += 1

    async def timed(service, **assignment):
        uid = assignment["user_id"]
        current.set(uid)
        try:
            require(uid in headers and uid not in claimed, "claim")
            claimed[uid] = perf_counter()
            result = await original(service, **assignment)
            require(result["state"] == "COMPLETED" and result.get("current_observation"), "reply")
            replies[uid] = perf_counter()
            counts["completed"] += 1
            tasks.create_task(checked(read, uid, assignment["input_id"], result["current_observation"]))
            return result
        except Exception as exc:
            abort(exc)
            raise
        finally:
            if len(replies) == n:
                stop.set()

    with patch.object(owner.natural_reply_source, "_transport", httpx.MockTransport(adapter)), \
         patch.object(type(owner), "run_initial_job", timed):
        start = perf_counter()
        async with asyncio.TaskGroup() as tasks:
            for uid in headers:
                tasks.create_task(checked(submit, uid))
            poller = tasks.create_task(worker.poll_initial(owner, stop, limit=limit))
    if errors:
        raise errors[0]
    require(set(headers) == saved.keys() == claimed.keys() == replies.keys() == visible.keys() == calls.keys(),
            "incomplete-wave")
    rows = admin.execute("""
        select owner_id::text, input_id::text from emlis_delivery.initial
        where owner_id=any(%s::uuid[]) and state='done' and claims=1 and token is null
    """, [list(headers)]).fetchall()
    require(len(rows) == n and dict(rows) == records and len(set(records.values())) == n, "database")
    require(1 <= peak <= limit and active == 0 and all(v == n for v in counts.values()), "concurrency")
    return dict(users=n, saved=len(saved), calls=len(calls), completed=len(replies), reread=len(visible), peak=peak,
                save_ms=timings(t - start for t in saved.values()),
                queue_ms=timings(max(0, claimed[k] - saved[k]) for k in saved),
                provider_ms=timings(calls.values()), reply_ms=timings(t - start for t in replies.values()),
                visible_ms=timings(t - start for t in visible.values()),
                within_20s=sum(t - start <= 20 for t in visible.values()))


@asynccontextmanager
async def local_client(package, rpc):
    with application(package, rpc) as (app, worker, owner, identities):
        async with httpx.AsyncClient(base_url="https://api.invalid", trust_env=False,
                                     transport=httpx.ASGITransport(app=app)) as client:
            yield client, worker, owner, identities


async def run(generate, *, package, worker_package=None, sizes=(1, 10, 100), limit=8, on_progress=None, exercise=None):
    from .database import database

    sizes = tuple(sizes)
    require(all(type(n) is int for n in sizes) and sizes in ((1,), (1, 10), (1, 10, 100), (10,), (100,)), "sizes")
    require(type(limit) is int and 1 <= limit <= 20, "limit")
    require(on_progress is None or callable(on_progress), "on-progress")
    package = Path(package).resolve(strict=True)
    check_package(package)
    binaries = Path(os.environ.get("EMLIS_TEST_PG_BIN", "/usr/lib/postgresql/17/bin")).resolve(strict=True)
    loopback = os.getenv("EMLIS_RACE_LOOPBACK") == "1"
    env = dict(PYTHON_DOTENV_DISABLED="1", HOME="/nonexistent", MYMODEL_CORS_ORIGINS=ORIGIN,
               ACTIVE_USERS_MIDDLEWARE_ENABLED="false", COCOLON_EMLIS_THREAD_MODE="active",
               COCOLON_EMLIS_THREAD_RELEASE_APPROVED="true", EMLIS_AI_RESPONSE_PROFILE="natural_reply.v1",
               COCOLON_EMLIS_CONTEXT_UPDATE="paid", EMLIS_OBSERVATION_MODEL_ENDPOINT=ENDPOINT,
               EMLIS_OBSERVATION_MODEL=MODEL, EMLIS_OBSERVATION_MODEL_API_KEY="trial")
    with patch.dict(os.environ, env, clear=True):
        async with database(binaries, loopback, SCHEMA) as (admin, rpc):
            if worker_package is None:
                endpoints = local_client(package, rpc)
            else:
                from .split import client_pair
                endpoints = client_pair(package, Path(worker_package).resolve(strict=True), rpc,
                                        exercise=exercise)
            async with endpoints as (client, worker, owner, identities):
                if exercise is not None:
                    require(worker_package is not None, "separate-releases")
                    return await exercise(admin, client, worker, owner, identities, generate)
                result = []
                for n in sizes:
                    flagged = 0

                    async def tracked(packet):
                        nonlocal flagged
                        if packet.get("emlis_batch_eligible") is True:
                            flagged += 1
                        return await generate(packet)

                    row = await wave(admin, client, worker, owner, identities, tracked, n, limit,
                                     on_progress=on_progress)
                    if worker_package is not None:
                        require((n == 1 and flagged == 0) or (n > 1 and 0 < flagged <= n), "worker-signals")
                        row["eligible"] = flagged
                    result.append(row)
                return result
