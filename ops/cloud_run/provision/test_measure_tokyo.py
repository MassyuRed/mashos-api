"""No Google or Render credentials. Only synthetic Cloud Run and log responses."""
import io
import json
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

m = runpy.run_path(str(Path(__file__).with_name("measure_tokyo.py")))
C = {"project":"emlis-prod-" + "a"*16, "number":"111111111111"}
STAMP = "m" + "a"*14
NAME = "emlis-measure-" + STAMP
URL = m["location"](C) + "/" + NAME
IMAGE = m["I"]["HOST"] + "/" + C["project"] + "/" + NAME + "/trial@sha256:" + "e"*64
SPEC = m["job"](C, STAMP, IMAGE, m["NAMES"])


def report():
    rows = []
    for n in (1,10,100):
        row = dict.fromkeys(("users","saved","calls","completed","reread"), n)
        row.update(peak=min(n, 20), within_20s=n)
        row.update({k+"_ms": dict(min=101,p50=204,p95=305,max=406)
                    for k in ("save","queue","provider","reply","visible")})
        rows.append(row)
    return dict(ok=True,rows=rows)


class Trial(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("time.sleep"))
        self.events = []
        self.doc = None
        self.response = report()
        self.drift = self.failure = self.lost = False

    def cloud(self, url, body=None, method=None):
        if url == m["location"](C) + "?jobId=" + NAME:
            self.assertEqual(method, "POST")
            self.assertEqual(body, SPEC)
            self.events.append("create")
            self.doc = dict(deepcopy(body),uid="fake",name=URL.removeprefix(m["RUN"]),etag="a/b+",
                            terminalCondition=dict(state="CONDITION_SUCCEEDED"))
            if self.drift:
                self.doc["template"]["template"]["maxRetries"] = 1
            if self.lost:
                raise TimeoutError()
            return {"done":True}
        if "?pageSize=" in url:
            return dict(jobs=[{"name":n} for n in ["emlis-daily","emlis-push",NAME]])
        if url == URL:
            if not self.doc:
                raise HTTPError(URL,404,"missing",{},None)
            return self.doc
        if url == URL + ":run":
            self.assertEqual(method, "POST")
            self.assertEqual(body, {"etag":"a/b+"})
            self.events.append("run")
            result = {"done":True}
            if self.failure:
                result["error"] = {"message":"never display this"}
            return result
        if url == m["LOGS"]:
            self.assertIn(NAME,body["filter"])
            self.events.append("report")
            return dict(entries=[dict(textPayload=m["MARKER"]+json.dumps(self.response))])
        self.assertEqual(method,"DELETE")
        self.assertEqual(url,URL+"?etag=a%2Fb%2B")
        self.events.append("delete")
        self.doc=None
        return {"done":True}

    def invoke(self, registered_only=False):
        def make(*_, before_upload,serial_first):
            self.assertEqual(serial_first,registered_only)
            self.events.append("build")
            before_upload()
            return IMAGE
        def prepare(*_, **kwargs):
            self.assertEqual(kwargs,dict(apply=True,source=m["L"]["source"]))
            self.events.append("settings")
            if getattr(self,"cancel_key",False):
                raise SystemExit("Emlis-STOP interrupted")
            return m["NAMES"]
        def finish(_,project,number,stamp):
            self.assertEqual((project,number,stamp),(C["project"],C["number"],STAMP))
            self.events.append("cleanup")
            return "Emlis-CLEAN storage=0 job=0 settings=3/3"
        with patch.dict(m["I"], build=make), patch.dict(m["F"],session=lambda p: None,finish_current=finish), \
             patch.dict(m["S"], prepare=prepare), patch("builtins.input",return_value="yes"), \
             patch.dict(m["perform"].__globals__, closed=lambda *_: None,registered=lambda *_:m["NAMES"]), \
             patch("sys.stdin.isatty",return_value=True), redirect_stdout(io.StringIO()):
            return m["perform"](C,self.cloud,STAMP,registered_only=registered_only)

    def test_no_render_reauthentication(self):
        self.cancel_key=True
        self.assertTrue(self.invoke(True).startswith("Emlis-9B-READY"))
        self.assertEqual(self.events,["build","create","run","report","delete","cleanup"])

    def test_registered_metadata_only(self):
        allowed = m["P"]["SM"]+"projects/"+C["number"]+"/secrets/"
        paths = []
        def query(url):
            self.assertTrue(url.startswith(allowed))
            self.assertNotIn(":access",url)
            paths.append(url)
            if ":getIamPolicy" in url:
                return dict(bindings=[dict(role=m["P"]["IMPORT"]["ACCESSOR"],
                    members=["serviceAccount:emlis-worker@"+C["project"]+".iam.gserviceaccount.com"])])
            if "/versions?" in url:
                return dict(versions=[dict(name=url.split("?")[0].removeprefix(m["P"]["SM"])+"/1",state=state)])
            return dict(name=url.removeprefix(m["P"]["SM"]),replication=m["P"]["IMPORT"]["REPLICA"],
                        labels=dict(emlis="production",role="worker"))
        state="ENABLED"
        self.assertEqual(m["registered"](query,C),m["NAMES"])
        self.assertEqual(len(set(paths)),9)
        state="DISABLED"
        self.assertRaisesRegex(SystemExit,"ai-version",m["registered"],query,C)

    def test_no_resources_while_waiting_for_input(self):
        self.cancel_key=True
        self.assertRaisesRegex(SystemExit,"interrupted",self.invoke)
        self.assertEqual(self.events,["settings"])

    def test_parallel_preflight(self):
        self.assertRaisesRegex(SystemExit,"inspect-existing-jobs",m["check_jobs"],self.cloud,C)

    def test_one_execution(self):
        self.assertTrue(self.invoke().startswith("Emlis-9B-READY 1=0.101/"))
        self.assertEqual(self.events,["settings","build","create","run","report","delete","cleanup"])

    def test_template(self):
        unit=SPEC["template"]["template"]
        self.assertEqual(unit["maxRetries"],0)
        self.assertEqual(unit["timeout"],"610s")
        self.assertEqual(len(unit["containers"]),1)
        env=unit["containers"][0]["env"]
        self.assertEqual({x["name"]:x["valueSource"]["secretKeyRef"] for x in env},m["NAMES"])
        self.assertFalse(any("value" in x for x in env))
        self.assertRaises(SystemExit,m["job"],C,STAMP,IMAGE.replace("trial","other"),m["NAMES"])
        self.assertRaises(SystemExit,m["job"],C,STAMP,IMAGE,{**m["NAMES"],"EXTRA":{}})

    def test_drift(self):
        self.drift=True
        self.assertRaisesRegex(SystemExit,"job-drift",self.invoke)
        self.assertNotIn("run",self.events)
        self.assertEqual(self.events[-2:],["delete","cleanup"])

    def test_unconfirmed_create(self):
        self.lost=True
        self.assertRaisesRegex(SystemExit,"STOP create",self.invoke)
        self.assertEqual(self.events,["settings","build","create","delete","cleanup"])

    def test_failed_execution(self):
        self.failure=True
        self.response=dict(ok=False,stage="provider",code=524,received=1,calls=3,extra="secret")
        self.assertEqual(self.invoke(),"Emlis-STOP trial-provider calls=3 received=1 code=524")
        self.assertEqual(self.events.count("run"),1)
        self.assertEqual(self.events[-2:],["delete","cleanup"])

    def test_partial_progress(self):
        self.failure=True
        self.response=dict(ok=False,stage="timeout",code=0,calls=4,received=2,progress=[
            dict(users=1,status="ok",calls=1,completed=1,reread=1,elapsed_ms=3001),
            dict(users=10,status="timeout",calls=3,completed=1,reread=1,elapsed_ms=240001,value="private")])
        self.assertEqual(self.invoke(),"Emlis-STOP trial-timeout calls=4 received=2 code=0 1=ok/1/1/1/3001 10=timeout/3/1/1/240001")
        self.response["progress"][-1]["reread"]=2
        self.assertRaises(SystemExit,m["summary"],self.response)

    def test_failure_origin_is_restricted(self):
        info=dict(ok=False,stage="provider",calls=12,received=11,code=503,origin="bridge")
        self.assertTrue(m["summary"](info).endswith("origin=bridge"))
        info.update(origin="other text")
        self.assertRaisesRegex(SystemExit,"provider-class",m["summary"],info)

    def test_no_false_green(self):
        self.failure=True
        self.assertRaisesRegex(SystemExit,"execution-status",self.invoke)
        self.assertEqual(self.events[-2:],["delete","cleanup"])

    def test_sanitization(self):
        for value in ("sensitive",None,-1,False,1.0,0):
            obj=report()
            obj["rows"][2]["reread"]=value
            self.assertRaises(SystemExit,m["summary"],obj)
        for value in (float("nan"),-4,"sensitive",True):
            obj=report()
            obj["rows"][1]["visible_ms"]["max"]=value
            self.assertRaises(SystemExit,m["summary"],obj)
        self.assertRaises(SystemExit,m["summary"],dict(ok=False,stage="secret"))

    def test_no_foreign_delete(self):
        doc = dict(SPEC, uid="new",etag="x",name=URL.removeprefix(m["RUN"]))
        self.assertRaises(SystemExit,m["owned"],doc,SPEC,URL,C["number"],"old")
        doc["labels"]={}
        self.assertRaises(SystemExit,m["owned"],doc,SPEC,URL,C["number"],"new")

    def test_foreign_operation(self):
        self.assertRaises(SystemExit,m["wait"],self.cloud,C,dict(name="https://invalid/operation"))
