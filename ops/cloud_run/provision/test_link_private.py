import contextlib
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
P, NUM, IMAGES = T["CONFIG"]["project"], T["CONFIG"]["number"], T["IMAGES"]
HASH = hashlib.sha256((NUM + ":" + P).encode()).hexdigest()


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
        self.enterContext(patch.dict(L["BRIDGE"]["CONFIG"], normalize=lambda x: {"api": self.billing}))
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
                         collect=lambda *_: b"fictional", transfer=transfer))
        self.answer = self.enterContext(patch("builtins.input",return_value="yes"))
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def apply(self, allowed=HASH):
        L["run"](IMAGES,allowed,"https://example.invalid","endpoint","https://api.emlis.app")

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
