"""Five closed synthetic inputs, using both pinned releases. No outside client or login."""
import asyncio
from datetime import datetime, timezone
import json
from time import monotonic
from unittest.mock import patch
from uuid import uuid4

import httpx

from . import trial
from .trial import require

# Reuse the paid question test and the Tokyo timing fixture. All inputs are fixed.
QUESTION = "褒められたのに、嬉しくなかった。誘われたのに、悲しかった。頼まれたのに、寂しかった。"
ANSWERS = ("その時は重かった。", "その時は怖かった。", "その時は苦しかった。")
CASES = (("free", 0), ("plus", 0), ("premium", 0), ("plus", 1), ("premium", 3))
LIMIT = {"free": 0, "plus": 1, "premium": 3}


class Exercise:
    def __init__(self):
        self.checked = []
        self.stage = "start"
        self.sent = 0
        self.allowed = None

    async def model(self, packet, caller):
        self.stage = "model"
        require(self.allowed == caller and self.sent == len(self.checked) < len(CASES), "unexpected-call")
        messages = json.dumps(packet["messages"], ensure_ascii=False)
        require(self.memo in messages and not any(key in messages for key in self.tokens), "material")
        require(self.uid not in messages, "identity")
        self.allowed = None
        self.sent += 1
        flag = trial._IN_GENERATOR.set(True)
        try:
            result = await self.generate(packet)
        finally:
            trial._IN_GENERATOR.reset(flag)
        if not self.generate.live and self.rounds:
            text = ("その時は重かったのですね。" if self.rounds == 1 else "その時は苦しかったのですね。")
            result["choices"][0]["message"]["content"] = text
        self.stage = "response"
        return result

    async def answer(self, payload):
        return await self.model(payload, "api")

    async def __call__(self, admin, client, worker, owner, identities, generate):
        self.generate = generate
        self.tokens = [str(uuid4()) for _ in CASES]
        with admin.transaction():
            for key, (tier, _) in zip(self.tokens, CASES, strict=True):
                uid = identities[key] = str(uuid4())
                admin.execute("insert into auth.users values (%s)", [uid])
                admin.execute("insert into public.profiles values (%s,%s)", [uid, tier])

        async def initial(req):
            require(req.method == "POST" and str(req.url) == trial.ENDPOINT, "model-target")
            return httpx.Response(200, json=await self.model(json.loads(req.content), "worker"))

        with patch.object(owner.natural_reply_source, "_transport", httpx.MockTransport(initial)):
            for index, (tier, rounds) in enumerate(CASES):
                key = self.tokens[index]
                self.uid = identities[key]
                self.rounds = rounds
                self.memo = QUESTION if rounds else trial.MEMO
                self.allowed = "api" if rounds else "worker"
                self.stage = "save"
                started = monotonic()
                headers = {"authorization": "Bearer " + key, "origin": trial.ORIGIN, "x-platform": "web"}
                other = dict(headers, authorization="Bearer " + self.tokens[index-1])
                body = {"emotions": [{"type": "不安" if rounds else "平穏", "strength": "medium"}],
                        "memo": self.memo, "category": ["仕事"], "send_friend_notification": False,
                        "created_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","Z"),
                        "is_secret": False}
                response = await client.post("/emotion/submit", headers={**headers, "idempotency-key": str(uuid4())},
                                             json=body)
                require(response.status_code == 200 and response.json()["status"] == "ok", "save")
                record = response.json()["id"]
                path = "/emlis/threads/by-input/" + record
                self.stage = "worker"
                stop = asyncio.Event()
                original = type(owner).run_initial_job

                async def run(service, **assignment):
                    try:
                        require(assignment["user_id"] == self.uid and assignment["input_id"] == record, "claim")
                        return await original(service, **assignment)
                    finally:
                        stop.set()

                with patch.object(type(owner), "run_initial_job", run):
                    await asyncio.wait_for(worker.poll_initial(owner, stop, limit=1), 185)

                async def read():
                    r = await client.get(path, headers=headers)
                    require(r.status_code == 200 and "no-store" in r.headers["cache-control"], "owner-read")
                    dto = r.json()
                    require(dto["original"]["id"] == record and dto["question_limit"] == LIMIT[tier], "scope")
                    return dto

                dto = await read()
                for pos in range(rounds):
                    self.stage = "question"
                    require(dto["state"] == "AWAITING_ANSWER" and not dto.get("current_observation")
                            and dto["pending_question"]["text"].strip(), "question")
                    question = dto["pending_question"]["question_id"]
                    prefix = "/emlis/threads/" + dto["thread_id"]
                    self.stage = "answer"
                    result = await client.post(prefix + "/answers", headers=headers,
                        json=dict(expected_revision=dto["revision"], idempotency_key=str(uuid4()),
                                  question_id=question, answer_text=ANSWERS[pos]))
                    require(result.status_code == 200, "answer")
                    dto = result.json()
                    require(any(row["kind"] == "ANSWER" and row["text"] == ANSWERS[pos]
                                for row in dto["timeline"]), "answer-persisted")
                    if pos < rounds - 1:
                        require(dto["state"] == "AWAITING_CONTINUE" and not dto.get("current_observation"), "order")
                        result = await client.post(prefix + "/actions", headers=headers,
                            json=dict(expected_revision=dto["revision"], idempotency_key=str(uuid4()), action="continue"))
                        require(result.status_code == 200, "continue")
                        dto = result.json()

                self.stage = "reread"
                require(dto["state"] == "COMPLETED" and dto["current_observation"]["text"].strip()
                        and self.sent == index + 1, "completed")
                for _ in range(2):
                    found = await read()
                    require(found["state"] == "COMPLETED" and found["current_observation"] == dto["current_observation"]
                            and found["timeline"] == dto["timeline"], "stable")
                self.stage = "owner"
                require((await client.get(path, headers=other)).status_code == 404, "other-reader")
                search = await client.post("/emotion/history/search", headers=headers, json={})
                require(search.status_code == 200 and [row["id"] for row in search.json()["items"]] == [record],
                        "history")
                self.stage = "storage"
                require(admin.execute("""select tier,state,claims,token is null from emlis_delivery.initial
                                where owner_id=%s and input_id=%s""",[self.uid,record]).fetchall()
                        == [(tier,"done",1,True)], "ledger")
                self.checked.append(round(1000*(monotonic()-started)))
        return self.checked
