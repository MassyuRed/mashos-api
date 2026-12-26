"""One iteration of the real worker with synthetic profiles and fake queue + provider."""
import asyncio
from copy import deepcopy
from dataclasses import asdict
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
import astor_job_queue as queue
import astor_worker as worker
import api_emotion_submit as api
import api_self_structure as graph
import analysis_cumulative_service as maps
from follow_request_notifications import FOLLOW_REQUEST_NOTIFICATION_BODY, follow_request_notification_data

ACTOR, OWNER, RID = [str(UUID(int=n)) for n in (1,2,3)]
STAMP = "2025-01-01T00:00:00Z"
MARK = "native_dispatch_unconfirmed"


class Fixture:
    def __init__(self, monkeypatch, kind="follow_request", legacy=False):
        self.calls = []
        self.outcomes = [200]
        self.lose = None
        self.preflight = "ok"
        if kind == "follow_request":
            actor, body = ACTOR, FOLLOW_REQUEST_NOTIFICATION_BODY
            data = follow_request_notification_data(OWNER,RID)
        else:
            actor, body = OWNER, "わたしマップが更新されました"
            data = dict(type=kind, target="watashi_map", user_id=OWNER, report_id=RID,
                        version_key="artifact:" + UUID(RID).hex + "@1")
        self.row = asdict(queue.AstorJob(
            job_key=f"fcm_push:{kind}:fixture",job_type="send_fcm_push_v1",user_id=actor,
            worker_id="fixture",attempts=1,max_attempts=3,priority=1,status="running",
            payload=dict(title="Emlis",event_type=kind,actor_user_id=actor,recipient_mode="user_ids",
                         recipient_user_ids=[OWNER],exclude_user_ids=[],body=body,data=data),
            run_after=STAMP,started_at=STAMP,updated_at=STAMP))
        monkeypatch.setenv("ASTOR_WORKER_ID","fixture")
        monkeypatch.setenv("ASTOR_WORKER_JOB_TYPES","send_fcm_push_v1")
        monkeypatch.setattr(worker,"_run_worker_maintenance",AsyncMock())
        monkeypatch.setattr(graph,"_get_follow_request_by_id",AsyncMock(return_value=dict(
            id=RID, requester_user_id=ACTOR,target_user_id=OWNER)))
        monkeypatch.setattr(graph,"_is_already_registered",AsyncMock(return_value=False))
        monkeypatch.setattr(maps,"read_maps",AsyncMock(return_value={"subscription_tier":"plus","items":[{"id":RID}]}))
        async def profile(*args, **kwargs):
            if self.preflight == "failure":
                raise TimeoutError("fixture")
            return httpx.Response(200,json=[{"id":OWNER,"push_enabled":self.preflight!="off","push_token":"device"}])
        monkeypatch.setattr(worker,"sb_get",profile)
        monkeypatch.setattr(worker, "_notification_consent", AsyncMock(return_value=True))
        self.preference = AsyncMock(return_value=httpx.Response(200, json=True))
        monkeypatch.setattr(worker, "sb_post_rpc", self.preference)
        monkeypatch.setattr(worker,"_fetch_push_tokens_for_users",AsyncMock(return_value={OWNER:"device"}))
        monkeypatch.setattr(queue,"ensure_supabase_config",lambda:None)
        monkeypatch.setattr(queue,"sb_patch",self.patch)
        monkeypatch.setattr(api,"FCM_PUSH_ENABLED",True)
        monkeypatch.setattr(api,"FCM_SERVER_KEY","fixture")
        monkeypatch.setattr(api,"_is_fcm_enabled",lambda:True)
        monkeypatch.setattr(api,"_has_fcm_v1_credentials",lambda:not legacy)
        monkeypatch.setattr(api,"_get_fcm_oauth_access_token",lambda:("fixture",None,"unused",None))
        async def post(client,*args,**kwargs):
            self.calls.append(self.row.get("last_error"))
            outcome = self.outcomes.pop(0)
            if isinstance(outcome,BaseException):
                raise outcome
            return httpx.Response(outcome,json={"success":1,"failure":0} if legacy else {"name":"fixture"})
        class SyntheticClient:
            def __init__(self, **kwargs): pass
            async def __aenter__(self): return self
            async def __aexit__(self,*args): pass
        SyntheticClient.post=post
        monkeypatch.setattr(httpx,"AsyncClient",SyntheticClient)
        self.patchtool=monkeypatch

    async def patch(self,path,*,params,json,**kwargs):
        assert path==f"/rest/v1/{queue.JOBS_TABLE}"
        for field, condition in params.items():
            if field=="select":continue
            if field=="or":
                marker = queue.WEB_UNCONFIRMED if self.row["job_type"] == "send_web_push_v1" else MARK
                assert condition==f"(last_error.is.null,last_error.neq.{marker})"
                if self.row.get("last_error")==marker:
                    return httpx.Response(200,json=[])
                continue
            assert condition.startswith("eq.") or condition=="is.null"
            if condition!=("is.null" if self.row[field] is None else "eq."+str(self.row[field])):
                return httpx.Response(200,json=[])
        if self.lose=="finish" and json.get("status")=="done":
            return httpx.Response(200,json=[])
        self.row.update(json)
        if self.lose=="reserve" and json.get("last_error")==MARK:
            raise httpx.ReadTimeout("lost marker acknowledgement")
        return httpx.Response(200,json=[deepcopy(self.row)])

    def once(self):
        async def drive():
            stop=asyncio.Event()
            async def claim(**kwargs):
                stop.set()
                return queue.AstorJob(**deepcopy(self.row))
            self.patchtool.setattr(worker,"claim_job",claim)
            self.patchtool.setattr(worker,"fetch_next_queued_job",AsyncMock(return_value=queue.AstorJob(**deepcopy(self.row))))
            await worker._aggregate_loop(stop)
        asyncio.run(drive())

    def stale(self, snapshot=None):
        self.patchtool.setattr(queue,"sb_get",AsyncMock(return_value=httpx.Response(200,json=[snapshot or deepcopy(self.row)])))
        return asyncio.run(queue.requeue_stale_running_jobs(stale_running_seconds=60))


