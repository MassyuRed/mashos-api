"""Exercise the history boundary on the deployed API and worker with a local provider."""
import asyncio
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from ops.cloud_run.live.measure import entry, trial
sys.path.pop(0)

VARS = ("EMLIS_TEST_API", "EMLIS_TEST_WORKER", "EMLIS_TEST_PG_BIN")


@unittest.skipUnless(all(os.getenv(k) for k in VARS), "Use both pinned release trees and a disposable PG17")
class PlanScope(unittest.TestCase):
    def test_only_own_paid_history_reaches_provider(self):
        env = {k: os.environ[k] for k in VARS}
        env["EMLIS_RACE_LOOPBACK"] = os.getenv("EMLIS_RACE_LOOPBACK", "0")
        subprocess.run([sys.executable, "-IB", str(Path(__file__).resolve()), "--fixture"],
                       env=env, timeout=180, check=True)


class History:
    async def answer(self, _):
        raise AssertionError("No interactive dispatch for these inputs")

    async def __call__(self, admin, client, worker, owner, identities, generate):
        event = "自分で作った花壇の札を主任に褒められた"
        memo = event + "のに、嬉しくなかった。"
        reason = "その理由は、初めて来た人にも案内が伝わるか確かめたかったからです。"
        earlier = event + "のに、寂しかった。"
        other = event + "のに、もどかしさが残った。"
        level = [{"type": "不安", "strength": "medium"}]
        for tier in ("free", "plus", "premium"):
            uid, stranger, key = (str(uuid4()) for _ in range(3))
            identities[key] = uid
            with admin.transaction():
                for user, history in ((uid, earlier), (stranger, other)):
                    admin.execute("insert into auth.users values (%s)", [user])
                    admin.execute("insert into public.profiles values (%s,%s)", [user,tier])
                    admin.execute("""insert into public.emotions (id, user_id, created_at, memo, memo_action,
                        category, emotions, emotion_details) values
                        (gen_random_uuid(), %s, (now() - interval '2 days') at time zone 'UTC', %s, '',
                        array['仕事'], array['不安'], %s)""", [user, history, json.dumps(level)])
            headers = {"authorization":"Bearer " + key, "origin":trial.ORIGIN, "x-platform":"web"}
            posted = await client.post("/emotion/submit", headers={**headers, "idempotency-key":str(uuid4())},
                json=dict(emotions=level, memo=memo, memo_action=reason, category=["仕事"], is_secret=False,
                          send_friend_notification=False))
            assert posted.status_code == 200
            record = posted.json()["id"]
            stop = asyncio.Event()
            calls = []
            run = type(owner).run_initial_job

            async def execute(service, **claim):
                try:
                    assert claim["user_id"] == uid and claim["input_id"] == record
                    return await run(service, **claim)
                finally:
                    stop.set()

            async def model(req):
                assert req.method == "POST" and str(req.url) == trial.ENDPOINT
                material = json.dumps(json.loads(req.content)["messages"], ensure_ascii=False)
                assert other not in material and "もどかしさ" not in material
                assert (earlier in material) == (tier != "free")
                assert ("history_followup" in material) == (tier != "free")
                calls.append(1)
                lead = "前の記録では寂しかったと聞いていました。" if tier != "free" else ""
                text = lead + "初めて来た人に伝わるかまで確かめたかったのですね。その思いを聞かせてくださってありがとうございます。"
                return httpx.Response(200, json={"model":entry.MODEL, "choices":[
                    {"finish_reason":"stop", "message":{"role":"assistant","content":text}}]})

            with patch.object(owner.natural_reply_source,"_transport",httpx.MockTransport(model)), \
                    patch.object(type(owner), "run_initial_job", execute):
                await asyncio.wait_for(worker.poll_initial(owner, stop, limit=1), 60)
            saved = await client.get("/emlis/threads/by-input/" + record, headers=headers)
            assert saved.status_code == 200 and saved.json()["state"] == "COMPLETED" and calls == [1]
            assert ("前の記録では" in saved.json()["current_observation"]["text"]) == (tier != "free")


if __name__ == "__main__":
    assert sys.argv[1:] == ["--fixture"] and __debug__
    logging.disable(logging.CRITICAL)
    asyncio.run(trial.run(None, package=Path(os.environ["EMLIS_TEST_API"]),
                          worker_package=Path(os.environ["EMLIS_TEST_WORKER"]), exercise=History()))
