"""Offline progress tests. Set EMLIS_TEST_API and EMLIS_TEST_PG_BIN for the real route.

EMLIS_TEST_API points to an unpacked build of the pinned API. The optional
route tests create a fresh local PostgreSQL 17 cluster and use a fake generator.
"""
import asyncio
import json
import logging
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[4]), *sys.path]):
    from ops.cloud_run.live.measure import trial


def validate(test, item, users, status, calls, completed, reread):
    test.assertEqual(type(item["elapsed_ms"]), int)
    test.assertGreaterEqual(item["elapsed_ms"], 0)
    test.assertEqual(item, dict(users=users, status=status, calls=calls, completed=completed,
                                reread=reread, elapsed_ms=item["elapsed_ms"]))


class Progress(unittest.IsolatedAsyncioTestCase):
    async def test_wave_budgets_and_outer_deadline(self):
        original = asyncio.timeout
        budgets = []
        reports = []

        def capture(seconds):
            budgets.append(seconds)
            return original(seconds)

        async def cancelled(*args):
            raise asyncio.CancelledError()

        with patch.object(trial, "_exercise", cancelled), patch.object(asyncio, "timeout", capture):
            for n in (1, 10, 100):
                with self.assertRaises(asyncio.CancelledError):
                    await trial.wave(None, None, None, None, None, None, n, 20, on_progress=reports.append)
                validate(self, reports[-1], n, "timeout", 0, 0, 0)
        self.assertEqual(len(reports), 3)
        self.assertEqual(budgets, [240, 240, 420])

    async def test_no_extra_fields_or_exception_details(self):
        reports = []

        async def failed(*args):
            args[-1].update(calls=7, completed=4, reread=3)
            raise ValueError("private response content")

        with patch.object(trial, "_exercise", failed):
            with self.assertRaises(ValueError):
                await trial.wave(None, None, None, None, None, None, 10, 20, on_progress=reports.append)
            with self.assertRaises(ValueError):
                await trial.wave(None, None, None, None, None, None, 10, 20)
        self.assertEqual(len(reports), 1)
        validate(self, reports[0], 10, "error", 7, 4, 3)


def response(packet):
    return {"model": packet["model"], "choices": [{"finish_reason": "stop", "message": {
        "role": "assistant", "content": "資料を読み直して、会議が終わって少し安心できたのですね。"}}]}


@unittest.skipUnless(os.getenv("EMLIS_TEST_API") and os.getenv("EMLIS_TEST_PG_BIN"), "local PG17 + API opt-in")
class RealRoute(unittest.TestCase):
    def setUp(self):
        self.package = Path(os.environ["EMLIS_TEST_API"])
        self.reports = []
        self.addCleanup(logging.disable, logging.root.manager.disable)
        logging.disable(logging.CRITICAL)

    def exercise(self, generate, **kwargs):
        return asyncio.run(trial.run(generate, package=self.package, on_progress=self.reports.append, **kwargs))

    def test_complete(self):
        async def generate(packet):
            self.assertEqual(packet["model"], trial.MODEL)
            self.assertIn(trial.MEMO, json.dumps(packet["messages"], ensure_ascii=False))
            self.assertEqual(packet["chat_template_kwargs"], {"enable_thinking": False})
            await asyncio.sleep(.03)
            return response(packet)

        rows = self.exercise(generate)
        for n, row, report in zip((1, 10, 100), rows, self.reports, strict=True):
            validate(self, report, n, "ok", n, n, n)
            self.assertLessEqual(row["peak"], 20)
            self.assertEqual(row["saved"], n)

    def test_error_stops_admission(self):
        sent = 0

        async def generate(packet):
            nonlocal sent
            sent += 1
            if sent == 2:
                raise ValueError("synthetic failure")
            return response(packet)

        with self.assertRaises(ValueError):
            self.exercise(generate)
        self.assertEqual(sent, 2)
        self.assertEqual(len(self.reports), 2)
        validate(self, self.reports[0], 1, "ok", 1, 1, 1)
        validate(self, self.reports[1], 10, "error", 1, 0, 0)

    def test_error_cancels_in_flight(self):
        sent = 0
        cancelled = False

        async def generate(packet):
            nonlocal sent, cancelled
            sent += 1
            if sent == 1:
                try:
                    await asyncio.wait_for(asyncio.Event().wait(), timeout=5)
                except asyncio.CancelledError:
                    cancelled = True
                    raise
            raise ValueError("synthetic error")

        with self.assertRaises(ValueError):
            self.exercise(generate, sizes=(10,))
        self.assertTrue(cancelled)
        self.assertEqual(sent, 2)
        validate(self, self.reports[0], 10, "error", 2, 0, 0)

    def test_rejected_reply_is_not_complete(self):
        async def generate(packet):
            payload = response(packet)
            payload["choices"][0]["finish_reason"] = "length"
            return payload

        with self.assertRaises(RuntimeError):
            self.exercise(generate, sizes=(1,))
        self.assertEqual(len(self.reports), 1)
        validate(self, self.reports[0], 1, "error", 1, 0, 0)

    def test_partial_timeout(self):
        # Shorten just the 100-person deadline from inside the second call.
        # The first saved response and both reads must survive the timeout.
        deadline = None
        original = asyncio.timeout
        sent = 0

        def capture(seconds):
            nonlocal deadline
            timer = original(seconds)
            if seconds == 420 and deadline is None:
                deadline = timer
            return timer

        async def generate(packet):
            nonlocal sent
            sent += 1
            if sent == 2:
                deadline.reschedule(asyncio.get_running_loop().time() + .5)
                await asyncio.Event().wait()
            return response(packet)

        with patch.object(asyncio, "timeout", capture), self.assertRaises(TimeoutError):
            self.exercise(generate, sizes=(100,), limit=1)
        self.assertEqual(sent, 2)
        self.assertEqual(len(self.reports), 1)
        validate(self, self.reports[0], 100, "timeout", 2, 1, 1)
