"""One bounded, synthetic initial-response trial. Never log a request, reply, or secret."""
import asyncio
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import resource
import sys
from urllib.parse import urlsplit

import httpx


MODEL = "cocolon-qwen3.5-9b-natural"
HOST = "10d813b07342c17c00a6fa090779d70c4f5801e7a098dc93e971120a55f85c32"
PFX = "EMLIS_NATURAL_REPLY_"
CREDENTIALS = [PFX + x for x in ("ENDPOINT", "API_KEY", "MODEL")]
SIZES = (1, 10, 100)
LIMIT = 8
FIXTURE = "資料を読み直して、会議が終わって少し安心できたのですね。"
FIELDS = ["users","saved","calls","completed","reread","peak","within_20s"]
DURATIONS = ["save_ms","queue_ms","provider_ms","reply_ms","visible_ms"]
FAILURES = ("setup","storage","configuration","trial","timeout","connection","provider","payload","response","counts")
PROGRESS_FIELDS = ("users", "status", "calls", "completed", "reread", "elapsed_ms")
TOTAL_SECONDS = 540


def valid_endpoint(url):
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.hostname == parsed.netloc
            and hashlib.sha256(parsed.netloc.encode()).hexdigest() == HOST
            and re.fullmatch(r"(?:/[a-zA-Z0-9-]+)*/v1/chat/completions",parsed.path)
            and url == "https://" + parsed.netloc + parsed.path)


def sanitize(rows, sizes):
    if not isinstance(rows, list) or len(rows) != len(sizes):
        raise ValueError()
    result = []
    for row, n in zip(rows, sizes, strict=True):
        if any(type(row[f]) is not int or not 0 <= row[f] <= n for f in FIELDS):
            raise ValueError()
        if not (1 <= row["peak"] <= LIMIT and all(row[f] == n for f in FIELDS[:5])):
            raise ValueError()
        data = {f:row[f] for f in FIELDS}
        eligible = row.get("eligible")
        if type(eligible) is not int or not ((n == 1 and eligible == 0) or (n > 1 and 0 < eligible <= n)):
            raise ValueError()
        data["eligible"] = eligible
        for group in DURATIONS:
            data[group] = {}
            for key in ("min","p50","p95","max"):
                val = row[group][key]
                if type(val) not in (int,float) or not math.isfinite(val) or not 0 <= val <= 540000:
                    raise ValueError()
                data[group][key] = round(val,1)
        result.append(data)
    return result


def append_progress(progress, item, sizes):
    """Allow one immutable snapshot per attempted size, without free-form data."""
    i = len(progress)
    if (i >= len(sizes) or i >= len(SIZES) or (i and progress[-1]["status"] != "ok")
            or type(item) is not dict or len(item) != len(PROGRESS_FIELDS)
            or any(type(k) is not str or k not in PROGRESS_FIELDS for k in item)):
        raise ValueError()
    if (type(item["status"]) is not str or item["status"] not in ("ok", "timeout", "error")
            or any(type(item[k]) is not int for k in PROGRESS_FIELDS if k != "status")
            or item["users"] != sizes[i] or item["users"] != SIZES[i]
            or not 0 <= item["reread"] <= item["completed"] <= item["calls"] <= sizes[i]
            or not 0 <= item["elapsed_ms"] <= TOTAL_SECONDS * 1000
            or (item["status"] == "ok" and item["reread"] != sizes[i])):
        raise ValueError()
    progress.append({key: item[key] for key in PROGRESS_FIELDS})


def classify_503(raw, *, heartbeat=False):
    """Only match fixed error objects. A flushed heartbeat preserves HTTP 200."""
    def unique(pairs):
        data = dict(pairs)
        if len(pairs) != len(data):
            raise ValueError()
        return data

    try:
        if len(raw) > 1024:
            return "unknown"
        data = json.loads(raw, object_pairs_hook=unique)
        if type(data) is not dict or set(data) - {"error", "status"}:
            return "unknown"
        if "status" in data and (type(data["status"]) is not int or data["status"] != 503):
            return "unknown"
        if heartbeat and ("status" not in data or data.get("error") != "analysis_bridge_unavailable"):
            return "unknown"
        if data.get("error") == "analysis_bridge_unavailable":
            return "bridge"
        if data.get("error") == "generation_unavailable":
            return "generation"
    except (ValueError, TypeError, RecursionError):
        pass
    return "unknown"


async def origin_503(response):
    """Read only a small diagnostic envelope. Never retain response text or headers."""
    raw = bytearray()
    try:
        async with asyncio.timeout(1):
            async for part in response.aiter_bytes():
                if len(raw) + len(part) > 1024:
                    return "unknown"
                raw.extend(part)
        return classify_503(raw)
    except (TimeoutError, httpx.HTTPError):
        return "unknown"
    finally:
        raw.clear()


