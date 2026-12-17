"""Run locally with EMLIS_TEST_PG_BIN=/path/to/postgresql17/bin python -IB ops/cloud_run/tests/login_store_check.py"""
import asyncio
from datetime import datetime, timezone
from pathlib import Path
import sys
import time
from uuid import UUID, uuid4

import httpx


def new_key(offset_ms=0):
    stamp = time.time_ns() // 1_000_000 + offset_ms
    suffix = uuid4().int & ((1 << 76) - 1)
    return str(UUID(int=(stamp << 80) | (7 << 76) | suffix))


def sample():
    return {
        "memo": "会議で自分の担当が決まって、ほっとした。",
        "memo_action": "分担表に自分の名前を書き込んだ。",
        "emotions": [{"type": "平穏", "strength": "medium"}],
        "category": ["仕事"],
        "created_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "is_secret": False,
        "send_friend_notification": False,
    }


async def exercise():
    from login_store import open_store

    owner, other = str(uuid4()), str(uuid4())

    async def resolve(header):
        return {"Bearer first": owner, "Bearer second": other}.get(header)

    body, key = sample(), new_key()
    query = dict(query=None, order="desc", limit=50, offset=0)
    with open_store(resolve, {owner: "free", other: "free"}) as store:
        async def post(path, token, status, data, receipt=None):
            headers = {"X-Platform": "web"}
            if token:
                headers["Authorization"] = "Bearer " + token
            if receipt:
                headers["Idempotency-Key"] = receipt
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=store.app),
                                         base_url="http://fixture", trust_env=False) as client:
                reply = await client.post("/emotion/" + path, headers=headers, json=data)
                assert reply.status_code == status, (path, status, reply.status_code)
                return reply.json()

        for token in ("", "invalid"):
            await post("submit", token, 401, body, key)
            await post("history/search", token, 401, query)
        await post("submit", "first", 410, dict(body, is_secret=True), key)
        await post("submit", "first", 400, body, "invalid")
        for offset in (-49 * 3600_000, 6 * 60_000):
            await post("submit", "first", 409, body, new_key(offset))
        assert store.counts() == {owner: 0, other: 0}
        saved = await post("submit", "first", 200, dict(body, user_id=other), key)
        assert saved["input_feedback"]["emlis_ai"]["rejection_reasons"] == ["thread_reply_pending"]
        store.verify_saved(owner, key, body, saved["id"])
        store.restart()
        retried = await post("submit", "first", 200, body, key)
        assert retried["id"] == saved["id"]
        await post("submit", "first", 409, dict(body, memo="変更"), key)
        await post("submit", "invalid", 401, body, key)
        await post("history/search", "invalid", 401, dict(query, user_id=owner))
        assert store.counts() == {owner: 1, other: 0}
        foreign = await post("history/search", "second", 200, dict(query, user_id=owner))
        assert foreign["user_id"] == other and not foreign["items"]
        # The same v7 number belongs to a separate namespace for each user.
        other_body = dict(body, memo="別の人が書いた記録。")
        second = await post("submit", "second", 200, dict(other_body, user_id=owner), key)
        assert second["id"] != saved["id"] and store.counts() == {owner: 1, other: 1}
        store.restart()
        for user, token, expected, record in (
            (owner, "first", body, saved), (other, "second", other_body, second)
        ):
            store.verify_saved(user, key, expected, record["id"])
            history = await post("history/search", token, 200, query)
            assert history["user_id"] == user and history["meta"]["next_offset"] is None
            item, = history["items"]
            assert item["id"] == record["id"]
            assert item["emotion_details"] == expected["emotions"]
            assert item["emotions"] == ["平穏"]
            assert all(item[k] == expected[k] for k in ("memo", "memo_action", "category", "is_secret"))
            assert datetime.fromisoformat(item["created_at"]).replace(tzinfo=timezone.utc) == \
                datetime.fromisoformat(expected["created_at"])


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here.parent)]
    from durable_entry import offline_transports
    sys.addaudithook(offline_transports)
    asyncio.run(exercise())
    print("Login store test passed. Disposable PostgreSQL removed.")
