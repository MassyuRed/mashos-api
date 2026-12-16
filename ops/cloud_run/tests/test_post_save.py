"""Receipt → jobs → separate worker. Real SQL, synthetic accounts, no external deliveries."""
import asyncio
import json
from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

import test_initial_reply_stop as api
from test_atomic_save import atomic, execute, SAVE, SUBMIT, data, _atomic_child
from test_dispatch import seed
from test_initial_job_runtime import candidate
from test_recovery_model import model, rows

OPS = Path(__file__).resolve().parents[1]
worker = SimpleNamespace(**runpy.run_path(str(OPS / "post_save.py")))
TAKE = "emlis_effect_take"
BEGIN = "emlis_effect_begin"
FINISH = "emlis_effect_finish"
ATOMIC = "emlis_effect_begin_atomic"
SNAPSHOT = "emlis_pattern_snapshot"
COMMIT = "emlis_pattern_commit"
NOTIFY = "emlis_queue_notification"
POST_RPC = {TAKE, BEGIN, FINISH, ATOMIC, SNAPSHOT, COMMIT, NOTIFY, "emlis_queue_aggregate"}


@pytest.fixture(scope="module")
def combined(atomic):
    db, source = atomic
    for name in ("post_dispatch.sql", "aggregate_fixture.sql", "aggregate_jobs.sql",
                 "pattern_fixture.sql", "pattern_jobs.sql"):
        sql = Path(__file__).with_name(name).read_text()
        db.proc.stdin.write(json.dumps({"sql": sql, "script": True}) + "\n")
        db.proc.stdin.flush()
        result = json.loads(db.proc.stdout.readline())
        assert "code" not in result, result
    return db, source


@pytest.fixture
def case(combined):
    db, source = combined
    rows(db, "begin")
    try:
        yield db, source
    finally:
        rows(db, "rollback")


def raw_rpc(db, name, payload, role="service_role"):
    assert name in POST_RPC
    named = ",".join(f"{key} => ${i+1}" for i, key in enumerate(payload))
    values = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in payload.values()]
    return db.query(f"select public.{name}({named}) as value", values, role, error_message=True)


def sql(db, name, **args):
    result = raw_rpc(db, name, args)
    assert "code" not in result, result
    return result["rows"][0]["value"]


def submit(db, *, notify=True, insight=False):
    request = data(db, "plus")
    request["p_record"]["notify_followers"] = notify
    if insight:
        request["p_record"].update(emotions=["自己理解"],
            emotion_details=[{"type":"自己理解", "strength":"medium"}])
    saved = execute(db, SAVE, request)
    assert "code" not in saved, saved
    return request["p_input_id"]


def statuses(db, key):
    return {r["kind"]: r["state"] for r in rows(db,
        "select kind,state from recovery_model.effects where input_id=$1", key)}


def isolate(db, key, kind):
    rows(db, """update recovery_model.effects set available_at=now()+interval '1 hour'
        where input_id=$1 and kind<>$2""", key, kind)


def age(db, key):
    rows(db, """update recovery_model.effects set expires_at=now()-interval '1 minute'
        where input_id=$1 and state in ('leased','started')""", key)


def queue(db, task, owner):
    return sql(db, "emlis_queue_aggregate", **task, p_options={
        "owner": owner, "observed": True, "delay": 20, "timezone": "Asia/Tokyo",
        "system_user": "00000000-0000-4000-8000-000000000001"})


def test_full_save_and_dispatch(case, monkeypatch):
    db, source = case
    user, key = seed(db, "plus", only_user=True)
    with monkeypatch.context() as child:
        child.syspath_prepend(str(source))
        child.setattr(api, "_submit_process", _atomic_child)
        api._run_api(db, user, key, stop="notify")
    assert set(statuses(db, key)) == worker.AGGREGATES | {"notify", "ingest"}

    async def rpc(name, payload):
        return sql(db, name, **payload)

    async def aggregate(input_id, kind, token, user_id):
        assert user_id == user and input_id == key
        assert queue(db, dict(p_input_id=key, p_kind=kind, p_token=token), user)
        return "queued"

    notify = AsyncMock(return_value="queued")
    ingest = AsyncMock(return_value="processed")
    async def work():
        for _ in range(7):
            assert await worker.process_effect(rpc, asyncio.Event(), notify=notify, ingest=ingest,
                                               aggregate=aggregate) in ("queued","processed")
        assert await worker.process_effect(rpc, asyncio.Event()) == "idle"
    asyncio.run(work())
    assert statuses(db, key) == {**{k:"queued" for k in worker.AGGREGATES | {"notify"}},
                                  "ingest":"processed"}
    notify.assert_awaited_once()
    ingest.assert_awaited_once()
    assert ingest.await_args.kwargs["memo"] == api.MEMO
    sent = notify.await_args.kwargs
    assert set(sent) == {"owner_user_id","input_id","created_at","emotion_details"}
    assert sent["emotion_details"] == [{"type":"平穏","strength":"medium"}]
    assert api.MEMO not in str(sent)
    jobs = rows(db,"select job_key,payload from public.astor_jobs")
    assert len(jobs) == 5 and api.MEMO not in str(jobs)


