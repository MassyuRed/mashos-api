"""Reject unexpected credentials, packets and secondary HTTP destinations."""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import httpx

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[4]), *sys.path]):
    from ops.cloud_run.live.measure import entry, trial

E = vars(entry)
testpath = "https://example.invalid/inference/v1/chat/completions"
packet = {"model":E["MODEL"],"temperature":0,"stream":False,"max_tokens":2048,
          "chat_template_kwargs":{"enable_thinking":False},"messages":[{"role":"user","content":"架空入力"}]}


class Guard(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(E["valid_endpoint"].__globals__,
                                     HOST=E["hashlib"].sha256(b"example.invalid").hexdigest()))

    def test_reject(self):
        self.assertTrue(E["valid_endpoint"](testpath))
        for url in (testpath+"?extra",testpath+"#hash",testpath.replace("https","http"),
                    testpath.replace("invalid","invalid.other"),testpath.replace("inference","..")):
            self.assertFalse(E["valid_endpoint"](url))

    def test_redirect(self):
        async def task():
            calls=[]
            def fake(request):
                calls.append(str(request.url))
                return httpx.Response(307,headers={"Location":"https://other.invalid/"})
            async with httpx.AsyncClient(transport=httpx.MockTransport(fake),follow_redirects=False) as client:
                p=E["Generate"](True,client,(testpath,"f"*28,E["MODEL"]))
                with self.assertRaises(ValueError):
                    await p(packet)
                with self.assertRaises(ValueError):
                    await p(packet)
                self.assertEqual(p.error,"provider")
                self.assertEqual(calls,[testpath])
        asyncio.run(task())

    def test_count_before_network(self):
        p=E["Generate"](True,None,(testpath,"f"*28,E["MODEL"]))
        p.calls=111
        self.assertRaises(ValueError,asyncio.run,p(packet))
        self.assertEqual(p.error,"counts")

    def test_malformed_before_network(self):
        p=E["Generate"](True,None,(testpath,"f"*28,E["MODEL"]))
        self.assertRaises(ValueError,asyncio.run,p(dict(packet,stream=True)))
        self.assertEqual(p.calls,0)
        self.assertRaises(ValueError,E["Generate"],False,None,("","unexpected",""))


def progress(n, **updates):
    row = dict(users=n, status="ok", calls=n, completed=n, reread=n, elapsed_ms=1250)
    return {**row, **updates}


