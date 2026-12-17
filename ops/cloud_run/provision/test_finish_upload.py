import json
from pathlib import Path
import runpy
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