@pytest.mark.parametrize("notification,insight", [(False,False), (False,True), (True,True)])
def test_no_private_delivery(case, notification, insight):
    db, _ = case
    key = submit(db, notify=notification, insight=insight)
    assert set(statuses(db, key)) == worker.AGGREGATES | {"ingest"}


@pytest.mark.parametrize("kind", ["notify","map","ingest"])
def test_only_unstarted_work_reclaimed(case, kind):
    db, _ = case
    key = submit(db)
    isolate(db,key,kind)
    first = sql(db,TAKE)
    assert set(first)=={"p_input_id","p_token","p_kind"} and first["p_kind"] == kind
    assert sql(db,TAKE) is None
    age(db,key)
    current = sql(db,TAKE)
    assert current["p_token"] != first["p_token"] and sql(db,BEGIN,**first) is None
    started = sql(db,BEGIN,**current)
    assert started and sql(db,BEGIN,**current) is None
    assert ("memo" in started) == (kind=="ingest")
    age(db,key)
    new = sql(db,TAKE)
    if kind in worker.AGGREGATES:
        assert new["p_token"] != current["p_token"]
        assert not queue(db,current,started["user_id"])
        assert sql(db,BEGIN,**new) and queue(db,new,started["user_id"])
    else:
        assert new is None and statuses(db,key)[kind]=="inspect"
    assert not sql(db,FINISH, **current, p_outcome="skipped")


@pytest.mark.parametrize("change", ["edit","deleted","private","late","bad-token"])
def test_recheck_before_notification(case,change):
    db, _ = case
    key = submit(db)
    isolate(db,key,"notify")
    claimed = sql(db,TAKE)
    if change=="bad-token":
        claimed["p_token"] = str(uuid4())
    else:
        rows(db,{"edit":"update public.emotions set memo='変更' where id=$1",
                 "deleted":"delete from public.emotions where id=$1",
                 "private":"update public.emotions set is_secret=true where id=$1",
                 "late":"update recovery_model.effects set enqueue_time=now()-interval '10 minutes' where input_id=$1"
                 }[change],key)
    assert sql(db,BEGIN,**claimed) is None
    if change=="deleted":
        assert not statuses(db,key)
    elif change!="bad-token":
        assert statuses(db,key)["notify"]=="inspect"


@pytest.mark.parametrize("kind", ["ingest", "notify"])
@pytest.mark.parametrize("fault", ["after-start","after-receipt","lost-finish","ambiguous"])
def test_no_double_effect(case, kind, fault):
    db,_=case
    key=submit(db)
    isolate(db,key,kind)
    seen=0
    async def service(**args):
        nonlocal seen
        seen+=1
        if fault=="ambiguous":
            raise TimeoutError("sensitive")
        return "queued" if kind=="notify" else "processed"

    async def rpc(name,payload):
        if name==FINISH and fault=="after-receipt":
            raise TimeoutError("no acknowledgement")
        value=sql(db,name,**payload)
        if (name==BEGIN and fault=="after-start") or (name==FINISH and fault=="lost-finish"):
            raise TimeoutError("lost acknowledgement")
        return value
    async def work():
        return await worker.process_effect(rpc, asyncio.Event(), notify=service, ingest=service)
    if fault=="ambiguous":
        assert asyncio.run(work())=="inspect"
    else:
        with pytest.raises(TimeoutError):
            asyncio.run(work())
    age(db,key)
    assert asyncio.run(work())=="idle" and asyncio.run(work())=="idle"
    assert seen==(0 if fault=="after-start" else 1)
    assert statuses(db,key)[kind]==(("queued" if kind=="notify" else "processed")
                                    if fault=="lost-finish" else "inspect")


def test_retry_only_safe_notification_reads(case):
    db,_=case
    key=submit(db)
    isolate(db,key,"notify")
    for attempt in range(3):
        task=sql(db,TAKE)
        assert sql(db,BEGIN,**task)
        assert sql(db,FINISH,**task,p_outcome="retry")
        assert sql(db,TAKE) is None
        rows(db,"update recovery_model.effects set available_at=now() where input_id=$1 and kind='notify'",key)
    assert statuses(db,key)["notify"]=="inspect" and sql(db,TAKE) is None


def test_repair_failed_schedule_only_once(case):
    db,_=case
    rows(db,"revoke insert on recovery_model.effects from service_role")
    key=submit(db)
    assert not statuses(db,key)
    rows(db,"grant insert on recovery_model.effects to service_role")
    user=rows(db,"select user_id from public.emotions where id=$1",key)[0]["user_id"]
    for owner,expected in ((str(uuid4()),False),(user,True),(user,False)):
        result=db.query("select recovery_model.repair_effects($1,$2) as ok",[owner,key],"service_role")
        assert result["rows"]==[{"ok":expected}]
    assert len(statuses(db,key))==7


