import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

d=Path(__file__).resolve().parent
f=runpy.run_path(str(d/"finish_upload.py"))


class Scope(unittest.TestCase):
    def test_pin(self):
        self.assertEqual(f["PIN"],json.loads((d/"first.json").read_text())["target_hash"])
        self.assertRegex(f["PIN"],"^[a-f0-9]{64}$")

    def test_target(self):
        project,number="example","123456"
        profile=dict(projectId=project,projectNumber=number,lifecycleState="ACTIVE",labels={"emlis-managed":"production-v1"})
        rows=[profile]
        with patch.dict(f["target"].__globals__,PIN=f["sha"](number+":"+project),gcloud=lambda *args:json.dumps(rows)):
            self.assertEqual(f["target"](),(project,number))
            rows.append(profile)
            self.assertRaises(SystemExit,f["target"])
            rows[:]=[dict(profile,projectNumber="other")]
            self.assertRaises(SystemExit,f["target"])

    def test_cleanup_scope(self):
        name="m"+"a"*14
        root="projects/test/locations/asia-northeast1/repositories/emlis-measure-"+name
        for mode in ("missing","ok","foreign","job","other"):
            writes=[]
            def query(url,method="GET",optional=False):
                if method=="DELETE":
                    self.assertEqual(url,f["AR"]+root)
                    writes.append(url)
                    return {"done":True}
                if "jobs?" in url:
                    return {"jobs":[{"name":"emlis-daily"},{"name":"emlis-push"}]}
                if "/jobs/" in url:
                    return {} if mode=="job" else None
                if "versions/" in url:
                    self.assertNotIn(":access",url)
                    return None
                if "packages?" in url:
                    return {"packages":[{"name":root+"/packages/"+("other" if mode=="other" else "trial")}]}
                if writes or mode=="missing":
                    return None
                return dict(name=root,description=f['MARK'],format='DOCKER',
                            labels={'emlis-measure':name if mode!="foreign" else "foreign"},createTime='fake')
            with patch.dict(f["finish"].__globals__,TRIAL=f["sha"](name)):
                if mode in ("job","foreign","other"):
                    self.assertRaises(SystemExit,f["finish"],query,"test","111111",name)
                else:
                    self.assertEqual(f["finish"](query,"test","111111",name),
                                     "Emlis-CLEAN storage=0 job=0 settings=0/3")
                self.assertEqual(len(writes),int(mode=="ok"))


class CurrentTrial(unittest.TestCase):
    def setUp(self):
        self.stamp="m"+"b"*14
        self.project,self.number="example","111111"
        self.root="projects/example/locations/asia-northeast1/"
        self.name="emlis-measure-"+self.stamp
        self.repo=self.root+"repositories/"+self.name
        self.job=dict(name=self.root+"jobs/"+self.name,deleteTime="2026-12-17T01:02:03Z",
                      labels={"emlis":"measure","emlis-stamp":self.stamp})
        self.listed=[]
        self.writes=[]
        self.settings=[]
        self.stale=False
        self.missing=False
        self.confirmed=False
        self.enterContext(patch.dict(f["finish_current"].__globals__,PIN=f["sha"](self.number+":"+self.project)))
        self.enterContext(patch("time.sleep"))

    def query(self,url,method="GET",optional=False):
        if method=="DELETE":
            self.assertEqual(url,f["AR"]+self.repo)
            self.writes.append(url)
            return {"name":self.root+"operations/op-1"}
        self.assertEqual(method,"GET")
        if url==f["AR"]+self.root+"operations/op-1":
            return {"done":True}
        if url==f["RUN"]+self.root+"jobs/"+self.name:
            self.assertTrue(optional)
            return self.job
        if url.startswith(f["RUN"]+self.root+"jobs?"):
            return {"jobs":[{"name":"emlis-daily"},{"name":"emlis-push"},*self.listed]}
        if url==f["AR"]+self.repo:
            self.assertTrue(optional)
            if self.missing or (self.writes and not self.stale):
                self.confirmed=True
                return None
            return dict(name=self.repo,description=f["MARK"],format="DOCKER",
                        labels={"emlis-measure":self.stamp},createTime="fake")
        if url.startswith(f["AR"]+self.repo+"/packages?"):
            return {"packages":[{"name":self.repo+"/packages/trial"}]}
        self.assertTrue(self.confirmed)
        self.assertTrue(optional)
        self.assertRegex(url,"^"+f["SM"]+"projects/111111/secrets/emlis-worker-emlis-natural-reply-"
                             r"(endpoint|api-key|model)/versions/1\?fields=state$")
        self.settings.append(url)
        return {"state":"DISABLED" if "api-key" in url else "ENABLED"}

    def invoke(self):
        return f["finish_current"](self.query,self.project,self.number,self.stamp)

    def test_soft_delete_by_number(self):
        self.job["name"]=self.job["name"].replace(self.project,self.number)
        self.listed=[self.job]
        self.assertEqual(self.invoke(),"Emlis-CLEAN storage=0 job=0 settings=2/3")
        self.assertEqual(len(self.writes),1)
        self.assertEqual(len(set(self.settings)),3)

    def test_missing_job_and_storage(self):
        self.job=None
        self.missing=True
        self.assertEqual(self.invoke(),"Emlis-CLEAN storage=0 job=0 settings=2/3")
        self.assertFalse(self.writes)

    def test_active_or_wrong_job(self):
        name=self.job["name"]
        for change in (dict(deleteTime=None),dict(labels={"emlis":"measure"}),
                       dict(labels={"emlis":"other","emlis-stamp":self.stamp}),
                       dict(labels={"emlis":"measure","emlis-stamp":"m"+"c"*14}),
                       dict(name=name+"x"),dict(name=name.replace(self.project,"other")),
                       dict(name=name.replace("asia-northeast1","asia-northeast2"))):
            with self.subTest(change=change),patch.dict(self.job,change):
                self.assertRaisesRegex(SystemExit,"job-present",self.invoke)
        self.listed=[dict(self.job,deleteTime=None)]
        self.assertRaisesRegex(SystemExit,"jobs",self.invoke)
        self.assertFalse(self.writes)

    def test_requires_confirmed_absence(self):
        self.stale=True
        self.assertRaisesRegex(SystemExit,"storage-remains",self.invoke)
        self.assertEqual(len(self.writes),1)
        self.assertFalse(self.settings)

    def test_current_is_not_a_cli_target(self):
        with patch.object(sys,"argv",["finish_upload.py",self.stamp]),patch("subprocess.run") as run:
            self.assertRaisesRegex(SystemExit,"trial",runpy.run_path,str(d/"finish_upload.py"),run_name="__main__")
            run.assert_not_called()
        self.assertRaisesRegex(SystemExit,"trial",f["finish"],self.query,self.project,self.number,self.stamp)
        self.assertRaisesRegex(SystemExit,"target",f["finish_current"],self.query,"other",self.number,self.stamp)
        self.assertRaisesRegex(SystemExit,"trial",f["finish_current"],self.query,self.project,self.number,"../x")
        self.assertFalse(self.writes)
