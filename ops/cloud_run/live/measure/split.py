"""Two fixed releases in separate processes sharing one synthetic DB.

Only the worker-side fixture can use the trial generator. No listener, access
token, third-party URL or live database configuration goes to the API process.
"""
import asyncio
from contextlib import asynccontextmanager
from itertools import count
import json
import logging
import os
from pathlib import Path
import socket
import re
import sys
from unittest.mock import patch

import httpx

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from ops.cloud_run.live.measure import trial

WORKER = "65fabdb5f90f3bb492d6d73fedfd12816874bdf6"
ALLOWED = ("emlis_cloud_save", "emlis_thread_read", "emlis_thread_context",
           "emlis_thread_history_read", "emlis_thread_related_context", "subscription_effective_tier", "emlis_thread_commit")
MAX = 1024 * 1024


@asynccontextmanager
async def channel(sock, handle, *, closed=None):
    # Independent ids permit out-of-order HTTP responses and nested SQL calls.
    reader, writer = await asyncio.open_connection(sock=sock, limit=MAX)
    sequence, pending = count(), {}

    async def send(kind, ticket, value):
        line = json.dumps([kind, ticket, value], separators=(",", ":")).encode()
        trial.require(len(line) < MAX, "frame")
        writer.write(line + b"\n")
        await writer.drain()

    async def ask(*values):
        ticket = next(sequence)
        pending[ticket] = future = asyncio.get_running_loop().create_future()
        try:
            await send("call", ticket, values)
            return await future
        finally:
            del pending[ticket]

    async def respond(ticket, payload):
        await send("return", ticket, await handle(*payload))

    async def read(group):
        while True:
            raw = await reader.readline()
            if raw == b"" and closed is not None:
                closed.set()
                return
            trial.require(raw.endswith(b"\n"), "pipe")
            kind, ticket, payload = json.loads(raw)
            if kind == "call":
                group.create_task(respond(ticket, payload))
            elif kind == "return":
                future = pending.get(ticket)
                if future is not None and not future.cancelled():
                    future.set_result(payload)
            else:
                raise RuntimeError("fixture-protocol")

    try:
        async with asyncio.TaskGroup() as group:
            pump = group.create_task(read(group))
            try:
                yield ask
            finally:
                pump.cancel()
    finally:
        writer.close()
        await writer.wait_closed()


async def api_process(folder, fd, interactive=False):
    trial.check_package(folder)
    done = asyncio.Event()

    async def rpc(name, payload, **kwargs):
        trial.require(name in ALLOWED, "api-rpc")
        # A JSON null is different from an empty body for unknown thread ids.
        result = await ask(name, payload)
        return httpx.Response(200, content=json.dumps(result), headers={"content-type": "application/json"})

    async def serve(method, path, headers, uid, body):
        trial.require((method == "POST" and interactive and re.fullmatch(
                      r"/(?:emlis/threads/[a-f0-9-]{36}/(?:answers|actions)|emotion/history/search)", path)) or
                      (method == "POST" and path == "/emotion/submit") or
                      (method == "GET" and path.startswith("/emlis/threads/by-input/")), "path")
        identities[headers["authorization"].removeprefix("Bearer ")] = uid
        response = await client.request(method, path, headers=headers, content=body.encode())
        return response.status_code, response.headers.get("cache-control", ""), response.json()

    async def reply(request):
        trial.require(interactive and request.method == "POST" and str(request.url) == trial.ENDPOINT,
                      "answer-transport")
        return httpx.Response(200, json=await ask("answer_model", json.loads(request.content)))

    with trial.application(folder, rpc) as (app, _, _, identities):
        if interactive:
            import api_emotion_history_search as history
            import emotion_submit_service as submit_service

            async def search(*, params):
                return httpx.Response(200, json=await ask("history_list", params))

            history._sb_get_emotions = search
            async def submit_user(t):
                return identities[t]
            history._resolve_user_id_from_token = submit_user
            history.get_subscription_tier_for_user = submit_service.get_subscription_tier_for_user
            import emlis_thread_factory as factory
            import api_emlis_thread as threads
            create = factory.application_thread_service

            def app_owner():
                service = create()
                service.natural_reply_source._transport = httpx.MockTransport(reply)
                return service

            async def skip_refresh(*args, **kwargs):
                # The paid answer is persisted. No map generation in this initial-reply trial.
                return None

            factory.application_thread_service = app_owner
            threads._refresh_map_after_answer = skip_refresh
        async with httpx.AsyncClient(base_url="https://api.invalid", trust_env=False,
                                     transport=httpx.ASGITransport(app=app)) as client:
            async with channel(socket.socket(fileno=fd), serve, closed=done) as ask:
                await ask("ready", None)
                await done.wait()  # Parent closes the private pipe on completion.


@asynccontextmanager
async def client_pair(api, release, rpc, *, exercise=None):
    trial.check_package(release, role="worker", revision=WORKER)
    trial.require(release != api, "separate-releases")
    ready = asyncio.Event()

    async def database(name, payload):
        if name == "ready":
            ready.set()
            return None
        if name == "history_list" and exercise is not None:
            return (await rpc(name, payload)).json()
        if name == "answer_model" and exercise is not None:
            return await exercise.answer(payload)
        trial.require(name in ALLOWED, "api-rpc")
        return (await rpc(name, payload)).json()

    async def forward(req):
        trial.require(req.url.host == "api.invalid", "fixture-origin")
        uid = identities[req.headers["authorization"].removeprefix("Bearer ")]
        status, cache, body = await ask(req.method, req.url.path, dict(req.headers), uid, req.content.decode())
        return httpx.Response(status, headers={"cache-control": cache}, json=body)

    # trial.run replaced os.environ with the fixture environment before entry.
    parent, child = socket.socketpair()
    with parent, child:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-IB", str(Path(__file__).resolve()), "--interactive" if exercise is not None else "--api", str(api), str(child.fileno()),
            pass_fds=(child.fileno(),), env=dict(os.environ), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        child.close()
        try:
            async with channel(parent, database) as ask:
                with patch.dict(os.environ, EMLIS_INITIAL_CONCURRENCY="8", EMLIS_FREE_INITIAL_PAIR_OPT_IN="true"), \
                        trial.application(release, rpc) as (_, worker, owner, identities):
                    await asyncio.wait_for(ready.wait(), 90)
                    async with httpx.AsyncClient(base_url="https://api.invalid", trust_env=False,
                                                 transport=httpx.MockTransport(forward)) as client:
                        yield client, worker, owner, identities
            trial.require(await asyncio.wait_for(proc.wait(), 10) == 0, "api-stop")
        finally:
            if proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
            try:
                await asyncio.wait_for(proc.wait(), 5)
            except TimeoutError:
                proc.kill()
                await proc.wait()


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] in {"--api", "--interactive"}:
    logging.disable(logging.CRITICAL)
    asyncio.run(api_process(Path(sys.argv[2]), int(sys.argv[3]), sys.argv[1] == "--interactive"))
