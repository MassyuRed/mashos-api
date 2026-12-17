import base64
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
TOKYO = L["PLAY"]["tokyo"](T["CONFIG"])
PROJECT = "fixture-play"
HASH = hashlib.sha256((NUM + ":" + P).encode()).hexdigest()
MEASURED = ["EMLIS_NATURAL_REPLY_" + suffix for suffix in ("ENDPOINT", "MODEL", "API_KEY")]
PILOT = ["00000000-0000-4000-8000-00000000000" + str(i) for i in range(1, 4)]


def vapid_key(scalar):
    return base64.urlsafe_b64encode(scalar.to_bytes(32, "big")).rstrip(b"=").decode("ascii")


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
                            MYMODEL_CORS_ORIGINS="https://example.invalid",
                            COCOLON_IAP_APPLE_APP_ID="12345", COCOLON_IAP_APPLE_TRY_SANDBOX="true",
                            COCOLON_IAP_GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL="publisher@example.invalid",
                            COCOLON_IAP_PUBLIC_API_BASE_URL=TOKYO,
                            COCOLON_IAP_GOOGLE_PUBSUB_AUDIENCE=TOKYO + L["PLAY"]["PATH"])
        old = L["PLAY"]["RENDER"] + L["PLAY"]["PATH"]
        self.source = dict(pushConfig=dict(pushEndpoint=old, oidcToken=dict(
            serviceAccountEmail="publisher@example.invalid", audience=old)))
        self.play = unittest.mock.Mock(return_value=self.source)
        self.stripe = unittest.mock.Mock()
        self.enterContext(patch.dict(L["PLAY"], subscription=self.play))
        self.enterContext(patch.dict(L["BILLING"], verify=self.stripe))
        self.settings = F["sample"]()
        self.settings["api"].update(self.billing)
        for role in ("api", "worker", "push"):
            self.settings[role]["FCM_PUSH_ENABLED"] = "true"
            if role != "push":
                self.settings[role].update(EMLIS_WEB_PUSH_ENABLED="true",
                    EMLIS_WEB_PUSH_VAPID_PRIVATE_KEY=vapid_key(1),
                    EMLIS_WEB_PUSH_VAPID_SUBJECT="mailto:alerts@example.invalid",
                    EMLIS_WEB_PUSH_ALLOWED_USER_IDS=",".join(PILOT[:2]))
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
        def collect(_, overrides):
            data = deepcopy(self.settings)
            data["api"].update(overrides)
            return json.dumps(data).encode()
        self.enterContext(patch.dict(L["BRIDGE"], render=lambda: None, collect=collect, transfer=transfer))
        self.answer = self.enterContext(patch("builtins.input",return_value="yes"))
        self.out = self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def apply(self, allowed=HASH):
        L["run"](IMAGES, allowed, "https://example.invalid", "endpoint", TOKYO, play_project=PROJECT)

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

    def test_measured_bytes_are_not_enough_if_version_identity_is_wrong(self):
        self.seed([("worker", MEASURED[0])])
        row, = self.manager.rows.values()
        row["stored"]["name"] = row["meta"]["name"] + "/versions/2"
        with self.assertRaisesRegex(SystemExit, "unexpected-version"):
            self.apply()
        self.check_no_changes()

    def test_absent_version_identity_blocks_all_writes(self):
        self.seed([("worker", MEASURED[0])])
        row, = self.manager.rows.values()
        del row["stored"]["name"]
        with self.assertRaisesRegex(SystemExit, "unexpected-version"):
            self.apply()
        self.check_no_changes()

    def test_api_route_drift_despite_unchanged_measured_worker(self):
        self.seed([("worker", key) for key in MEASURED])
        for key in (*MEASURED[:2], "COCOLON_ANALYSIS_MODEL_SOURCE",
                    "COCOLON_ANALYSIS_MODEL", "COCOLON_ANALYSIS_MODEL_ENDPOINT"):
            with self.subTest(key=key), patch.dict(self.billing, {key: "changed-api"}):
                with self.assertRaisesRegex(SystemExit, "model-route"):
                    self.apply()
                self.check_no_changes()

    def test_per_role_credentials_and_reordered_pilot_remain_distinct(self):
        self.seed([("worker", key) for key in MEASURED])
        self.billing.update(EMLIS_NATURAL_REPLY_API_KEY="api-only-key",
                            COCOLON_ANALYSIS_MODEL_API_KEY="api-analysis-key",
                            EMLIS_WEB_PUSH_ALLOWED_USER_IDS=PILOT[1] + ", " + PILOT[0])
        self.settings["push"]["FCM_SERVICE_ACCOUNT_FILE"] = dict(
            F["ACCOUNT"], client_email="other@example.iam.gserviceaccount.com")
        self.apply()
        self.assertEqual(self.times, 1)
        self.assertNotIn("api-only-key", self.out.getvalue())

    def test_different_delivery_destination_or_pilot_stops_all_writes(self):
        for role in ("worker", "push", "api"):
            account = dict(F["ACCOUNT"], project_id="unrelated")
            with self.subTest(role=role), patch.dict(self.settings[role], FCM_SERVICE_ACCOUNT_FILE=account):
                with self.assertRaisesRegex(SystemExit, "fcm-project"):
                    self.apply()
                self.check_no_changes()
        for key, value in (("EMLIS_WEB_PUSH_ENABLED", "false"),
                           ("EMLIS_WEB_PUSH_VAPID_PRIVATE_KEY", "different"),
                           ("EMLIS_WEB_PUSH_ALLOWED_USER_IDS", ",".join(PILOT)),
                           ("EMLIS_WEB_PUSH_ALLOWED_USER_IDS", "invalid-user")):
            with self.subTest(key=key), patch.dict(self.settings["worker"], {key: value}):
                with self.assertRaisesRegex(SystemExit, "web-push-") as caught:
                    self.apply()
                self.check_no_changes()
                self.assertNotIn(value, str(caught.exception) + self.out.getvalue())

    def test_identical_unusable_vapid_keys_never_reach_import(self):
        # A noncanonical last character can decode to the same 32 bytes.
        for value in ("short", "+" * 43, vapid_key(1) + "=", vapid_key(1)[:-1] + "F",
                      vapid_key(0), vapid_key(L["P256_ORDER"]), vapid_key(2**256 - 1)):
            with (patch.dict(self.settings["api"], EMLIS_WEB_PUSH_VAPID_PRIVATE_KEY=value),
                  patch.dict(self.settings["worker"], EMLIS_WEB_PUSH_VAPID_PRIVATE_KEY=value)):
                with self.assertRaisesRegex(SystemExit, "web-push-key") as stopped:
                    self.apply()
                self.check_no_changes()
                self.assertNotIn(value, str(stopped.exception) + self.out.getvalue())

    def test_vapid_contact_must_work_for_each_enabled_role(self):
        for role in ("api", "worker"):
            for value in ("user@example.invalid", "https://example.invalid/path", "mailto:bad@localhost"):
                with self.subTest(role=role), patch.dict(self.settings[role], EMLIS_WEB_PUSH_VAPID_SUBJECT=value):
                    with self.assertRaisesRegex(SystemExit, "web-push-subject") as stopped:
                        self.apply()
                    self.check_no_changes()
                    self.assertNotIn(value, str(stopped.exception) + self.out.getvalue())

    def test_vapid_boundary_and_role_specific_contacts(self):
        for role in ("api", "worker"):
            self.settings[role]["EMLIS_WEB_PUSH_VAPID_PRIVATE_KEY"] = vapid_key(L["P256_ORDER"] - 1)
        self.settings["worker"]["EMLIS_WEB_PUSH_VAPID_SUBJECT"] = "https://example.invalid"
        self.apply()
        self.assertEqual(self.times, 1)

    def test_disabled_web_push_stays_disabled_without_usable_keys(self):
        for role in ("api", "worker"):
            self.settings[role].update(EMLIS_WEB_PUSH_ENABLED="false",
                                       EMLIS_WEB_PUSH_VAPID_PRIVATE_KEY="disabled",
                                       EMLIS_WEB_PUSH_VAPID_SUBJECT="disabled")
        self.apply()
        self.assertEqual(self.times, 1)

    def test_preserved_audience_and_source_urls_cannot_retain_render(self):
        for role, key, url in (
                ("api", L["BRIDGE"]["AUDIENCE"], "https://old.onrender%2Ecom/notify"),
                ("worker", "EMLIS_WEB_PUSH_VAPID_SUBJECT", "https://old.onrender。com"),
                ("api", "COCOLON_ANALYSIS_MODEL_ENDPOINT", "https://old.OnRender.Com"),
                ("api", "EMLIS_STRIPE_WEB_ORIGIN", "https://old.onrender.com"),
                ("daily", "SUPABASE_URL", "https://old.onrender.com")):
            with self.subTest(key=key), patch.dict(self.settings[role], {key: url}):
                with self.assertRaises(SystemExit) as caught:
                    L["run"](IMAGES, HASH, "https://example.invalid", "keep", TOKYO, play_project=PROJECT)
                self.check_no_changes()
                self.assertNotIn(url, str(caught.exception) + self.out.getvalue())

    def test_mismatched_override_stops_before_any_secret_read(self):
        for key in ("API", "CORS", "AUDIENCE"):
            with self.subTest(key=key), patch.dict(self.billing, {L["BRIDGE"][key]: "https://stale.invalid"}):
                with patch.dict(L["BRIDGE"], collect=lambda *_: json.dumps(self.settings).encode()):
                    with self.assertRaisesRegex(SystemExit, "destination-mismatch"):
                        self.apply()
                self.assertFalse(self.reads)
                self.check_no_changes()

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
                        {"stored": dict(row["stored"], payload={"data": "Y2hhbmdlZA=="})}):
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

    def install_with_drop(self, suffix, after=35):
        self.seed([("worker", key) for key in MEASURED])
        self.pending = self.root / ".emlis-production" / "pending-import"
        def send(path, body=None, optional=False):
            result = self.manager(path, body, optional)
            if body and suffix in path and len(self.manager.rows) == after:
                raise ConnectionError("received remotely but lost reply")
            return result

        def transfer(args, payload):
            self.assertGreaterEqual(args.link_lock, 0)
            importer = L["BRIDGE"]["CONFIG"]
            refs = importer["import_all"](send, P, NUM, importer["normalize"](payload),
                                          importer["Pending"](self.pending.parent))
            data = json.dumps(dict(project=P, number=NUM, secrets=refs)).encode()
            importer["write_private"](args.out, data)

        self.enterContext(patch.dict(L["BRIDGE"], transfer=transfer))
        with self.assertRaises(ConnectionError):
            self.apply()
        self.assertFalse(self.cloud.patches)
        self.assertEqual(self.pending.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(F["SENTINEL"], self.pending.read_text())
        self.item = self.pending.read_text().split()[0]
        self.row = self.manager.rows[self.item]
        self.assertEqual(self.row["meta"]["annotations"]["emlis-import"], self.pending.read_text().split()[1])
        # Disarm the simulated connection failure on resume.
        after = -1

    def check_recovered(self):
        self.apply()
        self.assertFalse(self.pending.exists())
        self.assertEqual(len(self.manager.rows), 91)
        for op in ("?secretId=", ":addVersion", ":setIamPolicy"):
            self.assertEqual(sum(op in path for path in self.manager.writes), 88)
        self.assertTrue(all(len(row["versions"]) == 1 for row in self.manager.rows.values()))
        self.assertEqual(len(self.cloud.patches), 4)
        self.assertNotIn(F["SENTINEL"], self.out.getvalue())
        self.manager.writes.clear()
        self.apply()
        self.assertFalse(self.manager.writes)
        self.assertEqual(len(self.cloud.patches), 4)

    def test_disconnect_after_create(self):
        self.install_with_drop("?secretId=", 4)
        self.check_recovered()

    def test_disconnect_after_version(self):
        self.install_with_drop(":addVersion")
        self.check_recovered()

    def test_disconnect_after_last_grant(self):
        self.install_with_drop(":setIamPolicy", 91)
        self.check_recovered()

    def test_pending_rejects_unrelated_objects_or_unlisted_version(self):
        self.install_with_drop(":addVersion")
        self.manager.writes.clear()
        for changes, error in [
            (dict(meta=dict(self.row["meta"], annotations={})), "pending-identity"),
            (dict(stored=dict(self.row["stored"], payload={"data":"YQ=="})), "value-mismatch"),
            (dict(policy={"bindings":[{"members":["allUsers"]}]}), "unexpected-access"),
        ]:
            with patch.dict(self.row, changes), self.assertRaisesRegex(SystemExit, error):
                self.apply()
        original = self.manager
        def delayed(path, *args, **kwargs):
            if path.startswith("/" + self.item + "/versions?"):
                return {}
            return original(path, *args, **kwargs)
        with patch.object(self, "manager", delayed), self.assertRaisesRegex(SystemExit, "version-not-listed"):
            self.apply()
        self.assertFalse(original.writes or self.cloud.patches)
        self.pending.unlink()
        with self.assertRaisesRegex(SystemExit, "secret-incomplete"):
            self.apply()
        self.assertFalse(original.writes or self.cloud.patches)

    def test_parallel_install_does_not_start_a_second_transfer(self):
        original = L["BRIDGE"]["collect"]
        def parallel(*args):
            with self.assertRaisesRegex(SystemExit, "link-running"):
                self.apply()
            return original(*args)
        with patch.dict(L["BRIDGE"], collect=parallel):
            self.apply()
        self.assertEqual(self.times, 1)

    def test_destination_drift_rejected_even_when_complete(self):
        self.apply()
        self.reads.clear()
        self.answer.reset_mock()
        origin, api = "https://example.invalid", TOKYO
        with patch.dict(L["LINK"], attach=unittest.mock.Mock(wraps=L["LINK"]["attach"])):
            for cors, mode, destination in (
                    (origin + ",https://other.invalid", "endpoint", api),
                    (origin, "origin", api), (origin, "keep", api),
                    (origin, "endpoint", "https://api.emlis.app")):
                with self.subTest(cors=cors, mode=mode, api=destination):
                    with self.assertRaisesRegex(SystemExit, "destination-mismatch"):
                        L["run"](IMAGES, HASH, cors, mode, destination, play_project=PROJECT)
            L["LINK"]["attach"].assert_not_called()
        self.assertEqual(self.times, 1)
        self.assertFalse(self.reads or self.answer.called)

    def test_partial_attachment_resumes_only_the_original_keep_request(self):
        self.billing["EMLIS_STRIPE_WEBHOOK_SECRET"] = "whsec_private-pilot-id"
        args = IMAGES, HASH, "https://example.invalid", "keep", TOKYO
        self.cloud.reject_patch = "worker"
        with self.assertRaises(SystemExit):
            L["run"](*args, play_project=PROJECT)
        self.assertEqual(self.cloud.patches, ["push", "daily", "worker"])
        self.cloud.patches.clear()
        self.reads.clear()
        self.cloud.reject_patch = None
        with patch.dict(L["BRIDGE"], render=lambda: self.fail("unexpected login")):
            with self.assertRaisesRegex(SystemExit, "destination-mismatch"):
                self.apply()
            self.assertFalse(self.cloud.patches)
            L["run"](*args, play_project=PROJECT)
            self.assertEqual(self.cloud.patches, ["worker", "api"])
            L["run"](*args, play_project=PROJECT)
        self.assertEqual(self.times, 1)
        self.assertFalse(self.reads)
        self.assertNotIn("private-pilot-id", self.out.getvalue())
        for file in (self.root / ".emlis-production").iterdir():
            self.assertNotIn("private-pilot-id", file.read_text())

    def test_private_binding_and_version_one_references_required(self):
        self.apply()
        self.reads.clear()
        folder = self.root / ".emlis-production"
        pin, refs = folder / "destinations.sha256", folder / "refs.json"
        self.assertEqual(pin.stat().st_mode & 0o777, 0o600)
        self.assertRegex(pin.read_text(), "^[a-f0-9]{64}$")
        with patch.dict(L["LINK"], attach=lambda *a, **k: self.fail("unexpected attach")):
            original = refs.read_bytes()
            for field, value in (("secret", "other-setting"), ("version", "latest")):
                data = json.loads(original)
                data["secrets"]["api"][L["BRIDGE"]["API"]][field] = value
                refs.write_text(json.dumps(data))
                with self.assertRaisesRegex(SystemExit, "api-secret-reference"):
                    self.apply()
            refs.write_bytes(original)
            pin.chmod(0o644)
            with self.assertRaisesRegex(SystemExit, "destination-binding"):
                self.apply()
            pin.chmod(0o600)
            pin.write_text("missing")
            with self.assertRaisesRegex(SystemExit, "destination-mismatch"):
                self.apply()
            pin.unlink()
            with self.assertRaisesRegex(SystemExit, "destination-binding"):
                self.apply()
            pin.symlink_to(refs)
            with self.assertRaisesRegex(SystemExit, "destination-binding"):
                self.apply()
        self.assertFalse(self.reads)
        self.assertEqual(self.times, 1)

    def test_wrong_sender_never_creates_version_one(self):
        for email in ("changed@example.invalid", "publisher@example.invalid "):
            with patch.dict(self.billing, {L["PLAY"]["SENDER"]: email}):
                with self.assertRaisesRegex(SystemExit, "play-source-sender"):
                    self.apply()
            self.check_no_changes()
        self.stripe.assert_not_called()

    def test_wrong_play_destination_blocks_login(self):
        self.play.return_value = L["PLAY"]["routed"](self.source, TOKYO)
        with self.assertRaisesRegex(SystemExit, "play-source"):
            self.apply()
        self.answer.assert_not_called()
        self.check_no_changes()

    def test_drift_during_copy_or_incorrect_signature_blocks_import(self):
        self.play.side_effect = [self.source, dict(self.source, topic="changed")]
        with self.assertRaisesRegex(SystemExit, "play-source-changed"):
            self.apply()
        self.check_no_changes()
        self.play.side_effect = None
        self.stripe.side_effect = SystemExit("Emlis-STOP billing-response")
        with self.assertRaisesRegex(SystemExit, "billing-response"):
            self.apply()
        self.check_no_changes()
        self.assertFalse((self.root / ".emlis-production/destinations.sha256").exists())

    def test_closed_then_resume(self):
        self.apply()
        self.apply()
        self.assertEqual(self.times, 1)
        self.assertEqual(len(self.cloud.patches), 4)
        self.assertEqual(self.play.call_count, 2)
        self.stripe.assert_called_once_with(L["BILLING"]["RENDER"], "whsec_fake")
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

    def test_invalid_billing_inputs_block_transfer_before_any_secret_access(self):
        cases = [("EMLIS_STRIPE_PLUS_PRICE_ID", "price_"),
                 ("EMLIS_STRIPE_PREMIUM_PRICE_ID", "price_premium "),
                 ("EMLIS_STRIPE_PREMIUM_PRICE_ID", "price_" + "a" * 151),
                 ("EMLIS_STRIPE_PORTAL_CONFIGURATION_ID", "bpc_invalid!"),
                 ("EMLIS_STRIPE_SECRET_KEY", "rk_live_"),
                 ("EMLIS_STRIPE_WEBHOOK_SECRET", "whsec_fake\n"),
                 ("COCOLON_IAP_APPLE_APP_ID", "0"),
                 ("COCOLON_IAP_APPLE_APP_ID", "invalid.bundle.id"),
                 ("COCOLON_IAP_GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL", "not-an-email")]
        for key, value in cases:
            with self.subTest(setting=key), patch.dict(self.billing, {key: value}):
                with self.assertRaisesRegex(SystemExit, "stripe-|apple-app-id|google-push-sender"):
                    self.apply()
                self.assertFalse(self.reads)
                self.check_no_changes()

    def test_apple_sandbox_preserves_review_checkout_and_signed_notifications(self):
        for value in ("false", "0", "no", "off", "y", "invalid"):
            with self.subTest(value=value), patch.dict(self.billing, COCOLON_IAP_APPLE_TRY_SANDBOX=value):
                with self.assertRaisesRegex(SystemExit, "apple-sandbox"):
                    self.apply()
                self.assertFalse(self.reads)
                self.check_no_changes()
        for value in ("true", "1", " YES ", "on"):
            with self.subTest(value=value), patch.dict(self.billing, COCOLON_IAP_APPLE_TRY_SANDBOX=value):
                L["verify_billing"](self.settings)
                self.assertEqual(self.billing["COCOLON_IAP_APPLE_TRY_SANDBOX"], value)

    def test_live_billing_must_survive_switch(self):
        for key, value in [("EMLIS_STRIPE_ENABLED","false"), ("EMLIS_STRIPE_MODE","test"),
                           ("EMLIS_STRIPE_ACCOUNT_DELETE_GUARD","false"), ("EMLIS_STRIPE_SECRET_KEY","sk_test_fake"),
                           ("EMLIS_STRIPE_PREMIUM_PRICE_ID","price_a"), ("EMLIS_STRIPE_WEBHOOK_SECRET","wrong"),
                           ("EMLIS_STRIPE_WEB_ORIGIN","https://retired.invalid")]:
            with patch.dict(self.billing, {key:value}), self.assertRaisesRegex(SystemExit, "stripe-"):
                self.apply()
        self.assertEqual(self.times, 0)
        self.assertFalse(self.cloud.patches)
