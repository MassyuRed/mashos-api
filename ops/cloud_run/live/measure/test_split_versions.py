"""Offline-only. Two distinct release trees, two interpreters, one throwaway PostgreSQL 17.

The API subprocess only receives synthetic requests. Its database calls go
back to the test's bounded SQL adapter over pipes. No listener or cloud keys.
"""
import asyncio
from contextlib import contextmanager, redirect_stdout
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

import httpx

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[4]), *sys.path]):
    from ops.cloud_run.live.measure import test_read_isolation, trial


WORKER = "65fabdb5f90f3bb492d6d73fedfd12816874bdf6"


def message(out, obj):
    out.write(json.dumps(obj).encode() + b"\n")
    out.flush()


def receive(stream):
    line = stream.readline(1024 * 1024)
    trial.require(line.endswith(b"\n"), "fixture-pipe")
    return json.loads(line)


async def serve_api(package, out):
    async def rpc(name, payload, **kwargs):
        message(out, ["rpc", name, payload])
        return httpx.Response(200, content=json.dumps(receive(sys.stdin.buffer)),
                              headers={"content-type": "application/json"})

    trial.check_package(package)
    with trial.application(package, rpc) as (app, _, _, identities):
        async with httpx.AsyncClient(base_url="https://api.invalid", trust_env=False,
                                     transport=httpx.ASGITransport(app=app)) as client:
            while True:
                request = receive(sys.stdin.buffer)
                if request == ["close"]:
                    break
                method, path, headers, uid, body = request
                identities[headers["authorization"].removeprefix("Bearer ")] = uid
                response = await client.request(method, path, headers=headers, content=body.encode())
                message(out, ["result", response.status_code, {"cache-control": response.headers.get("cache-control", "")},
                              response.json()])


@unittest.skipUnless(all(os.getenv(k) for k in ("EMLIS_TEST_API", "EMLIS_TEST_WORKER", "EMLIS_TEST_PG_BIN")),
                     "opt in with both release trees and local PG17")
class SplitVersions(unittest.TestCase):
    def test_current_api_and_worker(self):
        # A preceding test can already have imported the API release. Start
        # fresh, even when running the entire discovery suite in one process.
        env = {k: os.environ[k] for k in ("EMLIS_TEST_API", "EMLIS_TEST_WORKER", "EMLIS_TEST_PG_BIN")}
        env["EMLIS_RACE_LOOPBACK"] = os.environ.get("EMLIS_RACE_LOOPBACK", "0")
        subprocess.run([sys.executable, "-IB", str(Path(__file__).resolve()), "--fixture-worker"],
                       env=env, check=True, timeout=150)

    def exercise(self):
        release = Path(os.environ["EMLIS_TEST_WORKER"]).resolve(strict=True)
        doc = json.loads((release / "manifest.json").read_bytes())
        self.assertEqual((doc["commit"], doc["role"], doc["candidate_patches"]), (WORKER, "worker", {}))
        for filename, digest in doc["sha256"].items():
            self.assertEqual(sha256((release / filename).read_bytes()).hexdigest(), digest)

        application = trial.application
        sent, eligible = set(), set()

        @contextmanager
        def split(api, rpc):
            self.assertNotEqual(api, release)
            command = [sys.executable, "-IB", str(Path(__file__).resolve()), "--fixture-api", str(api)]
            # trial.run has already replaced os.environ with its fixture environment.
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=dict(os.environ)) as child:
                try:
                    lock = asyncio.Lock()
                    with patch.dict(os.environ, EMLIS_FREE_INITIAL_PAIR_OPT_IN="true"), \
                            application(release, rpc) as (_, worker, owner, identities):
                        async def forward(req):
                            self.assertEqual(req.url.host, "api.invalid")
                            headers = dict(req.headers)
                            uid = identities[headers["authorization"].removeprefix("Bearer ")]
                            async with lock:
                                message(child.stdin, [req.method, req.url.path, headers, uid, req.content.decode()])
                                while True:
                                    reply = await asyncio.wait_for(asyncio.to_thread(receive, child.stdout), 30)
                                    if reply[0] == "result":
                                        return httpx.Response(reply[1], headers=reply[2], json=reply[3])
                                    self.assertEqual(reply[0], "rpc")
                                    self.assertIn(reply[1], ("emlis_cloud_save", "emlis_thread_read",
                                                             "emlis_thread_context", "emlis_thread_history_read",
                                                             "emlis_thread_related_context"))
                                    result = await rpc(reply[1], reply[2])
                                    message(child.stdin, result.json())

                        with patch.object(httpx, "ASGITransport", return_value=httpx.MockTransport(forward)):
                            yield None, worker, owner, identities
                    message(child.stdin, ["close"])
                    self.assertEqual(child.wait(timeout=15), 0)
                finally:
                    if child.poll() is None:
                        child.kill()

        exercise = trial.wave

        async def check_wave(admin, client, worker, owner, identities, generate, *args, **kwargs):
            async def reply(packet):
                label, = set(re.findall(r"第[0-9]{3}回", json.dumps(packet, ensure_ascii=False)))
                sent.add(label)
                if packet.get("emlis_batch_eligible") is True:
                    eligible.add(label)
                return await generate(packet)
            return await exercise(admin, client, worker, owner, identities, reply, *args, **kwargs)

        with patch.object(trial, "application", split), patch.object(trial, "wave", check_wave):
            # Reuse all assertions, including second reads, wrong-owner 404s and response reordering.
            case = test_read_isolation.ReadIsolation("test_distinct_memos_and_out_of_order_replies")
            case.debug()
        self.assertEqual(len(sent), 100)
        self.assertTrue(eligible)


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--fixture-api":
    logging.disable(logging.CRITICAL)
    with redirect_stdout(sys.stderr):
        asyncio.run(serve_api(Path(sys.argv[2]), sys.__stdout__.buffer))

elif __name__ == "__main__" and sys.argv[1:] == ["--fixture-worker"]:
    SplitVersions("test_current_api_and_worker").exercise()
