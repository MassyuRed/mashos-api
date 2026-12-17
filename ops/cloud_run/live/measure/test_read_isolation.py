"""In-process synthetic clients only. The deployable trial never imports this module."""
import asyncio
from collections import Counter
import json
import logging
import os
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[4]), *sys.path]):
    from ops.cloud_run.live.measure import trial


@unittest.skipUnless(os.getenv("EMLIS_TEST_API") and os.getenv("EMLIS_TEST_PG_BIN"), "local PG17 + API opt-in")
class ReadIsolation(unittest.TestCase):
    def test_distinct_memos_and_out_of_order_replies(self):
        # Same route and transaction code as the timed trial. Differentiate the
        # users before submission, independently of the worker's assignment.
        self.addCleanup(logging.disable, logging.root.manager.disable)
        logging.disable(logging.CRITICAL)
        post, get = httpx.AsyncClient.post, httpx.AsyncClient.get
        marker = re.compile(r"第[0-9]{3}回")
        users, submitted, generated, reads, denied = {}, {}, set(), Counter(), set()
        ordered, finished = [], []
        first_pair = asyncio.Event()
        n = 100

        def markers(value):
            return set(marker.findall(json.dumps(value, ensure_ascii=False)))

        async def submit(client, path, **kwargs):
            if path != "/emotion/submit":
                return await post(client, path, **kwargs)
            self.assertEqual(client.base_url.host, "api.invalid")
            auth = kwargs["headers"]["authorization"]
            self.assertNotIn(auth, users)
            label = f"第{len(users)+1:03d}回"
            users[auth] = label
            memo = label + "の" + trial.MEMO
            kwargs["json"] = dict(kwargs["json"], memo=memo)
            result = await post(client, path, **kwargs)
            self.assertEqual(result.status_code, 200)
            submitted[auth] = result.json()["id"]
            return result

        async def generate(packet):
            labels = markers(packet)
            self.assertEqual(len(labels), 1)
            label, = labels
            self.assertIn(label, users.values())
            self.assertNotIn(label, generated)
            generated.add(label)
            ordered.append(label)
            if len(ordered) == 1:
                await asyncio.wait_for(first_pair.wait(), timeout=15)
            else:
                first_pair.set()
            finished.append(label)
            answer = label + "の会議の資料を読み直して、終わって少し安心したのですね。"
            return {"model": packet["model"], "choices": [{"finish_reason": "stop", "message":
                    {"role":"assistant", "content": answer}}]}

        async def read(client, path, **kwargs):
            if not path.startswith("/emlis/threads/by-input/"):
                return await get(client, path, **kwargs)
            self.assertEqual(client.base_url.host, "api.invalid")
            auth = kwargs["headers"]["authorization"]
            label = users[auth]
            self.assertEqual(path.split("/")[-1], submitted[auth])
            response = await get(client, path, **kwargs)
            self.assertEqual(response.status_code, 200)
            self.assertIn("no-store", response.headers.get("Cache-Control",""))
            data = response.json()
            self.assertEqual(data["original"]["memo"], label + "の" + trial.MEMO)
            self.assertEqual(markers(data["current_observation"]["text"]), {label})
            self.assertEqual(markers(data), {label})
            if not reads[label]:
                # A different fixture owner reads this ID and an unknown ID.
                # The two denials must be indistinguishable at the JSON boundary.
                other = next(token for token in users if token != auth)
                headers = {**kwargs["headers"],"authorization":other}
                wrong = await get(client, path, headers=headers)
                absent = await get(client, "/emlis/threads/by-input/" + str(uuid4()), headers=headers)
                self.assertEqual((wrong.status_code, absent.status_code), (404,404))
                self.assertEqual(wrong.json(), absent.json())
                self.assertFalse(markers(wrong.json()))
                self.assertIn("no-store", wrong.headers.get("Cache-Control",""))
                denied.add(label)
            reads[label] += 1
            return response

        with patch.object(httpx.AsyncClient, "post", submit), patch.object(httpx.AsyncClient, "get", read):
            result, = asyncio.run(trial.run(generate, package=Path(os.environ["EMLIS_TEST_API"]),
                                             sizes=(n,), limit=8))
        self.assertEqual(len(set(submitted.values())),n)
        self.assertEqual(generated, set(users.values()))
        self.assertEqual(denied, generated)
        self.assertEqual(reads, Counter({k:2 for k in generated}))
        self.assertEqual(result["reread"],n)
        self.assertNotEqual(ordered[0],finished[0])
