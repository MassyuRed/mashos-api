"""Exercise normal one-role releases against the actual connection plan, with fictional keys."""
import copy
from pathlib import Path
import runpy
import unittest

HERE = Path(__file__).resolve().parent
ROLL = runpy.run_path(str(HERE / "test_rollout.py"))
FIX = runpy.run_path(str(HERE.parent / "provision/test_activate.py"))
ACT = FIX["A"]
ROLES = ROLL["ROLES"]


class BoundRelease(unittest.TestCase):
    def exercise(self, role, active):
        # All 4 specs from the owner procedure. Neither provision nor run any jobs.
        docs = FIX["Cloud"]().docs
        project = FIX["CONFIG"]["project"]
        for service in ("api", "worker"):
            if active:
                docs[service] = ACT["mode"](service, docs[service], True, 8)
        self.assertEqual({k:len(v) for k,v in FIX["CONFIG"]["secrets"].items()},
                         dict(api=61, worker=24, push=4, daily=2))
        unit = ACT["R"]["unit"](role, docs[role])
        refs = [env["valueSource"]["secretKeyRef"] for env in unit["containers"][0]["env"]
                if "valueSource" in env]
        refs += [{"secret": volume["secret"]["secret"], "version": item["version"]}
                 for volume in unit.get("volumes", []) for item in volume["secret"]["items"]]
        self.assertCountEqual(refs, list(FIX["CONFIG"]["secrets"][role].values()))
        cloud = ROLL["FakeCloud"](role)
        cloud.project = project
        cloud.doc = docs[role]
        original = copy.deepcopy(docs)
        previous = FIX["IMAGES"][role]
        candidate = ROLL["NEW"]
        for before, after in [(previous, candidate), (candidate, previous)]:
            self.assertEqual(ROLL["switch"](cloud, role, before, after), after)
            expected = copy.deepcopy(original)
            unit = ACT["R"]["unit"](role, expected[role])
            unit["containers"][0]["image"] = ROLL["image_base"](project, role) + "@" + after
            expected[role]["etag"] = cloud.doc["etag"]
            self.assertEqual(docs, expected)
        self.assertEqual(cloud.waited, role == "worker" and active)
        steps = (["scaling", "template.containers", "scaling"] if active and role == "worker"
                 else ["template.containers"] if role in ("api", "worker") else [""])
        self.assertEqual(cloud.written, steps * 2)

    def test_closed(self):
        for role in ROLES:
            with self.subTest(role=role):
                self.exercise(role, False)

    def test_with_one_worker_and_eight_initial_requests(self):
        for role in ROLES:
            with self.subTest(role=role):
                self.exercise(role, True)
