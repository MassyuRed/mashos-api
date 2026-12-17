"""Exercise both phases against local, stateful Google CLI responses."""
import hashlib
import pathlib
import runpy
import subprocess
import unittest
from unittest.mock import patch

mod = runpy.run_path(str(pathlib.Path(__file__).with_name("bootstrap.py")))
Setup, identity = mod["Setup"], mod["identity"]
RUN, ROLES, MARK, APIS = (mod[x] for x in ("RUN", "ROLES", "MARK", "APIS"))
PROJECT, NUM, PIN = "example-emlis-prod", "10000000000", "a" * 40


def setup(**kwargs):
    return Setup(PROJECT, NUM, PIN, **kwargs)


class FakeCloud:
    def __init__(self):
        self.objects, self.policies, self.writes, self.calls = {}, {}, [], []
        self.services, self.project_number, self.billing = set(), NUM, True
        self.resources, self.providers = {}, []
        self.keys = []
        self.target = setup()

    def __call__(self, project, step, *args, optional=False):
        assert project == PROJECT
        self.calls.append(args)
        arg = lambda key: next(a[len(key) + 3:] for a in args if a.startswith("--" + key + "="))
        if step == "project":
            return {"name": MARK, "projectNumber": self.project_number,
                    "projectId": PROJECT, "lifecycleState": "ACTIVE"}
        if step == "billing":
            return {"billingEnabled": self.billing, "projectId": PROJECT}
        if step == "apis":
            return [{"config": {"name": name}} for name in self.services]
        if step == "apis-enable":
            self.writes.append(args)
            self.services.update(args[2:])
            return {}
        if step.startswith("inventory-"):
            return [{"metadata": {"name": name}} for name, kind in self.resources.items()
                    if kind == args[1]]
        if step == "keys":
            return self.keys
        if step == "providers":
            return self.providers
        if step == "provider-create":
            self.writes.append(args)
            self.providers = [{"name": self.target.pool + "/providers/github"}]
            self.objects["provider"] = {
                **self.providers[0], "state": "ACTIVE", "oidc": {"issuerUri": arg("issuer-uri")},
                "attributeCondition": arg("attribute-condition"),
                "attributeMapping": dict(v.split("=", 1) for v in arg("attribute-mapping").split(",")),
            }
            return {}
        if "get-iam-policy" in args or "add-iam-policy-binding" in args:
            write = "add-iam-policy-binding" in args
            i = args.index("add-iam-policy-binding" if write else "get-iam-policy")
            key = (*args[:i], args[i + 1])
            bindings = self.policies.setdefault(key, [])
            if write:
                self.writes.append(args)
                bindings.append({"members": [arg("member")], "role": arg("role")})
            return {"bindings": bindings}
        if step.endswith("-create"):
            name = step[:-7]
            self.writes.append(args)
            if name == "pool":
                obj = {"name": self.target.pool, "state": "ACTIVE", "displayName": arg("display-name")}
            elif name == "registry":
                obj = {"name": f"projects/{PROJECT}/locations/asia-northeast1/repositories/emlis-production",
                       "format": "DOCKER", "description": arg("description"),
                       "dockerConfig": {"immutableTags": "--immutable-tags" in args}}
            elif name in ROLES:
                obj = {"stage": arg("stage"), "includedPermissions": arg("permissions").split(",")}
            else:
                obj = {"email": self.target.email(name), "displayName": arg("display-name")}
            self.objects[name] = obj
            return {}
        if optional:
            return self.objects.get(step)
        return self.objects[step.removesuffix("-check")]


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.cloud = FakeCloud()
        context = patch.dict(Setup.read.__globals__, {"gcloud": self.cloud})
        context.start()
        self.addCleanup(context.stop)

    def prepare(self, bind=False):
        if bind:
            self.cloud.resources = dict(RUN)
        setup(apply=True, bind=bind).run()
        self.cloud.writes.clear()

    def test_prepared_stage_idempotent_no_compute_or_project_role(self):
        self.prepare()
        self.assertTrue(APIS <= self.cloud.services)
        self.assertFalse(self.cloud.policies[("projects", PROJECT)])
        self.assertEqual(self.cloud.resources, {})
        self.assertFalse(any(call[0] == "run" and call[2] != "list" for call in self.cloud.calls))
        self.assertFalse(any("secrets" in call or "print-access-token" in call for call in self.cloud.calls))
        self.assertEqual(len(self.cloud.policies[("artifacts", "repositories", "emlis-production")]), 2)
        setup().run()
        setup(apply=True).run()
        self.assertFalse(self.cloud.writes)

    def test_binding_is_per_resource(self):
        self.prepare()
        with self.assertRaisesRegex(SystemExit, "inventory"):
            setup(apply=True, bind=True).run()
        self.assertFalse(self.cloud.writes)
        self.prepare(bind=True)
        target = self.cloud.target
        self.assertEqual(self.cloud.policies[("projects", PROJECT)], [
            {"role": target.role + "EmlisReleaseOperation", "members": [target.deployer]}])
        self.assertEqual(ROLES["EmlisReleaseOperation"], ("run.operations.get",))
        for account, kind in RUN.items():
            permissions = ROLES[mod["RUN_ROLES"][kind]]
            self.assertEqual({s.rsplit(".", 1)[1] for s in permissions}, {"get", "update"})
            self.assertEqual(self.cloud.policies[("run", kind, account)], [
                {"role": target.role + mod["RUN_ROLES"][kind], "members": [target.deployer]}])
            self.assertEqual(self.cloud.policies[("iam", "service-accounts", target.email(account))], [
                {"role": "roles/iam.serviceAccountUser", "members": [target.deployer]}])
        setup(bind=True).run()
        setup(apply=True, bind=True).run()
        self.assertFalse(self.cloud.writes)

    def test_default_is_verify_only(self):
        with self.assertRaisesRegex(SystemExit, "missing-apis-enable"):
            setup().run()
        self.assertFalse(self.cloud.writes)

    def test_project_safety(self):
        for attr, value in (("project_number", "90200000"), ("billing", False),
                            ("services", {"firebase.googleapis.com"})):
            with self.subTest(attr=attr), patch.object(self.cloud, attr, value):
                with self.assertRaises(SystemExit):
                    setup(apply=True).run()
                self.assertFalse(self.cloud.writes)
        with patch.dict(Setup.__init__.__globals__, {
                "VALIDATION": hashlib.sha256(PROJECT.encode()).hexdigest()}):
            with self.assertRaisesRegex(SystemExit, "production-id"):
                setup(apply=True).run()
        self.assertFalse(self.cloud.writes)

    def test_no_unknown_servers(self):
        self.cloud.resources["other"] = "services"
        self.cloud.services.update(APIS)
        with self.assertRaisesRegex(SystemExit, "inventory"):
            setup(apply=True).run()
        self.assertFalse(self.cloud.writes)

    def test_pin_and_ownership(self):
        mapping, rule = identity(PIN)
        for key, expected in {
            "repository_id": "1110966051", "actor_id": "175191163", "repository_owner_id": "175191163",
            "environment": "emlis-production", "ref": mod["REF"], "event_name": "push",
            "runner_environment": "github-hosted", "job_workflow_sha": PIN,
            "job_workflow_ref": "MassyuRed/mashos-api/.github/workflows/emlis-publish.yml@" + PIN,
            "workflow_ref": "MassyuRed/mashos-api/.github/workflows/emlis-release.yml@" + mod["REF"],
        }.items():
            self.assertIn(f"string(assertion.{key}) == '{expected}'", rule.split(" && "))
            self.assertEqual(mapping[f"attribute.{key}"], f"string(assertion.{key})")
        self.assertNotIn("||", rule)
        self.assertLessEqual(len(rule), 4096)
        for bad in ("main", "f" * 39, "0" * 40, "' || true"):
            with self.assertRaisesRegex(SystemExit, "policy-sha"):
                identity(bad)

    def test_extra_provider_or_unknown_claims(self):
        self.prepare()
        self.cloud.providers.append({"name": "others"})
        with self.assertRaisesRegex(SystemExit, "pool-shared"):
            setup(apply=True).run()
        self.cloud.providers.pop()
        self.cloud.objects["provider"]["attributeCondition"] = "true"
        with self.assertRaisesRegex(SystemExit, "provider-mismatch"):
            setup(apply=True).run()
        self.assertFalse(self.cloud.writes)

    def test_refuse_weak_existing_roles_or_iam(self):
        self.prepare(bind=True)
        self.cloud.objects["EmlisReleaseWorker"]["includedPermissions"].append("run.workerpools.delete")
        with self.assertRaisesRegex(SystemExit, "Worker-mismatch"):
            setup(apply=True, bind=True).run()
        self.cloud.objects["EmlisReleaseWorker"]["includedPermissions"].pop()
        self.cloud.policies[("projects", PROJECT)].append(
            {"members": [self.cloud.target.deployer], "role": "roles/editor"})
        with self.assertRaisesRegex(SystemExit, "unexpected-deployer"):
            setup(apply=True, bind=True).run()
        self.assertFalse(self.cloud.writes)

    def test_no_static_key(self):
        self.prepare()
        self.cloud.keys.append({"keyType": "USER_MANAGED"})
        with self.assertRaisesRegex(SystemExit, "user-key"):
            setup(apply=True).run()
        self.assertFalse(self.cloud.writes)

    def test_gcloud_release_role_and_binding_syntax(self):
        self.cloud.resources = dict(RUN)
        setup(apply=True, bind=True).run()
        self.assertEqual(ROLES["EmlisReleaseWorker"],
                         ("run.workerpools.get", "run.workerpools.update", "run.revisions.get"))
        for call in self.cloud.writes:
            if "add-iam-policy-binding" in call:
                expected = call[:2] not in (("run", "jobs"), ("artifacts", "repositories"))
                self.assertEqual("--condition=None" in call, expected, call[:2])

    def test_gcloud_errors_masked(self):
        result = subprocess.CompletedProcess([], 1, "", "PERMISSION_DENIED private-data")
        with patch.object(subprocess, "run", return_value=result) as run:
            with self.assertRaises(SystemExit) as exc:
                mod["gcloud"](PROJECT, "iam", "projects", "describe", PROJECT)
        self.assertEqual(str(exc.exception), "Emlis-STOP iam PERMISSION_DENIED")
        self.assertIn("--project=" + PROJECT, run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