@pytest.mark.parametrize("event",["follow_request","watashi_map_updated"])
@pytest.mark.parametrize("legacy",[False,True])
@pytest.mark.parametrize("outcome",[httpx.ReadTimeout("accepted then disconnected"),httpx.WriteTimeout("partial"),503])
def test_unknown_never_requeues(monkeypatch,event,legacy,outcome):
    f=Fixture(monkeypatch,event,legacy)
    f.outcomes=[outcome]
    f.once()
    assert f.row["status"]=="failed" and f.row["last_error"]==MARK
    assert f.calls==[MARK] and f.stale()==0


@pytest.mark.parametrize("event",["follow_request","watashi_map_updated"])
@pytest.mark.parametrize("outcome",[httpx.ConnectTimeout("before connection"),429])
def test_safe_failure_is_retryable(monkeypatch,event,outcome):
    f=Fixture(monkeypatch,event)
    f.outcomes=[outcome,200]
    f.once()
    assert f.row["status"]=="queued" and f.row["last_error"]!=MARK
    f.row.update(status="running",attempts=2)
    f.once()
    assert f.row["status"]=="done" and f.calls==[MARK,MARK]


@pytest.mark.parametrize("stage",["reserve","finish"])
def test_restart_after_ambiguous_state(monkeypatch,stage):
    f=Fixture(monkeypatch)
    f.lose=stage
    f.once()
    assert f.row["status"]=="running" and f.row["last_error"]==MARK
    assert f.calls==([] if stage=="reserve" else [MARK])
    f.lose=None
    assert f.stale()==0 and f.row["status"]=="failed" and f.row["last_error"]==MARK


def test_stale_scan_cannot_race_a_new_marker_or_worker(monkeypatch):
    f=Fixture(monkeypatch)
    snapshot=deepcopy(f.row)
    f.row["last_error"]=MARK
    assert f.stale(snapshot)==0 and f.row["status"]=="running"
    f.row.update(last_error=None,worker_id="replacement")
    assert f.stale(snapshot)==0 and f.row["status"]=="running"
    assert f.stale()==1 and f.row["status"]=="queued"


def test_oauth_retry_after_rejection(monkeypatch):
    f=Fixture(monkeypatch)
    f.outcomes=[401,200]
    f.once()
    assert f.calls==[MARK,MARK] and f.row["status"]=="done"


