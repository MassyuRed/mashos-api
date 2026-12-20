"""Web submission, initial claim and first observation with a fast client clock."""
import asyncio
from datetime import datetime, timedelta, timezone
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

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[4]), *sys.path]):
    from ops.cloud_run.live.measure import entry, trial

VARS = ("EMLIS_TEST_API", "EMLIS_TEST_WORKER", "EMLIS_TEST_PG_BIN")


@unittest.skipUnless(all(os.getenv(k) for k in VARS), "Requires both pinned releases and disposable PG17")
class InitialClock(unittest.TestCase):
    def test_first_observation_with_client_clock_skew(self):
        env = {k: os.environ[k] for k in VARS}
        env["EMLIS_RACE_LOOPBACK"] = os.getenv("EMLIS_RACE_LOOPBACK", "0")
        subprocess.run([sys.executable, "-IB", str(Path(__file__).resolve()), "--fixture"],
                       env=env, timeout=180, check=True)


class ClockSkew:
    async def answer(self, _):
        raise AssertionError("No interactive model request expected")

    async def __call__(self, admin, client, worker, owner, identities, generate):
        calls = []

        async def model(request):
            assert request.method == "POST" and str(request.url) == trial.ENDPOINT
            packet = json.loads(request.content)
            assert packet["model"] == trial.MODEL and trial.MEMO in json.dumps(packet["messages"], ensure_ascii=False)
            calls.append(1)
            return httpx.Response(200, json={"model": trial.MODEL, "choices": [{
                "finish_reason": "stop", "message": {"role": "assistant", "content": entry.FIXTURE}}]})

        with patch.object(owner.natural_reply_source, "_transport", httpx.MockTransport(model)):
            for tier in ("free", "plus", "premium"):
                for skew in (2548, -60000):
                    uid, token, key = (str(uuid4()) for _ in range(3))
                    identities[token] = uid
                    admin.execute("insert into auth.users values (%s)", [uid])
                    admin.execute("insert into public.profiles values (%s,%s)", [uid, tier])
                    headers = {"authorization": "Bearer " + token, "origin": trial.ORIGIN,
                               "x-platform": "web", "idempotency-key": key}
                    before, = admin.execute("select clock_timestamp()").fetchone()
                    requested = (before + timedelta(milliseconds=skew)).astimezone(timezone.utc)
                    # Preserve the instant of a backdated client-local (+09:00) entry.
                    client_time = requested if skew > 0 else requested.astimezone(timezone(timedelta(hours=9)))
                    payload = dict(emotions=[{"type": "平穏", "strength": "medium"}],
                                   memo=trial.MEMO, category=["仕事"], send_friend_notification=False,
                                   created_at=client_time.isoformat().replace("+00:00", "Z"))
                    posted = await client.post("/emotion/submit", headers=headers, json=payload)
                    assert posted.status_code == 200 and posted.json()["status"] == "ok"
                    record = posted.json()["id"]
                    replay = await client.post("/emotion/submit", headers=headers, json=payload)
                    assert replay.status_code == 200 and replay.json()["id"] == record
                    different = dict(payload, created_at=(client_time + timedelta(seconds=1)).isoformat())
                    conflict = await client.post("/emotion/submit", headers=headers, json=different)
                    assert conflict.status_code == 409
                    count = len(calls)
                    assert await worker.process_one(owner) == "complete", (tier, skew)
                    assert await worker.process_one(owner) == "idle" and len(calls) == count + 1
                    saved = await client.get("/emlis/threads/by-input/" + record, headers=headers)
                    assert saved.status_code == 200 and saved.json()["state"] == "COMPLETED"
                    assert saved.json()["current_observation"]["text"]
                    created, queued, as_of, claims, state = admin.execute("""
                        select e.created_at at time zone 'UTC', i.queued_at,
                               (t.data->>'natural_meaning_as_of')::timestamptz, i.claims, i.state
                        from public.emotions e join emlis_delivery.initial i on i.input_id=e.id
                        join public.emlis_input_threads t on t.original_emotion_id=e.id
                        where e.id=%s and e.user_id=%s""", [record, uid]).fetchone()
                    assert created < as_of and (claims, state) == (1, "done")
                    if skew > 0:
                        assert before <= created <= queued < requested
                    else:
                        assert created == requested
                    returned = datetime.fromisoformat(posted.json()["created_at"])
                    assert (returned if returned.tzinfo else returned.replace(tzinfo=timezone.utc)) == created
                    effects = admin.execute("""
                        select requested_at, original_time::timestamptz
                        from emlis_delivery.effects where input_id=%s""", [record]).fetchall()
                    assert len(effects) == 6 and all(row == (created, created) for row in effects)


if __name__ == "__main__":
    assert sys.argv[1:] == ["--fixture"] and __debug__
    logging.disable(logging.CRITICAL)
    asyncio.run(trial.run(None, package=Path(os.environ["EMLIS_TEST_API"]),
                          worker_package=Path(os.environ["EMLIS_TEST_WORKER"]), exercise=ClockSkew()))