def test_permission_boundaries(combined):
    db,_=combined
    for role in ("anon","authenticated"):
        args=dict(p_kind="map",p_input_id=str(uuid4()),p_token=str(uuid4()))
        for name,body in [(TAKE,{}),(BEGIN,args),(FINISH,{**args,"p_outcome":"inspect"})]:
            assert raw_rpc(db,name,body,role)["code"]=="42501"


def _worker_after_loss(pipe, user, key, stop):
    async def run(patch, db, uid, input_id, _mode):
        import signal
        import httpx
        from unittest.mock import Mock
        from functools import partial
        from test_dispatch import install

        patch.setenv("ASTOR_WORKER_QUEUE_ENABLED", "true")
        patch.setenv("COCOLON_ANALYSIS_OBSERVED_MODE", "development")
        import api_emotion_submit as route
        import analysis_cumulative_service as maps
        import astor_worker
        import emlis_thread_store
        import post_save
        import supabase_client

        assert Path(post_save.__file__).parent == Path(astor_worker.__file__).parent
        owner, provider, tracked = install(db, patch)
        transport = emlis_thread_store.sb_post_rpc
        handlers = {}
        aggregate_active = asyncio.Event()
        replied = asyncio.Event()
        scheduled = asyncio.Event()
        patch.setattr(maps, "read_maps", AsyncMock(return_value={"subscription_tier":"plus","items":[]}))
        engine = route.astor_engine
        patch.setattr(type(engine._matcher), "match", Mock(return_value=[SimpleNamespace(key="sample",score=0.5)]))
        patch.setattr(engine._patterns, "get_user_patterns", Mock(side_effect=AssertionError("Legacy read")))
        written = Mock(side_effect=AssertionError("Unscoped write"))
        patch.setattr(engine._patterns, "_write", written)

        async def rpc(name, payload, **kwargs):
            if name in POST_RPC:
                value = sql(db, name, **payload)
                if name==TAKE and value is None:
                    scheduled.set()
                return httpx.Response(200, json=value)
            response = await transport(name, payload, **kwargs)
            if name=="emlis_initial_job_commit" and any(
                    event["kind"]=="OBSERVATION" for event in payload["p_events"]):
                assert response.status_code == 200
                replied.set()
            return response

        async def aggregate(**kwargs):
            aggregate_active.set()
            return None

        async def stop_once_finished():
            for event in (aggregate_active, replied, scheduled):
                await event.wait()
            handlers[signal.SIGTERM]()

        patch.setattr(emlis_thread_store, "sb_post_rpc", rpc)
        patch.setattr(supabase_client, "sb_post_rpc", rpc)
        patch.setattr(asyncio.get_running_loop(), "add_signal_handler", handlers.__setitem__)
        patch.setattr(astor_worker, "_run_worker_maintenance", AsyncMock())
        patch.setattr(astor_worker, "fetch_next_queued_job", AsyncMock(side_effect=aggregate))
        patch.setattr(astor_worker, "claim_job", AsyncMock(side_effect=AssertionError("no live queue")))
        patch.setattr(route, "_fetch_follow_viewer_ids", AsyncMock(side_effect=AssertionError("no opt-in")))
        await asyncio.wait_for(asyncio.gather(
            astor_worker._worker_loop(initial_owner=owner,post_save_loop=partial(post_save.poll,owner.store._rpc)),
            stop_once_finished()),timeout=20)
        assert 0 in tracked
        provider.assert_awaited_once()
        route._fetch_follow_viewer_ids.assert_not_awaited()
        written.assert_not_called()
        patterns = rows(db, "select structures from public.mymodel_structure_patterns where user_id=$1", uid)[0]["structures"]
        assert patterns["sample"]["stats"]["count"] == 1
        assert patterns["sample"]["triggers"][0]["is_secret"] is True
        assert statuses(db,input_id) == {**{k:"queued" for k in worker.AGGREGATES},"ingest":"processed"}

    api._submit=run
    api._submit_process(pipe,user,key,stop)


def test_process_loss_then_three_worker_loops(combined, monkeypatch, tmp_path):
    # Use independent commits. The mock transport deliberately makes rejected
    # writes to check permissions and would abort an enclosing SQL transaction.
    db, source = combined
    user, key = seed(db, "plus", only_user=True)
    stage = runpy.run_path(str(OPS / "stage.py"))
    built = tmp_path / "worker"
    stage["stage"](OPS.parents[1], "worker", built, candidate=True)
    with monkeypatch.context() as child:
        child.syspath_prepend(str(source))
        child.setattr(api, "_submit_process", _atomic_child)
        api._run_api(db, user, key, stop="before-ack")
    assert set(statuses(db,key).values())=={"pending"}
    with monkeypatch.context() as child:
        child.syspath_prepend(str(built / stage["INFERENCE"]))
        child.setattr(api, "_submit_process", _worker_after_loss)
        api._run_api(db, user, key, stop=False)
    assert sql(db,TAKE) is None
    assert rows(db,"select count(*)::int as jobs from public.astor_jobs")==[{"jobs":5}]
    asyncio.run(api._reopen(monkeypatch, db, user, key, stop=False))
