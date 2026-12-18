"""Offline Chromium companion. No live AI, user credentials, cloud or production DB."""
import asyncio
import json
import logging
import os
from pathlib import Path
import socket
from unittest.mock import patch

import httpx
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
import uvicorn

from . import entry, trial


class Browser:
    async def answer(self, payload):
        raise ValueError("unexpected interactive generation")

    async def __call__(self, admin, client, worker, owner, identities, generate):
        accounts = {f"emlis-fixture-{tier}": tier for tier in ("free", "plus", "premium")}
        with admin.transaction():
            for index, (key, tier) in enumerate(accounts.items(), 1):
                identities[key] = uid = f"00000000-0000-4000-8000-{index:012d}"
                admin.execute("insert into auth.users values (%s)", [uid])
                admin.execute("insert into public.profiles values (%s,%s)", [uid, tier])

        async def proxy(request):
            headers = {k: v for k, v in request.headers.items()
                       if k in {"authorization", "content-type", "x-platform", "idempotency-key", "origin"}}
            token = headers.get("authorization", "").removeprefix("Bearer ")
            if token not in accounts:
                return JSONResponse({}, status_code=401)
            target = request.url.path
            body = await request.body()
            if target == "/emotion/submit":
                if len(body) > 2048 or json.loads(body).get("memo") != trial.MEMO:
                    return JSONResponse({}, status_code=400)
            reply = await client.request(request.method, target, headers=headers, content=body)
            data = reply.json()
            print(accounts[token], request.method, reply.status_code, data.get("state", "-"), flush=True)
            return JSONResponse(data, status_code=reply.status_code, headers={"Cache-Control": "private, no-store"})

        async def model(request):
            trial.require(request.method == "POST" and str(request.url) == trial.ENDPOINT, "model")
            return httpx.Response(200, json=await generate(json.loads(request.content)))

        app = Starlette(routes=[Route("/emotion/submit", proxy, methods=["POST"]),
                                Route("/emotion/history/search", proxy, methods=["POST"]),
                                Route("/emlis/threads/by-input/{id:uuid}", proxy, methods=["GET"])])
        stop = asyncio.Event()
        with socket.socket() as sock, patch.object(owner.natural_reply_source, "_transport", httpx.MockTransport(model)):
            sock.bind(("127.0.0.1", 0))
            cfg = uvicorn.Config(app, access_log=False, log_config=None, lifespan="off", proxy_headers=False)
            server = uvicorn.Server(cfg)
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(worker.poll_initial(owner, stop, limit=1))
                try:
                    print("EMLIS_CMEE_PORT=" + str(sock.getsockname()[1]), flush=True)
                    async with asyncio.timeout(1200):
                        await server.serve(sockets=[sock])
                finally:
                    stop.set()


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    fixture = entry.Generate(False, None, ("", "", ""))
    try:
        asyncio.run(trial.run(fixture, package=Path(os.environ["EMLIS_TEST_API"]),
                              worker_package=Path(os.environ["EMLIS_TEST_WORKER"]), exercise=Browser()))
    except KeyboardInterrupt:
        # Uvicorn re-raises the stop signal after draining its loopback socket.
        pass
