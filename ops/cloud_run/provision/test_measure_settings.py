"""Fictional workers and an in-memory Secret Manager. No network or credentials."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
m = runpy.run_path(str(HERE / "measure_settings.py"))
fixtures = runpy.run_path(str(HERE / "test_from_render.py"))
PROJECT, NUMBER = fixtures["f"]["PROJECT"], fixtures["f"]["NUMBER"]
HOST = "samplepod-8888.proxy.runpod.net"
ORIGIN = "https://" + HOST
SUFFIX = "/v1/chat/completions"
ENDPOINT, MODEL, KEY = m["NAMES"]
VALUES = {ENDPOINT: ORIGIN + "/some-prefix/example9" + SUFFIX,
          MODEL: "cocolon-qwen3.5-9b-natural", KEY: "fictional-private-value-do-not-print"}
REFS = {name: {"secret": "emlis-worker-" + name.lower().replace("_", "-"),
               "version": "1"} for name in VALUES}


class TestMeasureSettings(unittest.TestCase):
    def setUp(self):
        self.source = fixtures["Source"]()
        self.source.settings["worker"].update(VALUES)
        self.manager = fixtures["f"]["Manager"]()
        self.token = Mock(return_value="unused")
        self.client = Mock(return_value=self.manager)
        self.render = Mock(return_value=self.source)
        self.prepare = m["prepare"]
        for context in (
            patch.dict(m["BRIDGE"], render=self.render),
            patch.dict(m["CONFIG"], admin_token=self.token, client=self.client),
            patch.dict(m["validate"].__globals__, HOST_SHA256=hashlib.sha256(HOST.encode()).hexdigest()),
            patch("resource.setrlimit"),
            patch("urllib.request.build_opener", side_effect=AssertionError("network")),
        ):
            context.start()
            self.addCleanup(context.stop)

    def test_preview_reads_only_three_worker_settings(self):
        self.assertEqual(self.prepare(PROJECT, NUMBER), REFS)
        calls = self.source.calls
        self.assertEqual(len(calls), 7)
        self.assertTrue(all(path.startswith("?") for path in calls[:4]))
        self.assertCountEqual(calls[4:], ["/srv-worker/env-vars/" + name for name in VALUES])
        self.token.assert_not_called()
        self.client.assert_not_called()

    def test_apply_and_replay_check_data_and_reuse_exact_importer_references(self):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(self.prepare(PROJECT, NUMBER, apply=True), REFS)
            self.token.assert_called_once_with(PROJECT, NUMBER)
            self.client.assert_called_once_with("unused", NUMBER)
            self.assertEqual(len(self.manager.writes), 9)
            self.assertEqual(len(self.manager.rows), 3)
            self.manager.writes.clear()
            self.assertEqual(self.prepare(PROJECT, NUMBER, apply=True), REFS)
            self.assertEqual(len(self.source.calls), 14)
            for name, value in VALUES.items():
                ref = m["CONFIG"]["provision"](self.manager, PROJECT, NUMBER, "worker", name, value)
                self.assertEqual(ref, REFS[name])
            self.assertEqual(self.manager.writes, [])
        self.assertEqual(output.getvalue(), "")

    def test_invalid_target_or_auth_stops_before_render(self):
        for project, number, apply in (("emlis-staging", NUMBER, True), (PROJECT, "0", True),
                                       (PROJECT, NUMBER, "false")):
            with self.assertRaisesRegex(SystemExit, "target"):
                self.prepare(project, number, apply=apply)
        self.token.side_effect = SystemExit("Emlis-STOP target-mismatch")
        with self.assertRaisesRegex(SystemExit, "target-mismatch"):
            self.prepare(PROJECT, NUMBER, apply=True)
        self.render.assert_not_called()

    def test_must_match_all_four_services_before_any_setting(self):
        for role in ("api", "worker", "daily", "push"):
            with self.subTest(role=role), patch.dict(self.source.services[role], ownerId="other"):
                with self.assertRaisesRegex(SystemExit, "render-workspace"):
                    self.prepare(PROJECT, NUMBER, apply=True)
        self.assertTrue(all(path.startswith("?") for path in self.source.calls))
        self.assertFalse(self.manager.writes)

    def test_pinned_host_and_route(self):
        m["validate"]({**VALUES, ENDPOINT: ORIGIN + SUFFIX})
        invalid = ["http://" + HOST, "https://other-8888.proxy.runpod.net",
                   "https://user@" + HOST, ORIGIN + ".example.invalid", ORIGIN + ":443",
                   ORIGIN + "/..", ORIGIN + "/%2e", ORIGIN + "/foo//bar", ORIGIN + "/a?b",
                   ORIGIN + "/a#b", ORIGIN + "/a\nb", ORIGIN + "/a\\b"]
        for url in [v + SUFFIX for v in invalid] + [ORIGIN + "/chat/completions", ORIGIN + SUFFIX + "?"]:
            self.source.settings["worker"][ENDPOINT] = url
            with self.assertRaisesRegex(SystemExit, "^Emlis-STOP measure-endpoint$"):
                self.prepare(PROJECT, NUMBER, apply=True)
        self.assertFalse(self.manager.writes)

    def test_bad_model_key_or_render_response_no_writes(self):
        for name, value in ((MODEL, "other"), (KEY, "short"), (KEY, VALUES[KEY] + "\n"),
                            (KEY, VALUES[KEY] + " x"), (KEY, None), (ENDPOINT, "")):
            with patch.dict(self.source.settings["worker"], {name: value}):
                with self.assertRaises(SystemExit):
                    self.prepare(PROJECT, NUMBER, apply=True)
        self.render.return_value = lambda path: self.source(path) if path.startswith("?") else {
            "key": "unrelated", "value": VALUES[KEY]}
        with self.assertRaisesRegex(SystemExit, "measure-source"):
            self.prepare(PROJECT, NUMBER, apply=True)
        self.assertFalse(self.manager.writes)

    def test_replay_revalidates_existing_values_before_any_write(self):
        self.prepare(PROJECT, NUMBER, apply=True)
        self.manager.writes.clear()
        self.source.settings["worker"][KEY] += "-changed"
        for remove_first in (False, True):
            if remove_first:
                del self.manager.rows[REFS[ENDPOINT]["secret"]]
            with self.assertRaisesRegex(SystemExit, "^Emlis-STOP value-mismatch$"):
                self.prepare(PROJECT, NUMBER, apply=True)
            self.assertFalse(self.manager.writes)

    def test_existing_unexpected_access_or_version_stops(self):
        self.prepare(PROJECT, NUMBER, apply=True)
        self.manager.writes.clear()
        row = self.manager.rows[REFS[MODEL]["secret"]]
        with patch.dict(row["policy"], bindings=[{"members": ["allUsers"]}]):
            with self.assertRaisesRegex(SystemExit, "unexpected-access"):
                self.prepare(PROJECT, NUMBER, apply=True)
        row["versions"][0]["state"] = "DISABLED"
        with self.assertRaisesRegex(SystemExit, "unexpected-version"):
            self.prepare(PROJECT, NUMBER, apply=True)
        self.assertFalse(self.manager.writes)

    def test_unexpected_errors_never_echo_input(self):
        self.render.side_effect = ValueError(VALUES[ENDPOINT] + VALUES[KEY])
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            with self.assertRaisesRegex(SystemExit, "^Emlis-STOP measure-settings$"):
                self.prepare(PROJECT, NUMBER, apply=True)
        self.assertEqual(output.getvalue(), "")
        self.assertFalse(self.manager.writes)


if __name__ == "__main__":
    unittest.main()