class FailureReports(unittest.TestCase):
    def exercise(self, run, *, shorten=False):
        original = asyncio.wait_for

        async def wait(call, *, timeout):
            self.assertEqual(timeout, 540)
            return await original(call, timeout=.05 if shorten else timeout)

        with patch.object(trial, "run", run), patch.object(asyncio, "wait_for", wait), \
                patch.object(entry, "HOST", entry.hashlib.sha256(b"example.invalid").hexdigest()), \
                patch.object(httpx.AsyncHTTPTransport, "handle_async_request") as request:
            result = asyncio.run(entry.measure(True, Path("/unused"), (testpath, "f"*28, entry.MODEL)))
            request.assert_not_called()
            return result

    def test_retains_aggregate_after_outer_timeout(self):
        partial = progress(100, status="timeout", calls=54, completed=43, reread=41, elapsed_ms=419999)

        async def pending(provider, *, on_progress, **kwargs):
            provider.calls, provider.received = 65, 54
            on_progress(progress(1))
            on_progress(progress(10))
            try:
                await asyncio.Event().wait()
            finally:
                on_progress(partial)

        result = self.exercise(pending, shorten=True)
        self.assertEqual(result, dict(ok=False, stage="timeout", code=0, calls=65, received=54,
                                     origin="unknown", progress=[progress(1), progress(10), partial]))

    def test_provider_error_does_not_include_body_or_mutable_data(self):
        async def fail(provider, *, on_progress, **kwargs):
            provider.calls, provider.received = 2, 1
            provider.error, provider.code = "provider", 503
            first = progress(1)
            on_progress(first)
            first["message"] = "private"
            on_progress(progress(10, status="error", calls=1, completed=0, reread=0))
            raise ValueError("private")

        result = self.exercise(fail)
        self.assertEqual(result, dict(ok=False, stage="provider", code=503, calls=2, received=1, origin="unknown",
                                     progress=[progress(1), progress(10, status="error", calls=1,
                                                                    completed=0, reread=0)]))

    def test_503_and_heartbeat_only_return_fixed_labels(self):
        bridge = b'{"error":"analysis_bridge_unavailable","status":503}'
        generation = b'{"error":"generation_unavailable"}'
        cases = (
            (503, bridge, "provider", "bridge"),
            (503, generation, "provider", "generation"),
            (503, b'{"error":"analysis_bridge_unavailable"}', "provider", "bridge"),
            (503, b'{"error":"generation_unavailable: private"}', "provider", "unknown"),
            (503, b'{"error":"generation_unavailable","error":"analysis_bridge_unavailable"}', "provider", "unknown"),
            (503, b'{"error":{"detail":"generation_unavailable"}}', "provider", "unknown"),
            (503, b'{"error":"analysis_bridge_unavailable","secret":"private"}', "provider", "unknown"),
            (503, b" " * 1024 + bridge, "provider", "unknown"),
            (503, b"private html", "provider", "unknown"),
            (502, bridge, "provider", "unknown"),
            (200, b"   " + bridge, "provider", "bridge"),
            (200, b'{"error":"analysis_bridge_unavailable","status":"503"}', "response", "unknown"),
            (200, b'{"error":"analysis_bridge_unavailable","status":503.0}', "response", "unknown"),
            (200, b'{"error":"analysis_bridge_unavailable"}', "response", "unknown"),
            (200, generation, "response", "unknown"),
        )

        for code, raw, stage, origin in cases:
            with self.subTest(code=code, stage=stage, origin=origin):
                def fake(request):
                    return httpx.Response(code, content=raw,
                                          headers={"X-Private": "private", "Retry-After": "private"})

                async def run(provider, *, on_progress, **kwargs):
                    async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
                        provider.client = client
                        try:
                            await provider(packet)
                        finally:
                            on_progress(progress(1, status="error", completed=0, reread=0))

                report = self.exercise(run)
                expected = [progress(1, status="error", completed=0, reread=0)]
                self.assertEqual(report, dict(ok=False, stage=stage, code=code if stage == "provider" else 0,
                                              calls=1, received=0, origin=origin, progress=expected))

    def test_rejects_peaks_over_eight(self):
        row = {key: 10 for key in entry.FIELDS}
        row["peak"] = 9
        with self.assertRaises(ValueError):
            entry.sanitize([row], (10,))

    def test_rejects_invalid_fields_types_and_ranges(self):
        good = progress(1)
        for bad in (None, {}, [], dict(good, extra="private"), dict(good, users=True),
                    dict(good, calls=1.0), dict(good, status="private"), dict(good, elapsed_ms=-1),
                    dict(good, elapsed_ms=540001), dict(good, elapsed_ms=True), dict(good, calls=2),
                    dict(good, completed=0), dict(good, reread=0), dict(good, reread=-1), progress(10)):
            with self.subTest(bad=bad):
                rows = []
                self.assertRaises(ValueError, entry.append_progress, rows, bad, entry.SIZES)
                self.assertEqual(rows, [])

    def test_no_rows_after_error_or_third_wave(self):
        for rows in ([progress(1, status="error")], [progress(n) for n in entry.SIZES]):
            original = list(rows)
            self.assertRaises(ValueError, entry.append_progress, rows, progress(10), entry.SIZES)
            self.assertEqual(rows, original)

    def test_injection_keeps_only_previously_validated_records(self):
        async def inject(provider, *, on_progress, **kwargs):
            provider.calls = provider.received = 1
            on_progress(progress(1))
            on_progress(progress(10, message="private"))

        report = self.exercise(inject)
        self.assertEqual(report["progress"], [progress(1)])
        self.assertFalse(report["ok"])
        self.assertNotIn("private", str(report))

    def test_two_pinned_packages_and_eligibility_counts(self):
        async def succeed(provider, *, on_progress, sizes, limit, **kwargs):
            self.assertEqual(limit, 8)
            self.assertEqual(kwargs["worker_package"], Path("/worker"))
            provider.calls = provider.received = sum(sizes)
            rows = []
            for n in sizes:
                on_progress(progress(n))
                row = {key: n for key in entry.FIELDS}
                row["peak"] = min(n, limit)
                row["eligible"] = n if n > 1 else 0
                row.update({key: dict(min=0, p50=20, p95=21, max=25) for key in entry.DURATIONS})
                rows.append(row)
            return rows

        with patch.object(httpx, "Limits", wraps=httpx.Limits) as limits:
            result = self.exercise(succeed)
            limits.assert_called_once_with(max_connections=8, max_keepalive_connections=8)
        self.assertEqual(set(result), {"ok", "rows"})
        self.assertTrue(result["ok"])
        self.assertEqual([r["eligible"] for r in result["rows"]], [0,10,100])
        for n, bad in ((1, 1), (10, False), (10, 0), (100, 101), (1, None)):
            row = dict(result["rows"][entry.SIZES.index(n)], eligible=bad)
            self.assertRaises(ValueError, entry.sanitize, [row], (n,))
