import contextlib
from copy import deepcopy
import hashlib
import io
import json
import runpy
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
L = runpy.run_path(str(HERE / "link_private.py"))
T = runpy.run_path(str(HERE / "test_attach.py"))
F = runpy.run_path(str(HERE / "test_import_secrets.py"))
P, NUM, IMAGES = T["CONFIG"]["project"], T["CONFIG"]["number"], T["IMAGES"]
HASH = hashlib.sha256((NUM + ":" + P).encode()).hexdigest()
MEASURED = ["EMLIS_NATURAL_REPLY_" + suffix for suffix in ("ENDPOINT", "MODEL", "API_KEY")]


class Link(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.root))
        self.enterContext(patch("sys.stdin.isatty", return_value=True))
        self.enterContext(patch("resource.setrlimit"))
        self.enterContext(patch.dict(L["PROJECT"], discover=lambda: ("source",P,NUM), billing=lambda p: "same"))
        self.cloud = T["Cloud"]()
        self.enterContext(patch.dict(L["ADMIN"], connect=lambda _: self.cloud.query))
        self.billing = dict(EMLIS_STRIPE_ENABLED="true", EMLIS_STRIPE_MODE="live",
                            EMLIS_STRIPE_ACCOUNT_DELETE_GUARD="true",
                            EMLIS_STRIPE_SECRET_KEY="rk_live_fictional", EMLIS_STRIPE_WEBHOOK_SECRET="whsec_fake",
                            EMLIS_STRIPE_PORTAL_CONFIGURATION_ID="bpc_fake", EMLIS_STRIPE_PLUS_PRICE_ID="price_a",
                            EMLIS_STRIPE_PREMIUM_PRICE_ID="price_b", EMLIS_STRIPE_WEB_ORIGIN="https://example.invalid",
                            MYMODEL_CORS_ORIGINS="https://example.invalid,https://web.invalid")
        self.settings = F["sample"]()
        self.settings["api"].update(self.billing)
        self.billing = self.settings["api"]
        self.manager = F["Manager"]()
        self.enterContext(patch.dict(F["Manager"].__call__.__globals__, NUMBER=NUM))
        self.reads = []
        def read(path, body=None, optional=False):
            self.assertIsNone(body)
            self.reads.append(path)
            return self.manager(path, optional=optional)
        self.enterContext(patch.dict(L["BRIDGE"]["CONFIG"],
                                     admin_token=lambda *_: "fake", client=lambda *_: read))
        self.api = dict(ingress="INGRESS_TRAFFIC_INTERNAL_ONLY",
                        urls=[f"https://emlis-api-{NUM}.asia-northeast1.run.app"])
        self.state = "enabled"
        self.enterContext(patch.dict(L["LOGGING"], inspect=lambda *_: (self.state, [], (self.api,))))
        self.times = 0
        def transfer(args, _):
            self.times += 1
            Path(args.out).write_text(json.dumps(T["CONFIG"]))
            Path(args.out).chmod(0o600)
        self.enterContext(patch.dict(L["BRIDGE"], render=lambda: None,
                         collect=lambda *_: json.dumps(self.settings).encode(), transfer=transfer))
        self.answer = self.enterContext(patch("builtins.input",return_value="yes"))
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def apply(self, allowed=HASH):
        L["run"](IMAGES,allowed,"https://example.invalid","endpoint","https://api.emlis.app")

    def seed(self, keys):
        normalized = F["normalize"](json.dumps(self.settings))
        for role, key in keys:
            F["provision"](self.manager, P, NUM, role, key, normalized[role][key])
        self.manager.writes.clear()

    def check_no_changes(self):
        self.assertFalse(self.manager.writes or self.cloud.patches or self.times)
        self.assertFalse((self.root / ".emlis-production" / "refs.json").exists())
        self.assertNotIn(F["SENTINEL"], self.out.getvalue())

    def test_measurement_matches_or_is_absent_before_full_transfer(self):
        self.seed([("worker", key) for key in MEASURED])
        self.apply()
        self.assertEqual(self.times, 1)
        self.assertFalse(self.manager.writes)
        self.assertEqual(len([p for p in self.reads if p.endswith(":access")]), 3)
        self.assertEqual(len([p for p in self.reads if p.count("/") == 1 and ":" not in p]), 91)

    def test_each_changed_measurement_blocks_all_writes(self):
        self.seed([("worker", key) for key in MEASURED])
        for key in MEASURED:
            with self.subTest(setting=key), patch.dict(self.settings["worker"], {key: "changed-worker"}):
                with self.assertRaisesRegex(SystemExit, "value-mismatch"):
                    self.apply()
                self.check_no_changes()
                self.assertNotIn("changed-worker", self.out.getvalue())

    def test_all_normalized_existing_secrets_rechecked_before_transfer(self):
        keys = [(role, key) for role, names in F["m"]["ALLOWED"].items() for key in names]
        self.seed(keys)
        self.assertEqual(len(self.manager.rows), 91)
        self.apply()
        self.assertEqual(self.times, 1)
        self.assertCountEqual([p for p in self.reads if p.endswith(":access")],
                              ["/" + sid + "/versions/1:access" for sid in self.manager.rows])
        self.assertFalse(self.manager.writes)

    def test_conflict_in_last_setting_blocks_every_new_setting(self):
        role, key = max((r, k) for r, names in F["m"]["ALLOWED"].items() for k in names)
        self.seed([(role, key)])
        row, = self.manager.rows.values()
        for changes in ({"meta": dict(row["meta"], labels={"role": "api"})},
                        {"policy": {"bindings": [{"role": "unknown", "members": ["allUsers"]}]}},
                        {"policy": {"bindings": [], "etag": "old"}},
                        {"versions": []}, {"versions": row["versions"] * 2},
                        {"versions": [dict(row["versions"][0], state="DISABLED")]},
                        {"versions": [dict(row["versions"][0], name="unrelated")]},
                        {"stored": {"payload": {"data": "Y2hhbmdlZA=="}}}):
            with self.subTest(section=next(iter(changes))), patch.dict(row, deepcopy(changes)):
                with self.assertRaises(SystemExit):
                    self.apply()
                self.check_no_changes()

    def test_existing_inherited_worker_setting_cannot_drift(self):
        self.seed([("worker", "COCOLON_EMLIS_CONTEXT_UPDATE")])
        self.settings["api"]["COCOLON_EMLIS_CONTEXT_UPDATE"] = "false"
        with self.assertRaisesRegex(SystemExit, "value-mismatch"):
            self.apply()
        self.check_no_changes()

    def test_forbidden_secret_is_not_treated_as_absent(self):
        def denied(*args, **kwargs):
            raise SystemExit("Emlis-STOP secret-api-403")
        self.manager = denied
        with self.assertRaisesRegex(SystemExit, "secret-api-403"):
            self.apply()
        self.assertFalse(self.times or self.cloud.patches)

    def test_closed_then_resume(self):
        self.apply()
        self.apply()
        self.assertEqual(self.times, 1)
        self.assertEqual(len(self.cloud.patches), 4)
        self.assertNotIn("fictional", self.out.getvalue())
        self.assertNotIn(P, self.out.getvalue())

    def test_reject(self):
        with self.assertRaisesRegex(SystemExit, "target"):
            self.apply("0"*64)
        self.answer.return_value = "no"
        with self.assertRaisesRegex(SystemExit, "cancelled"):
            self.apply()
        self.assertFalse(self.cloud.patches)
        self.assertEqual(self.times, 0)

    def test_no_cloud_by_default(self):
        with patch.object(sys, "argv", ["link_private.py"]):
            L["main"]()
        self.assertFalse(self.cloud.patches)
        self.assertEqual(self.times, 0)

    def test_stop_before_copy_and_resume(self):
        self.state = "disabled"
        with self.assertRaisesRegex(SystemExit, "request-log-storage"):
            self.apply()
        self.assertEqual(self.times, 0)
        self.state = "enabled"
        self.apply()
        self.api["invokerIamDisabled"] = True
        with self.assertRaisesRegex(SystemExit, "private-api"):
            self.apply()
        self.assertEqual(self.times, 1)

    def test_listed_service_required(self):
        url = self.api["urls"][0]
        L["verify_route"](None, T["CONFIG"], url)
        for change in ({"urls":[]}, {"defaultUriDisabled":True}):
            with patch.dict(self.api, change), self.assertRaisesRegex(SystemExit, "tokyo-api"):
                L["verify_route"](None, T["CONFIG"], url)

    def test_live_billing_must_survive_switch(self):
        for key, value in [("EMLIS_STRIPE_ENABLED","false"), ("EMLIS_STRIPE_MODE","test"),
                           ("EMLIS_STRIPE_ACCOUNT_DELETE_GUARD","false"), ("EMLIS_STRIPE_SECRET_KEY","sk_test_fake"),
                           ("EMLIS_STRIPE_PREMIUM_PRICE_ID","price_a"), ("EMLIS_STRIPE_WEBHOOK_SECRET","wrong"),
                           ("EMLIS_STRIPE_WEB_ORIGIN","https://retired.invalid")]:
            with patch.dict(self.billing, {key:value}), self.assertRaisesRegex(SystemExit, "stripe-"):
                self.apply()
        self.assertEqual(self.times, 0)
        self.assertFalse(self.cloud.patches)