@pytest.mark.parametrize("event", ["follow_request", "watashi_map_updated"])
@pytest.mark.parametrize("allowed", [True, False, "true"])
def test_current_recipient_preference_precedes_dispatch(monkeypatch, event, allowed):
    f = Fixture(monkeypatch, event)
    f.preference.return_value = httpx.Response(200, json=allowed)
    f.once()
    f.preference.assert_awaited_once_with(
        "emlis_push_allowed", {"p_owner": OWNER, "p_kind": event}, timeout=5.0,
    )
    assert f.calls == ([MARK] if allowed is True else [])
    assert f.row["status"] == ("done" if type(allowed) is bool else "queued")


@pytest.mark.parametrize("stage",["off","failure"])
def test_profile_precedes_permit(monkeypatch,stage):
    f=Fixture(monkeypatch)
    f.preflight=stage
    f.once()
    assert f.calls==[] and f.row["last_error"]!=MARK
    assert f.row["status"]==("done" if stage=="off" else "queued")


def test_two_callbacks_and_stale_owner_cannot_reuse_a_claim(monkeypatch):
    f=Fixture(monkeypatch)
    original=queue.AstorJob(**deepcopy(f.row))
    async def race():
        one=queue.native_dispatch_for(deepcopy(original))
        two=queue.native_dispatch_for(deepcopy(original))
        results=await asyncio.gather(one.deliver(worker._handle_send_fcm_push_v1),
                                    two.deliver(worker._handle_send_fcm_push_v1),return_exceptions=True)
        assert sum(isinstance(r,dict) and r["status"]=="sent" for r in results)==1
        assert f.calls==[MARK]
        f.row.update(last_error=None,worker_id="replacement")
        with pytest.raises(RuntimeError):
            await queue.native_dispatch_for(original).deliver(worker._handle_send_fcm_push_v1)
        assert f.calls==[MARK]
    asyncio.run(race())


def test_crash_after_marker_cannot_reopen_the_job(monkeypatch):
    f=Fixture(monkeypatch)
    f.outcomes=[asyncio.CancelledError()]
    with pytest.raises(asyncio.CancelledError):
        f.once()
    assert f.row["status"]=="running" and f.row["last_error"]==MARK
    assert f.stale()==0 and f.row["status"]=="failed"
    assert f.calls==[MARK]


def test_provider_auth_failure_before_marker_retries(monkeypatch):
    f=Fixture(monkeypatch)
    def auth():
        raise RuntimeError("synthetic")
    monkeypatch.setattr(api,"_get_fcm_oauth_access_token",auth)
    f.once()
    assert f.calls==[] and f.row["status"]=="queued" and f.row["last_error"]!=MARK


@pytest.mark.parametrize("kind",["emotion_log_once","deep_insight_theme_ready","deep_insight_record_ready","generic","friend_request"])
def test_existing_other_routes_unchanged(monkeypatch,kind):
    f=Fixture(monkeypatch)
    f.row["job_key"]=f"fcm_push:{kind}:fixture"
    assert queue.native_dispatch_for(queue.AstorJob(**f.row)) is None


@pytest.mark.parametrize("kind",["follow_request","watashi_map_updated"])
def test_multiple_native_tokens_for_one_profile_rejected_before_any_send(monkeypatch,kind):
    f=Fixture(monkeypatch,kind)
    # Both ordinary app paths already require a single profiles row. A
    # malformed multi-device response must not send to an arbitrary subset.
    rows=[{"id":OWNER,"push_enabled":True,"push_token":token} for token in ("one","two")]
    monkeypatch.setattr(worker,"sb_get",AsyncMock(return_value=httpx.Response(200,json=rows)))
    monkeypatch.setattr(worker,"_fetch_push_tokens_for_users",api._fetch_push_tokens_for_users)
    monkeypatch.setattr(api,"sb_post_rpc",AsyncMock(return_value=httpx.Response(
        200,json=[{"user_id":OWNER,"token":row["push_token"]} for row in rows])))
    f.once()
    assert f.calls==[] and f.row["status"]=="queued" and f.row["last_error"]!=MARK


