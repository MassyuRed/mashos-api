"""Exercise the disposable container's login and record routes without external access."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import time
from uuid import UUID, uuid4

ORIGIN = "https://127.0.0.1:3180"
LOGIN = "/auth/v1/token?grant_type=password"
LOGOUT = "/auth/v1/logout?scope=local"
SAVE = "/emotion/submit"
HISTORY = "/emotion/history/search"
CASES = ("normal", "recover", "resend")
QUERY = {"query": None, "order": "desc", "offset": 0, "limit": 50}


def sample():
    ms = time.time_ns() // 1_000_000
    receipt = UUID(int=(ms << 80) | (7 << 76) | (uuid4().int & ((1 << 76) - 1)))
    assert receipt.version == 7
    instant = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=ms)
    return str(receipt), {
        "memo": "会議で自分の担当が決まって、ほっとした。",
        "memo_action": "分担表に自分の名前を書き込んだ。",
        "emotions": [{"type": "平穏", "strength": "medium"}],
        "category": ["仕事"],
        "created_at": instant.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "is_secret": False,
        "send_friend_notification": False,
    }


def _exercise(call):
    origin = {"Origin": ORIGIN}
    status, _, raw = call("GET", "/login/ready", origin)
    assert status == 200
    ready = json.loads(raw)
    assert ready["ready"] is True
    users = ready["users"]
    assert set(users) == set(CASES) and all(len(pair) == 2 for pair in users.values())
    assert len({UUID(uid) for pair in users.values() for uid in pair}) == 6
    assert call("GET", "/login/verify", origin)[0] == 409
    for path in (SAVE, HISTORY):
        fields = {"authorization", "content-type", "x-platform"}
        if path == SAVE:
            fields.add("idempotency-key")
        status, headers, _ = call("OPTIONS", path, {
            **origin, "X-Emlis-Scenario": "normal", "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": ",".join(sorted(fields)),
        })
        headers = {key.lower(): value for key, value in headers.items()}
        assert status in (200, 204) and headers["access-control-allow-origin"] == ORIGIN
        assert fields <= {name.strip().lower() for name in headers["access-control-allow-headers"].split(",")}

    counts = Counter()
    sessions, records = set(), set()

    def post(case, path, token, data, *, receipt=None, expected=200):
        headers = {**origin, "X-Emlis-Scenario": case, "Content-Type": "application/json"}
        if path in (LOGIN, LOGOUT):
            headers["apikey"] = "fictional-key"
        else:
            headers["X-Platform"] = "web"
        if token:
            headers["Authorization"] = "Bearer " + token
        if receipt:
            headers["Idempotency-Key"] = receipt
        body = b"" if data is None else json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
        status, _, response = call("POST", path, headers, body)
        assert status == expected
        if status == 401:
            return
        counts[path] += 1
        if status == 204:
            assert not response
            return
        return json.loads(response)

    def login(case, who):
        response = post(case, LOGIN, "fictional-key", {
            "email": who + "@emlis.invalid", "password": "FictionalLogin-42!", "gotrue_meta_security": {},
        })
        assert response["user"]["id"] == users[case][0 if who == "owner" else 1]
        token = response["access_token"]
        assert token and token not in sessions
        sessions.add(token)
        return token

    def read(case, token, saved=None, body=None):
        history = post(case, HISTORY, token, QUERY)
        assert history["meta"]["next_offset"] is None
        if saved is None:
            assert history["user_id"] == users[case][1] and history["items"] == []
            return
        assert history["user_id"] == users[case][0]
        item, = history["items"]
        assert item["id"] == saved
        assert item["emotion_details"] == body["emotions"] and item["emotions"] == ["平穏"]
        assert all(item[k] == body[k] for k in ("memo", "memo_action", "category", "is_secret"))
        instant = datetime.fromisoformat(item["created_at"].replace("Z", "+00:00"))
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=timezone.utc)
        assert instant == datetime.fromisoformat(body["created_at"].replace("Z", "+00:00"))

    for invalid in (None, "invalid-session"):
        key, data = sample()
        post("normal", SAVE, invalid, data, receipt=key, expected=401)
        post("normal", HISTORY, invalid, QUERY, expected=401)

    for case in CASES:
        first = login(case, "owner")
        key, data = sample()
        saved = post(case, SAVE, first, data, receipt=key)["id"]
        assert saved and saved not in records
        records.add(saved)
        if case != "normal":
            read(case, first, saved, data)
        if case == "resend":
            assert post(case, SAVE, first, data, receipt=key)["id"] == saved
        read(case, login(case, "owner"), saved, data)
        read(case, login(case, "other"))
        if case == "normal":
            again = login(case, "owner")
            read(case, again, saved, data)
            post(case, LOGOUT, again, None, expected=204)
            read(case, login(case, "other"))
    assert counts == {LOGIN: 11, SAVE: 4, HISTORY: 10, LOGOUT: 1}
    status, _, raw = call("GET", "/login/verify", origin)
    assert status == 200
    assert json.loads(raw) == {"verified": True, "records": 3, "jobs": 3, "effects": 18}


def check(call):
    if not __debug__:
        raise RuntimeError("required assertions disabled")
    try:
        _exercise(call)
    except Exception as exc:
        # CI logs must never include request or response data.
        frame = exc.__traceback__
        while frame:
            if frame.tb_frame.f_code.co_filename == __file__:
                print("LOGIN_CHECK_STOP", frame.tb_lineno, flush=True)
            frame = frame.tb_next
        raise RuntimeError("offline check") from None
    print("LOGIN_CHECK_OK logins=11 submissions=4 history=10 logout=1 records=3", flush=True)
