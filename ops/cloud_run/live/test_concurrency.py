"""Local PostgreSQL, fictional Free requests, 70 ms synthetic generation only.

Fetch the two commits listed below before running. The default suite skips this
benchmark unless EMLIS_BENCH_INITIAL=1. It makes no external requests.
"""
import os
import subprocess
from ops.cloud_run.live.test_initial import app, sessions, person, save
import pytest, sys, asyncio, httpx, json, time
from pathlib import Path
from unittest.mock import AsyncMock


BASE = "65a1ec36cf3535ed58a0098370167a2a7eb667df"
CANDIDATE = "28c16d071aeeec65b0521611cb1a795e2d2520cc"
pytestmark = pytest.mark.skipif(os.getenv("EMLIS_BENCH_INITIAL") != "1", reason="opt-in comparison")


@pytest.fixture(scope="module")
def delivery_code(tmp_path_factory):
    from ops.cloud_run.live.combined import _archive, INFERENCE, REPOSITORY
    root = tmp_path_factory.mktemp("runtime")
    _archive(root, CANDIDATE)
    baseline = root / "baseline.py"
    baseline.write_bytes(subprocess.check_output(
        ["git", "-C", str(REPOSITORY), "show", BASE + ":" + str(INFERENCE / "initial_worker.py")],
        env={**os.environ, "GIT_NO_LAZY_FETCH":"1", "GIT_ALLOW_PROTOCOL":""}))
    return root, root / INFERENCE


@pytest.mark.parametrize("n,limit,mode",[(n,k,"test") for n in (1,10,100) for k in (1,4,20)]
                         + [(21,20,"gate"),(21,20,"interrupt"),(21,20,"drain")])
def test_bench(app,monkeypatch,n,limit,mode,delivery_code):
    folder, runtime = delivery_code
    monkeypatch.syspath_prepend(str(folder))
    monkeypatch.syspath_prepend(str(runtime))
    for name in ("initial_worker","baseline","emlis_cloud_transport","emlis_cloud_events",
                 "emlis_thread_store","emlis_thread_service"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    import initial_worker,baseline,emlis_thread_store
    assert Path(initial_worker.__file__).parent == runtime
    from test_initial_reply_stop import BODY
    from test_emlis_natural_reply_application import _active_application_owner
    from cocolon_meaning_experience_engine.natural_reply import NaturalReply
    db,first,other=app
    def forbid(*a,**k):
        raise AssertionError("no external calls")
    monkeypatch.setattr(httpx.AsyncHTTPTransport,"handle_async_request",forbid)
    monkeypatch.setattr(httpx.HTTPTransport,"handle_request",forbid)
    for _ in range(n): assert save(first,person(db))["queued"]
    interrupted=set()
    async def rpc(name,payload,**_):
        if name in {"emlis_thread_commit", "emlis_thread_history_read", "emlis_thread_read", "emlis_thread_context", "emlis_thread_related_context"}:
            return await db.rpc(name, payload)
        assert name in {"emlis_cloud_save", "emlis_cloud_take", "emlis_cloud_commit"}
        args = ",".join(f"{k} => ${i}" for i, k in enumerate(payload, 1))
        values = [json.dumps(v) if isinstance(v, (list, dict)) else v for v in payload.values()]
        raw = db.query(f"select public.{name}({args}) as val", values, "service_role", error_message=True)
        assert "code" not in raw, raw
        result = raw["rows"][0]["val"]
        if name=="emlis_cloud_take" and result and not interrupted:
            interrupted.add(name)
            raise httpx.ReadTimeout("simulated response loss")
        return httpx.Response(200, content=json.dumps(result), headers={"content-type":"application/json"})
    stop=asyncio.Event()
    active=peak=done=0
    full=asyncio.Event()
    release=asyncio.Event()
    async def respond(material):
        nonlocal active,peak
        active+=1
        peak=max(active,peak)
        try:
            if mode!="test":
                if active==limit:
                    full.set()
                await release.wait()
            else:
                await asyncio.sleep(.070)
        finally:
            active-=1
        return NaturalReply(BODY, "synthetic", material.source_prefix_ref)
    provider=AsyncMock(side_effect=respond)
    owner=_active_application_owner(monkeypatch,provider,"paid")
    monkeypatch.setattr(emlis_thread_store,"sb_post_rpc",rpc)
    import math,statistics
    starts=[]
    finishes=[]
    orig=owner.run_initial_job
    async def wrapped(**kw):
        nonlocal done
        starts.append(time.monotonic()-start)
        try:
            return await orig(**kw)
        finally:
            finishes.append(time.monotonic()-start)
            done+=1
            if done==n: stop.set()
    monkeypatch.setattr(type(owner),"run_initial_job",lambda self,**kw: wrapped(**kw))
    start=time.monotonic()
    worker=baseline.poll_initial(owner,stop) if limit==1 else initial_worker.poll_initial(owner,stop,limit=limit)
    async def watch(event):
        await full.wait()
        assert provider.await_count==limit
        assert first.execute("select state,count(*) from emlis_delivery.initial group by state order by state").fetchall()==[("started",20),("waiting",1)]
        event.set()
        if mode=="drain": release.set()
    if mode in ("interrupt","drain"):
        worker.close()
        sup=initial_worker.supervise(owner,stop,watch,limit=limit,grace_seconds=.03 if mode=="interrupt" else 5)
        if mode=="interrupt":
            with pytest.raises(RuntimeError):
                asyncio.run(asyncio.wait_for(sup,timeout=12))
            db.conn.execute("update emlis_delivery.initial set expires_at=now()-interval '1 minute' where state='started'")
            for _ in range(limit):
                if first.execute("select count(*) from emlis_delivery.initial where state='started'").fetchone()==(0,): break
                assert asyncio.run(initial_worker.process_one(owner))=="idle"
            assert first.execute("select count(*) from emlis_delivery.initial where state='inspect' and token is null").fetchone()==(20,)
        else:
            asyncio.run(asyncio.wait_for(sup,timeout=12))
            assert first.execute("select count(*) from emlis_delivery.initial where state='done'").fetchone()==(20,)
        assert first.execute("select count(*) from emlis_delivery.initial where state='waiting' and claims=0").fetchone()==(1,)
        assert active==0 and peak==limit and provider.await_count==limit
        return
    if mode=="gate":
        async def check():
            task=asyncio.create_task(worker)
            await full.wait()
            await asyncio.sleep(.02)
            assert first.execute("select state,count(*) from emlis_delivery.initial group by state order by state").fetchall()==[("started",20),("waiting",1)]
            release.set()
            await task
        asyncio.run(asyncio.wait_for(check(),timeout=15))
        assert peak==limit
    else:
        asyncio.run(asyncio.wait_for(worker, timeout=40))
    print("DETAIL", n,limit,*(round(v,3) for v in (min(finishes),statistics.median(finishes),sorted(finishes)[math.ceil(.95*n)-1],max(finishes),max(starts))),flush=True)
    print("BENCH", n,limit,"s",round(time.monotonic()-start,3),"peak",peak,"calls",provider.await_count,flush=True)
    assert provider.await_count==n
    assert 1<=peak<=limit and (limit==1 or n==1 or peak>1)
    assert first.execute("select count(*) from emlis_delivery.initial where state='done' and claims=1").fetchone()==(n,)
