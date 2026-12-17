import runpy
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
M = runpy.run_path(str(HERE / "offline.py"))
T = runpy.run_path(str(HERE / "test_create.py"))
P, PROJECT, NUMBER, IMAGES = M["P"], T["ID"], T["NUM"], T["IMAGES"]


class Private(unittest.TestCase):
    def test_install_and_resume_only_no_external_data(self):
        cloud = T["Cloud"]()
        config = M["config"](PROJECT, NUMBER)
        specs = M["plan"](PROJECT, NUMBER, IMAGES)
        for role, spec in specs.items():
            task = spec["template"]
            task = task.get("template", task)
            self.assertFalse(task.get("volumes"))
            container, = task["containers"]
            env = {x["name"]: x["value"] for x in container["env"]}
            self.assertEqual(env["SUPABASE_SERVICE_ROLE_KEY"], "offline-no-key")
            self.assertTrue(all(not v.startswith("https:") or v.endswith(".invalid") for v in env.values()))
            if role in ("api", "worker"):
                self.assertEqual(env["COCOLON_EMLIS_THREAD_MODE"], "read_only")
            if role == "api":
                self.assertEqual(spec["ingress"], "INGRESS_TRAFFIC_INTERNAL_ONLY")
                self.assertFalse(spec["invokerIamDisabled"])
            if role == "worker":
                self.assertEqual(spec["scaling"]["manualInstanceCount"], 0)
        for n in (4, 0):
            self.assertEqual(P["provision"](config, specs, cloud.query), n)
        self.assertFalse(any(url.startswith(P["SM"]) or ":run" in url for url, _ in cloud.calls))
        api = next(v for k, v in cloud.existing.items() if k.endswith("/emlis-api"))
        api["ingress"] = "INGRESS_TRAFFIC_ALL"
        with self.assertRaisesRegex(SystemExit, "api-boundary"):
            P["provision"](config, specs, cloud.query)

    def test_fail_closed(self):
        for project, images in ((PROJECT, {}), ("wrong", IMAGES), (PROJECT, dict(IMAGES, api="latest"))):
            with self.assertRaises(SystemExit):
                M["plan"](project, NUMBER, images)
