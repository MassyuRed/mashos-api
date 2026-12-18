"""Use a recording HTTPS stub in place of the external provider, including on the API turn."""
import asyncio
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from ops.cloud_run.live.measure import cmee, entry, trial
sys.path.pop(0)

VARS = ("EMLIS_TEST_API", "EMLIS_TEST_WORKER", "EMLIS_TEST_PG_BIN")


@unittest.skipUnless(all(os.environ.get(name) for name in VARS), "Needs both pinned builds and disposable PG17")
class CustomerPath(unittest.TestCase):
    def test_provider_boundary(self):
        # Each simulation imports the worker package into a clean interpreter.
        env = {k: os.environ[k] for k in VARS}
        env["EMLIS_RACE_LOOPBACK"] = os.getenv("EMLIS_RACE_LOOPBACK", "0")
        for option in ("complete", "stop"):
            with self.subTest(option=option):
                subprocess.run([sys.executable, "-IB", str(Path(__file__).resolve()), option],
                               env=env, timeout=180, check=True)


async def exercise(fail):
    logging.disable(logging.CRITICAL)
    api = Path(os.environ["EMLIS_TEST_API"])
    worker = Path(os.environ["EMLIS_TEST_WORKER"])
    endpoint = "https://example.invalid/v1/chat/completions"
    key = "trial-only-not-a-real-key-00000"
    traces = []

    async def offline(transport, request):
        assert str(request.url) == endpoint and request.headers["authorization"] == "Bearer " + key
        assert key not in os.environ.values() and request.method == "POST"
        data = json.loads(request.content)
        material = json.dumps(data["messages"], ensure_ascii=False)
        assert key not in material and "emlis-fixture" not in material
        n = len(traces)
        assert n < len(cmee.CASES)
        tier, count = cmee.CASES[n]
        assert (cmee.QUESTION if count else trial.MEMO) in material
        assert [line in material for line in cmee.ANSWERS] == [i < count for i in range(3)]
        traces.append((tier, count))
        if fail and n == 3:
            return httpx.Response(503, content=b"do-not-copy-diagnostics")
        text = {0:entry.FIXTURE, 1:"その時は重かったのですね。", 3:"その時は苦しかったのですね。"}[count]
        return httpx.Response(200, json=dict(model=entry.MODEL, choices=[
            dict(finish_reason="stop", message=dict(role="assistant", content=text))]))

    with patch.object(entry, "HOST", sha256(b"example.invalid").hexdigest()), \
            patch.object(httpx.AsyncHTTPTransport, "handle_async_request", offline):
        report = await entry.check_cmee(True, api, (endpoint, key, entry.MODEL), worker)
    if fail:
        assert report == dict(ok=False, cmee_done=3, stage="provider", calls=4, received=3, code=503), report
        assert traces == list(cmee.CASES[:4])
    else:
        assert set(report) == {"ok", "cmee_ms"} and report["ok"] is True, report
        assert len(report["cmee_ms"]) == 5 and traces == list(cmee.CASES)


if __name__ == "__main__":
    assert sys.argv[1:] in (["stop"], ["complete"]) and __debug__
    asyncio.run(exercise(sys.argv[1] == "stop"))