def test_two_web_subscriptions_for_one_owner_remain_independent(monkeypatch):
    import web_push as web
    from types import SimpleNamespace
    devices=[str(UUID(int=n)) for n in (6,7)]
    finished=[]
    async def rpc(name, data):
        if name=="web_push_pending_subscriptions":
            return devices
        assert data["p_subscription"] in devices
        if name=="web_push_claim_delivery":
            return {"claim_id":data["p_subscription"]}
        assert name=="web_push_finish_delivery"
        finished.append((data["p_subscription"],data["p_state"]))
        return True
    monkeypatch.setattr(web,"web_push_config",lambda:SimpleNamespace(key_id="fixture"))
    monkeypatch.setattr(web,"web_push_rpc",rpc)
    monkeypatch.setattr(web,"eligible_notice",AsyncMock(return_value={"type":"follow_request"}))
    monkeypatch.setattr(web,"send_web_push",AsyncMock(side_effect=["unknown","accepted"]))
    result=asyncio.run(web.deliver_web_push_job(OWNER,{"event_id":RID}))
    assert result["counts"]=={"unknown":1,"accepted":1}
    assert finished==[(devices[0],"unknown"),(devices[1],"accepted")]


def web_fixture(monkeypatch):
    f = Fixture(monkeypatch)
    f.row.update(job_type="send_web_push_v1", job_key="web_push:" + RID,
                 user_id=OWNER, payload={"event_id": RID})
    monkeypatch.setenv("ASTOR_WORKER_JOB_TYPES", f.row["job_type"])
    return f


@pytest.mark.parametrize("ack", [False, None, 1, "true", {}, RuntimeError("storage unavailable"),
                                 httpx.ReadTimeout("no acknowledgement"), True])
def test_web_worker_requires_positive_finish_for_each_device(monkeypatch, ack):
    import web_push as web
    from types import SimpleNamespace

    f = web_fixture(monkeypatch)
    devices = [str(UUID(int=n)) for n in (6, 7)]
    rpc = AsyncMock(side_effect=[devices, {"claim_id": devices[0]}, ack, {"claim_id": devices[1]}, True])
    send = AsyncMock(return_value="accepted")
    monkeypatch.setattr(web, "web_push_config", lambda: SimpleNamespace(key_id="fixture"))
    monkeypatch.setattr(web, "web_push_rpc", rpc)
    monkeypatch.setattr(web, "eligible_notice", AsyncMock(return_value={"type":"follow_request"}))
    monkeypatch.setattr(web, "send_web_push", send)
    f.once()
    assert [call.args[2]["claim_id"] for call in send.await_args_list] == devices
    assert (f.row["status"], f.row["last_error"]) == (
        ("done", None) if ack is True else ("failed", "web_push_finish_unconfirmed"))
    assert f.stale() == 0


@pytest.mark.parametrize("next_result", [{"status":"settled"}, RuntimeError("temporary failure")])
def test_web_worker_does_not_erase_unconfirmed_result_on_sibling_retry(monkeypatch, next_result):
    f = web_fixture(monkeypatch)
    marker = "web_push_finish_unconfirmed"
    deliver = AsyncMock(side_effect=[{"status":"unconfirmed", "retry":True}, next_result,
                                     {"status":"settled"}])
    monkeypatch.setattr(worker, "deliver_web_push_job", deliver)
    f.once()
    assert (f.row["status"], f.row["last_error"]) == ("queued", marker)
    f.row.update(status="running", attempts=2)
    f.once()
    if isinstance(next_result, Exception):
        assert (f.row["status"], f.row["last_error"]) == ("queued", marker)
        f.row.update(status="running", attempts=3)
        f.once()
    assert (f.row["status"], f.row["last_error"]) == ("failed", marker)


def test_web_worker_stale_scan_preserves_unconfirmed_result(monkeypatch):
    f = web_fixture(monkeypatch)
    initial = deepcopy(f.row)
    f.row.update(last_error="web_push_finish_unconfirmed")
    assert f.stale(initial) == 0 and f.row["status"] == "running"
    assert f.stale() == 1 and f.row["status"] == "queued"
    assert f.row["last_error"] == "web_push_finish_unconfirmed"
    f.row.update(attempts=3, status="running")
    assert f.stale() == 0 and f.row["status"] == "failed"
    assert f.row["last_error"] == "web_push_finish_unconfirmed"