class Generate:
    def __init__(self, live, client, settings):
        self.client = client
        self.live = live
        self.calls = 0
        self.received = 0
        self.error = None
        self.code = 0
        self.origin = "unknown"
        if live:
            self.url, self.key, model = settings
            if not valid_endpoint(self.url) or model != MODEL or not re.fullmatch(r"[!-~]{24,}",self.key):
                raise ValueError()
        elif any(settings):
            raise ValueError()

    def abort(self, stage):
        if self.error is None:
            self.error = stage
        raise ValueError(stage) from None

    async def __call__(self, packet):
        if self.error or self.calls >= sum(SIZES):
            self.abort("counts")
        if not (packet.get("model") == MODEL and packet.get("temperature") == 0
                and packet.get("stream") is False and packet.get("max_tokens") == 2048
                and packet.get("chat_template_kwargs") == {"enable_thinking": False}
                and packet.get("messages") and len(json.dumps(packet).encode()) < 262144):
            self.abort("payload")
        self.calls += 1
        if not self.live:
            await asyncio.sleep(.20)
            data = {"model":MODEL,"choices":[{"finish_reason":"stop",
                    "message":{"role":"assistant","content":FIXTURE}}]}
        else:
            try:
                async with self.client.stream("POST",self.url,headers={"Authorization":"Bearer "+self.key},
                                              json=packet) as result:
                    if result.status_code != 200:
                        if self.error is None:
                            self.error = "provider"
                            self.code = result.status_code
                            if self.code == 503:
                                self.origin = await origin_503(result)
                        self.abort("provider")
                    raw = bytearray()
                    async for part in result.aiter_bytes():
                        if len(raw)+len(part)>262144:
                            self.abort("response")
                        raw.extend(part)
                    if classify_503(raw, heartbeat=True) == "bridge":
                        raw.clear()
                        if self.error is None:
                            self.code = 200
                            self.origin = "bridge"
                        self.abort("provider")
                    data = json.loads(raw)
            except httpx.TimeoutException:
                self.abort("timeout")
            except httpx.HTTPError:
                self.abort("connection")
            except (ValueError,TypeError):
                self.abort("response")
        if not isinstance(data,dict) or data.get("model") != MODEL:
            self.abort("response")
        self.received += 1
        return data


async def measure(live, package, settings):
    from .trial import run
    sizes = SIZES if live else (1,10)
    progress = []

    def record(item):
        append_progress(progress, item, sizes)

    async with httpx.AsyncClient(timeout=httpx.Timeout(240.0,connect=5.0),
                                trust_env=False,follow_redirects=False,
                                limits=httpx.Limits(max_connections=LIMIT,max_keepalive_connections=LIMIT)) as client:
        provider = Generate(live,client,settings)
        stage = "trial"
        try:
            rows = await asyncio.wait_for(run(provider, package=package, worker_package=Path("/worker"),
                                              sizes=sizes, limit=LIMIT, on_progress=record),
                                          timeout=TOTAL_SECONDS)
            stage = "counts"
            if (provider.calls != sum(sizes) or provider.received != provider.calls or provider.error
                    or len(progress) != len(sizes) or progress[-1]["status"] != "ok"):
                raise ValueError()
            return dict(ok=True, rows=sanitize(rows,sizes))
        except (Exception,SystemExit) as e:
            label = provider.error or ("timeout" if isinstance(e,TimeoutError) else stage)
            origin = "unknown"
            if label == "provider" and provider.code in (200, 503) and provider.origin == "bridge":
                origin = "bridge"
            elif label == "provider" and provider.code == 503 and provider.origin == "generation":
                origin = "generation"
            return dict(ok=False,stage=label if label in FAILURES else "trial",
                        calls=provider.calls,received=provider.received,code=provider.code,progress=progress,origin=origin)


async def check_cmee(live, package, settings, worker=Path("/worker")):
    from .cmee import Exercise, CASES
    from .trial import run
    check = Exercise()
    async with httpx.AsyncClient(timeout=httpx.Timeout(155.0, connect=5.0), trust_env=False,
                                 follow_redirects=False, limits=httpx.Limits(max_connections=1)) as client:
        provider = Generate(live, client, settings)
        try:
            cases = await asyncio.wait_for(run(provider, package=package, worker_package=worker,
                                               exercise=check, limit=1), timeout=TOTAL_SECONDS)
            if (len(cases) != len(CASES) or provider.calls != len(CASES)
                    or provider.received != provider.calls or provider.error
                    or any(type(n) is not int or not 0 <= n <= TOTAL_SECONDS * 1000 for n in cases)):
                raise ValueError()
            return dict(ok=True, cmee_ms=cases)
        except (Exception, SystemExit) as exc:
            stage = provider.error or ("timeout" if isinstance(exc, TimeoutError) else check.stage)
            return dict(ok=False, cmee_done=len(check.checked), stage=stage,
                        calls=provider.calls, received=provider.received, code=provider.code)


def main():
    fd = os.dup(1)
    with open(os.devnull,"w") as silent:
        os.dup2(silent.fileno(),1)
        os.dup2(silent.fileno(),2)
    logging.disable(logging.CRITICAL)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    os.umask(0o077)
    live = "--live" in sys.argv[1:]
    cmee = "--cmee" in sys.argv[1:]
    report = dict(ok=False,stage="setup",origin="unknown")
    try:
        if sys.argv[1:] not in ([],["--live"],["--cmee"],["--live","--cmee"]) or not __debug__ or os.geteuid()==0:
            raise ValueError()
        credentials = tuple(os.environ.pop(k,"") for k in CREDENTIALS)
        if any(k.startswith(("SUPABASE_","PGHOST","PGUSER","EMLIS_STRIPE_","FCM_","DATABASE_URL")) for k in os.environ):
            raise ValueError()
        # Credentials never enter the app's configuration or an initdb child.
        report = dict(ok=False,stage="configuration",origin="unknown")
        report = asyncio.run((check_cmee if cmee else measure)(live,Path("/app"),credentials))
    except (Exception,SystemExit):
        pass
    line = ("EMLIS_MEASURE_9B " if live else "EMLIS_MEASURE_OFFLINE ")+json.dumps(report,separators=(",",":"))
    os.write(fd,(line+"\n").encode())
    os.close(fd)
    return 0 if report["ok"] else 1


if __name__=="__main__":
    sys.exit(main())
