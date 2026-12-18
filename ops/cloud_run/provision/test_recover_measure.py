"""Synthetic admin responses. Never connects to Render, Google or a model."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import runpy
from urllib.error import HTTPError
from unittest.mock import patch
import unittest

HERE=Path(__file__).resolve().parent
r=runpy.run_path(str(HERE/"recover_measure.py"))
t=runpy.run_path(str(HERE/"test_measure_tokyo.py"))
STAMP,URL,C,NAME=[t[k] for k in ("STAMP","URL","C","NAME")]
NOW=datetime(2026,12,17,12,tzinfo=timezone.utc)
BEFORE="2026-12-17T09:10:11Z"
RECENT="2026-12-17T11:49:32Z"


class Recovery(unittest.TestCase):
    def setUp(self):
        self.repos=[dict(name="projects/example/repositories/"+NAME,createTime=BEFORE)]
        self.doc=dict(deepcopy(t["SPEC"]),name=URL.removeprefix(r["M"]["RUN"]),uid="abc",etag="safe",
                      terminalCondition={"state":"CONDITION_SUCCEEDED"},createTime=BEFORE,executionCount=1)
        self.runs=[{"completionTime":BEFORE}]
        self.deleted=[]
        self.log=[]
        def remove(p,s):
            self.assertEqual((p,s),(C["project"],STAMP))
            self.deleted.append("repository")
            self.repos=[]
        self.enterContext(patch.dict(r["I"],_registry=lambda *_:self.repos,_owned=lambda *_:True,cleanup=remove))
        self.enterContext(patch("sys.stdin.isatty",return_value=True))
        self.answer=self.enterContext(patch("builtins.input",return_value="yes"))

    def query(self,url,body=None,method=None):
        if url==r["M"]["LOGS"]:
            self.assertEqual(method,"POST")
            self.assertIn("textPayload",body["filter"])
            return {"entries":self.log}
        if "?pageSize=100" in url:
            return {"jobs":[self.doc] if self.doc else []}
        if url==URL+"/executions?pageSize=2":
            return {"executions":self.runs}
        if method=="DELETE":
            self.assertEqual(url,URL+"?etag=safe")
            self.deleted.append("job")
            self.doc=None
            return {"done":True}
        self.assertEqual(url,URL)
        if not self.doc:
            raise HTTPError(URL,404,"missing",{},None)
        return deepcopy(self.doc)

    def remove(self):
        r["retire"](self.query,C,STAMP,NOW)

    def test_stale_only(self):
        self.remove()
        self.assertEqual(self.deleted,["job","repository"])

    def test_stopped_five_case_job_is_also_recoverable(self):
        unit = self.doc["template"]["template"]["containers"][0]
        unit["args"] = ["--live", "--cmee", "--extra"]
        self.assertRaises(SystemExit, self.remove)
        self.assertFalse(self.deleted)
        self.answer.assert_not_called()
        unit["args"] = ["--live", "--cmee"]
        self.remove()
        self.assertEqual(self.deleted, ["job", "repository"])

    def test_storage_only(self):
        self.doc=None
        self.remove()
        self.assertEqual(self.deleted,["repository"])

    def test_refuse_active_and_recent(self):
        for run in ({},{"completionTime":RECENT},{"runningCount":1,"completionTime":BEFORE}):
            self.runs=[run]
            self.assertRaises(SystemExit,self.remove)
        self.assertFalse(self.deleted)
        self.answer.assert_not_called()

    def test_bad_source(self):
        self.doc["template"]["template"]["containers"][0]["image"]="unknown"
        self.assertRaisesRegex(SystemExit,"job-source",self.remove)
        self.assertFalse(self.deleted)

    def test_conflict(self):
        def change(*_):
            self.doc["etag"]="other"
            return "yes"
        self.answer.side_effect=change
        self.assertRaisesRegex(SystemExit,"concurrent-change",self.remove)
        self.assertFalse(self.deleted)

    def test_cancel(self):
        self.answer.return_value="no"
        self.assertRaisesRegex(SystemExit,"cancelled",self.remove)
        self.assertFalse(self.deleted)

    def test_allowlisted_output(self):
        self.log=[{"resource":{"labels":{"job_name":NAME,"location":"asia-northeast1"}},
                   "textPayload":r["M"]["MARKER"]+json.dumps(dict(t["report"](),more="sensitive"))}]
        out=r["reports"](self.query,C,NOW)[STAMP]
        self.assertTrue(out.startswith("Emlis-9B-LOG "))
        self.assertNotIn("sensitive",out)
        self.log*=2
        self.assertRaises(SystemExit,r["reports"],self.query,C,NOW)
        self.assertFalse(self.deleted)
