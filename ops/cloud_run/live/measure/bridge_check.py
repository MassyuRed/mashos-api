"""Run in a dedicated Python process with Tornado 6.5.10 and a pinned bridge file.

python3 -IB bridge_check.py /path/to/analysis_jupyter_bridge.py

Two loopback-only simulations, 20 requests each. No model, Jupyter, or real key.
Print counts and timings only. Exit 0 if the queue failure and mitigation match.
"""
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import socket
import sys
import tempfile
import time
import types

import tornado
from tornado.httpclient import AsyncHTTPClient, HTTPRequest
from tornado.httpserver import HTTPServer
from tornado.netutil import bind_sockets
from tornado.web import Application, RequestHandler


BRIDGE_SHA = "5f45a1e6d8f7ed591231dc1d50ca0144e74e1e257e9182afc2d46c009ec1b408"
LOOPBACK = "127.0.0.1"
FAKE = "synthetic-test-local-only-never-real"
BODY = b'{"test":1}'
N = 20
DELAY = 3.4
PORTS = set()


def local_only(event, args):
    if event in ("socket.bind", "socket.connect"):
        addr = args[1]
        if (not isinstance(addr, tuple) or addr[0] != LOOPBACK
                or (addr[1] != 0 if event == "socket.bind" else addr[1] not in PORTS)):
            raise PermissionError()


def listen(handlers, servers):
    sockets = bind_sockets(0, address=LOOPBACK, family=socket.AF_INET)
    port = sockets[0].getsockname()[1]
    if port in {8000, 8888} or len(sockets) != 1:
        for sock in sockets:
            sock.close()
        raise RuntimeError()
    server = HTTPServer(Application(handlers))
    servers.append(server)
    server.add_sockets(sockets)
    PORTS.add(port)
    return "http://%s:%d" % (LOOPBACK, port)


class SimulatedModel(RequestHandler):
    def initialize(self, counts):
        self.counts = counts

    async def post(self):
        if self.request.headers.get("Authorization") != "Bearer " + FAKE or self.request.body != BODY:
            self.set_status(400)
            return
        c = self.counts
        c["received"] += 1
        c["active"] += 1
        c["peak"] = max(c["peak"], c["active"])
        try:
            await asyncio.sleep(DELAY)
            self.finish(BODY)
        finally:
            c["active"] -= 1


async def run(path):
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != BRIDGE_SHA:
        raise ValueError()
    bridge = types.ModuleType("bridge_local_check")
    exec(compile(data, "analysis_jupyter_bridge.py", "exec"), bridge.__dict__)
    servers, counts, rows = [], {}, []
    # The outer client has its own pool. The actual bridge still uses Tornado's
    # default shared client untouched, so only its queue can hit the 3 s timer.
    sender = AsyncHTTPClient(force_instance=True, max_clients=N)
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        fake = Path(temp) / "mock.env"
        fake.write_text(bridge.NaturalReplyBridge.key_name + "=" + FAKE + "\n")
        try:
            bridge.UPSTREAM = listen([(r"/v1/chat/completions", SimulatedModel,
                                       {"counts": counts})], servers) + "/v1/chat/completions"
            route, handler = bridge.default_handlers[1]
            if handler is not bridge.NaturalReplyBridge or route != "/cocolon-emlis/v1/chat/completions":
                raise ValueError()
            url = listen([(route, handler, {"key_path": str(fake)})], servers) + route
            for cap in (20, 8):
                counts.update(received=0, active=0, peak=0)
                gate = asyncio.Semaphore(cap)

                async def send():
                    async with gate:
                        req = HTTPRequest(url, method="POST", body=BODY, follow_redirects=False,
                                          headers={"Authorization": "Bearer " + FAKE,
                                                   "Content-Type": "application/json"},
                                          request_timeout=10, connect_timeout=4)
                        res = await sender.fetch(req, raise_error=False)
                        if res.code == 200 and res.body == BODY:
                            return 200
                        if res.code == 503 and json.loads(res.body) == {
                                "error": "analysis_bridge_unavailable", "status": 503}:
                            return 503
                        return 0

                start = time.monotonic()
                statuses = await asyncio.gather(*(send() for _ in range(N)))
                rows.append(dict(cap=cap, sent=N, ok=statuses.count(200),
                                 bridge_503=statuses.count(503), other=statuses.count(0),
                                 elapsed_ms=round((time.monotonic() - start) * 1000), **counts))
        finally:
            sender.close()
            for server in servers:
                server.stop()
            for server in servers:
                await server.close_all_connections()
            AsyncHTTPClient().close()
    return rows


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    sys.addaudithook(local_only)
    try:
        rows = asyncio.run(asyncio.wait_for(run(sys.argv[1]), timeout=21))
        match = all((r["ok"], r["bridge_503"], r["other"], r["received"], r["active"]) ==
                    (n, N-n, 0, n, 0) and r["peak"] <= r["cap"]
                    for r, n in zip(rows, (10, 20)))
        print(json.dumps(dict(tornado=list(tornado.version_info[:3]), delay_ms=3400,
                              matched=int(match), results=rows), separators=(",", ":")))
        sys.exit(0 if match else 1)
    except Exception:
        print('{"failed":1}')
        sys.exit(2)
