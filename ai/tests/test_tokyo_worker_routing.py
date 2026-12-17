"""Exercise the actual worker entrypoint with synthetic settings and no network."""
import asyncio
import os
from pathlib import Path
import runpy
import sys
import subprocess
import json
from unittest.mock import AsyncMock, patch

root=Path(__file__).resolve().parents[1]/"services"/"ai_inference"


def exercise():
    sys.path.insert(0,str(root))
    def offline(event,args):
        if event in {"socket.connect","socket.sendto","socket.getaddrinfo"}:
            raise AssertionError("unexpected network")
    sys.addaudithook(offline)
    import emlis_cloud_events
    import emlis_cloud_transport as tr
    with patch.object(emlis_cloud_events,"install") as metrics, patch.object(tr,"start_worker") as run:
        runpy.run_path(str(root/"astor_worker.py"),run_name="__main__")
        metrics.assert_called_once_with("worker")
        run.assert_called_once()
    class Store:
        def __init__(self): self.log=[]
        async def _rpc(self,name,args):
            self.log.append(name)
            if name=="emlis_cloud_take_effect":
                return dict(p_kind="notify",p_input_id="example",p_token="test",material={})
            assert name=="emlis_cloud_notify"
            assert args["p_push"]==(os.environ["FCM_PUSH_ENABLED"]=="true")
            return ["viewer"]
    store=Store()
    import api_emotion_submit as api
    with patch.object(api,"_invalidate_emotion_log_receiver_caches",AsyncMock()):
        result=asyncio.run(tr.process_effect(store,asyncio.Event()))
    return result,store.log

def test_fresh_worker():
    for enabled,queue,limit,expected,paired in (
        ("true",None,"8","queued",True),
        ("false",None,"1","queued",False),
        ("true","false","1","uncertain",False),
    ):
        settings=dict(PYTHON_DOTENV_DISABLED="1", ASTOR_WORKER_QUEUE_ENABLED="true",
                      FCM_PUSH_ENABLED=enabled, EMLIS_INITIAL_CONCURRENCY=limit)
        if queue is not None:
            settings["FCM_PUSH_QUEUE_ENABLED"]=queue
        result=subprocess.run([sys.executable,"-IB",str(Path(__file__).resolve())],
                              env=settings, check=True, text=True, capture_output=True, timeout=60)
        state,log,opt_in=json.loads(result.stdout.strip().splitlines()[-1])
        assert state==expected and opt_in==paired
        assert log==["emlis_cloud_take_effect"]+(["emlis_cloud_notify"] if expected=="queued" else [])


if __name__=="__main__":
    state,log=exercise()
    print(json.dumps([state,log,os.getenv("EMLIS_FREE_INITIAL_PAIR_OPT_IN")=="true"]))
