"""No network. Real scoped Render collector, secret planner, private rejoin and four fake resources."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch, Mock

HERE = Path(__file__).resolve().parent
T = runpy.run_path(str(HERE / "test_link_private.py"))
R = runpy.run_path(str(HERE / "test_from_render.py"))
L, F = T["L"], T["F"]
C = L["BRIDGE"]["CONFIG"]
P, N, IMAGES = T["P"], T["NUM"], T["IMAGES"]


class Stage(unittest.TestCase):
    def setUp(self):
        T["Link"].setUp(self)
        self.seed = T["Link"].seed.__get__(self)
        self.seed(C["MEASURED"])
        self.private = self.root / ".emlis-production"
        self.enterContext(patch("sys.stdout.isatty", return_value=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.login = runpy.run_path(str(HERE / "link_login.py"))
        self.src = R["Source"]()
        self.src.settings = deepcopy(self.settings)
        for role, values in self.src.settings.items():
            for key in set(values) & self.login["B"]["FILES"]:
                values[key] = key.lower() + ".pem"
        pins = {r:hashlib.sha256((s["ownerId"]+":"+s["id"]).encode()).hexdigest()
                for r,s in self.src.services.items()}
        self.enterContext(patch.dict(self.login["PINS"], pins))
        self.active = False
        self.fail_logout = False
        self.drop = None

        @contextmanager
        def session(restrict):
            self.active = True
            try:
                yield restrict(self.src)
            finally:
                self.active = False
                if self.fail_logout:
                    raise SystemExit("logout-failed")

        self.enterContext(patch.dict(self.login["CLI"], owner_session=session))
        original = runpy.run_path
        self.enterContext(patch("runpy.run_path", side_effect=lambda p: self.login
                                if Path(p).name == "link_login.py" else original(p)))

        def send(path, body=None, optional=False):
            self.assertFalse(self.active)
            result = self.manager(path, body, optional)
            if self.drop and self.drop in path and body:
                self.drop = None
                raise TimeoutError
            return result

        self.enterContext(patch.dict(C, client=lambda *_: send))
        def transfer(args, payload):
            self.times += 1
            refs = C["import_all"](send, P, N, C["normalize"](payload), C["Pending"](self.private))
            C["write_private"](args.out, json.dumps(dict(project=P, number=N, secrets=refs)).encode())
        self.enterContext(patch.dict(L["BRIDGE"], transfer=transfer))

    def stage(self):
        L["run"](IMAGES, T["HASH"], "https://example.invalid", "endpoint", T["TOKYO"],
                 play_project=T["PROJECT"], stage=True, owner_login=True)

    def apply(self):
        T["Link"].apply(self)

    def assert_sealed(self):
        self.assertEqual(len(self.manager.rows), 85)
        self.assertEqual(sum(bool(row["policy"].get("bindings")) for row in self.manager.rows.values()), 3)
        self.assertFalse(self.stripe.called or self.cloud.patches or self.times or self.active)
        self.assertEqual(len(list(self.private.glob("sealed-*"))), 82)
        self.assertFalse((self.private / "refs.json").exists())
        self.assertFalse(any(p.endswith(tuple(C["DEFERRED"])) for p in self.src.calls))
        self.assertFalse(any("setIamPolicy" in p for p in self.manager.writes))
        for path in self.private.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(F["SENTINEL"], path.read_text())
        self.assertNotIn(F["SENTINEL"], self.out.getvalue())

    def test_seal_exact_scope_then_reuse_on_normal_link(self):
        for values in self.src.settings.values():
            for key in C["DEFERRED"]:
                values.pop(key, None)
        self.stage()
        self.assertIn("Emlis-STAGED 85/91 sealed=82 deferred=6", self.out.getvalue())
        self.assertEqual(len(self.manager.writes), 164)
        self.assert_sealed()
        self.manager.writes.clear()
        self.stage()
        self.assert_sealed()
        self.assertFalse(self.manager.writes)
        self.apply()
        self.assertEqual(sum(":setIamPolicy" in p for p in self.manager.writes), 88)
        self.assertEqual(sum(":addVersion" in p for p in self.manager.writes), 6)
        self.assertEqual(len(self.manager.rows), 91)
        self.assertEqual(len(self.cloud.patches), 4)
        self.assertFalse(list(self.private.glob("sealed-*")))
        self.assertTrue(all(len(v["versions"]) == 1 for v in self.manager.rows.values()))
        self.assertRaisesRegex(SystemExit, "stage-options", self.stage)

    def test_daily_update_between_staging_and_first_connection(self):
        # A maintenance deployment changes only the image, not the sealed
        # settings. A stale manifest must still fail BEFORE collecting values.
        self.stage()
        self.assert_sealed()
        self.manager.writes.clear()
        self.src.calls.clear()
        doc = self.cloud.docs["daily"]
        image = doc["template"]["template"]["containers"][0]
        current = dict(IMAGES, daily="sha256:" + hashlib.sha256(b"next-daily").hexdigest())
        image["image"] = image["image"].split("@")[0] + "@" + current["daily"]
        doc.update(etag="after-update", generation="2", observedGeneration="2")
        with self.assertRaises(SystemExit):
            self.apply()
        self.assertFalse(self.manager.writes or self.src.calls or self.cloud.patches or self.times)
        self.assert_sealed()
        L["run"](current, T["HASH"], "https://example.invalid", "endpoint", T["TOKYO"],
                 play_project=T["PROJECT"], owner_login=True)
        self.assertEqual(sum(":addVersion" in p for p in self.manager.writes), 6)
        self.assertEqual(len(self.manager.rows), 91)
        self.assertTrue(all(len(row["versions"]) == 1 for row in self.manager.rows.values()))
        self.assertEqual(set(self.cloud.patches), set(current))
        self.assertTrue(doc["template"]["template"]["containers"][0]["image"].endswith("@" + current["daily"]))

    def test_seal_never_imports_development_exceptions(self):
        self.src.settings["api"][L["BRIDGE"]["BYPASS"]] = "true"
        self.src.settings["api"][L["BRIDGE"]["BYPASS_USERS"]] = F["SENTINEL"]
        self.stage()
        self.assert_sealed()
        self.assertFalse(any("ALLOW_UNVERIFIED" in path for path in self.src.calls))
        key = C["secret_id"]("api", "COCOLON_IAP_ALLOW_UNVERIFIED")
        self.assertEqual(self.manager.rows[key]["stored"]["payload"]["data"], "ZmFsc2U=")
        for value in ("true", "0", "off", "false "):
            settings = deepcopy(self.settings)
            settings["api"]["COCOLON_IAP_ALLOW_UNVERIFIED"] = value
            self.assertRaisesRegex(SystemExit, "purchase-policy", L["verify_billing"], settings)

    def test_source_scope_rejects_deferred_keys_even_if_requested(self):
        b = self.login["B"]
        overrides = b["inputs"](R["args"]())
        get = self.login["service_reader"](self.src, overrides, stage=True)
        ids = b["discover"](get)
        for role, sid in ids.items():
            for key in C["DEFERRED"] | {b["BYPASS"], b["BYPASS_USERS"]}:
                self.assertRaisesRegex(SystemExit, "source-scope", get, f"/{sid}/env-vars/{key}")
        self.assertTrue(all(p.startswith("?") for p in self.src.calls))
        self.assertRaisesRegex(SystemExit, "settings-", C["normalize"], json.dumps(self.settings), stage=True)

    def test_lost_create_and_lost_version_never_duplicate(self):
        for kind in ("?secretId=", ":addVersion"):
            self.drop = kind
            self.assertRaises(TimeoutError, self.stage)
        self.stage()
        self.assert_sealed()
        self.assertEqual(len(self.manager.writes), 164)

    def test_bad_receipt_or_access_blocks_both_phases(self):
        self.stage()
        self.manager.writes.clear()
        path = next(self.private.glob("sealed-*"))
        item = self.manager.rows[path.name.removeprefix("sealed-")]
        for section, change in (("policy", {"etag": "replaced"}), ("meta", {"annotations": {}})):
            with patch.dict(item[section], change):
                self.assertRaises(SystemExit, self.stage)
                self.assertRaises(SystemExit, self.apply)
        path.unlink()
        self.assertRaisesRegex(SystemExit, "secret-incomplete", self.apply)
        self.assertFalse(self.manager.writes or self.times)

    def test_detached_or_changed_values_cannot_rotate(self):
        self.stage()
        self.manager.writes.clear()
        with patch.dict(self.src.settings["api"], EMLIS_AI_REPLY_TIMEOUT_SECONDS="new"):
            self.assertRaisesRegex(SystemExit, "value-mismatch", self.stage)
        with patch.dict(self.settings["api"], EMLIS_AI_REPLY_TIMEOUT_SECONDS="new"):
            self.assertRaisesRegex(SystemExit, "value-mismatch", self.apply)
        self.assertFalse(self.manager.writes or self.times)

    def test_dropped_grant_on_full_link_resumes_without_rebinding(self):
        self.stage()
        self.manager.writes.clear()
        self.drop = ":setIamPolicy"
        self.assertRaises(TimeoutError, self.apply)
        self.assertRaisesRegex(SystemExit, "sealed-access", self.stage)
        self.apply()
        self.assertEqual(sum(":setIamPolicy" in p for p in self.manager.writes), 88)
        self.assertEqual(len(self.cloud.patches), 4)

    def test_personal_checks_mandatory_before_full_connection(self):
        self.stage()
        self.manager.writes.clear()
        with patch.dict(self.settings["api"], EMLIS_WEB_PUSH_ALLOWED_USER_IDS="broken"):
            self.assertRaisesRegex(SystemExit, "web-push-pilot", self.apply)
        self.assertFalse(self.manager.writes or self.times)

    def test_never_seal_on_failure_or_operator_cancel(self):
        self.answer.return_value = "no"
        self.assertRaisesRegex(SystemExit, "cancelled", self.stage)
        self.assertFalse(self.src.calls)
        self.answer.return_value = "yes"
        self.fail_logout = True
        self.assertRaisesRegex(SystemExit, "logout-failed", self.stage)
        self.fail_logout = False
        self.manager.rows.clear()
        self.assertRaisesRegex(SystemExit, "measured-missing", self.stage)
        self.assertFalse(self.manager.writes or self.times or self.cloud.patches)

    def test_transient_network_error_only_retries_get(self):
        opener = Mock()
        with patch("urllib.request.build_opener", return_value=opener), patch("time.sleep"):
            call = F["m"]["client"]("fixture", N)
            opener.open.side_effect = [TimeoutError(), io.BytesIO(b'{"name":"ok"}')]
            self.assertEqual(call("/name"), {"name": "ok"})
            self.assertEqual(opener.open.call_count, 2)
            opener.open.reset_mock()
            opener.open.side_effect = TimeoutError
            self.assertRaisesRegex(SystemExit, "secret-write-review", call, "/name:addVersion", {})
            opener.open.assert_called_once()

    def test_future_fields_never_auto_selected(self):
        with patch.dict(C["ALLOWED"], api=C["ALLOWED"]["api"] | {"NEW_USER_IDS"}):
            self.assertRaisesRegex(SystemExit, "technical-scope", self.stage)
        self.assertFalse(self.src.calls or self.manager.writes)


if __name__ == "__main__":
    unittest.main()
