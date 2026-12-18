"""Fictional Render responses only. The real importer is used only without --apply."""
import argparse
from contextlib import redirect_stdout
import getpass
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib import error, request
from urllib.parse import parse_qs

HERE = Path(__file__).resolve().parent
m = runpy.run_path(str(HERE / "from_render.py"))
f = runpy.run_path(str(HERE / "test_import_secrets.py"))
CONFIG = m["CONFIG"]
FAKE = "fictional-value-never-print"
ORIGIN = f"https://emlis-api-{f['NUMBER']}.asia-northeast1.run.app"


def args(**updates):
    values = dict(project=f["PROJECT"], number=f["NUMBER"], out="refs.json", apply=False,
                  api_origin=ORIGIN, cors_origins="https://example.invalid", google_audience="endpoint")
    return argparse.Namespace(**{**values, **updates})


class Source:
    def __init__(self):
        self.calls = []
        self.settings = f["sample"]()
        self.services = {}
        self.files = {}
        for role, (name, kind) in m["SERVICES"].items():
            sid = ("crn-" if kind == "cron_job" else "srv-") + role
            self.services[role] = {"name": name, "type": kind, "id": sid, "ownerId": "same",
                                   "repo": "https://github.com/MassyuRed/mashos-api",
                                   "suspended": "not_suspended"}
            values = self.settings[role]
            for key in m["FILES"].intersection(values):
                filename = key.lower() + ".pem"
                value = values[key]
                self.files[(sid, filename)] = value if isinstance(value, str) else json.dumps(value)
                values[key] = "/etc/secrets/" + filename
        for key in (m["API"], m["CORS"]):
            del self.settings["api"][key]
        self.settings["api"][m["AUDIENCE"]] = "https://legacy.onrender.com"
        self.settings["api"].update(dict.fromkeys(CONFIG["FIXED"], "true"))
        self.settings["api"]["UNRELATED"] = FAKE

    def __call__(self, path):
        self.calls.append(path)
        if path.startswith("?"):
            filters = parse_qs(path[1:])
            assert filters["includePreviews"] == ["false"] and filters["limit"] == ["2"]
            return [dict(service=s) for s in self.services.values()
                    if [s["name"]] == filters["name"] and [s["type"]] == filters["type"]]
        _, sid, group, name = path.split("/")
        if group == "env-vars":
            return {"key": name, "value": self.settings[sid[4:]][name]}
        assert group == "secret-files"
        return {"name": name, "content": self.files[(sid, name)]}


class TestFromRender(unittest.TestCase):
    def test_limited_direct_reads_and_real_validation_pipe(self):
        source = Source()
        with tempfile.TemporaryDirectory() as d:
            options = args(out=str(Path(d) / "refs.json"))
            raw = m["collect"](source, m["inputs"](options))
            self.assertEqual(len(source.calls), 4 + 84 + 5)
            self.assertEqual(len(set(source.calls)), len(source.calls))
            data = CONFIG["normalize"](raw)
            self.assertEqual(sum(map(len, json.loads(raw).values())), 88)
            self.assertEqual(sum(map(len, data.values())), 91)
            for key in CONFIG["WORKER_FROM_API"]:
                self.assertIn("/srv-api/env-vars/" + key, source.calls)
                self.assertNotIn("/srv-worker/env-vars/" + key, source.calls)
                self.assertEqual(data["worker"][key], data["api"][key])
            self.assertEqual(data["api"][m["AUDIENCE"]], ORIGIN + "/subscription/webhooks/google")
            self.assertNotIn(FAKE.encode(), raw)
            for role, service in source.services.items():
                expected = CONFIG["SOURCE_ALLOWED"][role] - {m["API"], m["CORS"], m["AUDIENCE"], m["BYPASS"]}
                self.assertEqual({p.split("/")[-1] for p in source.calls
                                  if p.startswith("/" + service["id"] + "/env-vars/")}, expected)
            with redirect_stdout(io.StringIO()) as captured:
                m["transfer"](options, raw)
            self.assertEqual(captured.getvalue(), "Emlis-SECRET-INPUT-CHECKED\n")
            self.assertEqual(list(Path(d).iterdir()), [])

    def test_destinations(self):
        for bad in ({"api_origin": "https://legacy.onrender.com"}, {"number": "999999"},
                    {"cors_origins": "https://example.invalid,*"}, {"cors_origins": "http://example.org"},
                    {"project": "different"}, {"api_origin": ORIGIN + "/path"}):
            with self.assertRaises(SystemExit):
                m["inputs"](args(**bad))
        keep = m["inputs"](args(google_audience="keep"))
        source = Source()
        with self.assertRaisesRegex(SystemExit, "google-audience"):
            m["collect"](source, keep)
        source.settings["api"][m["AUDIENCE"]] = "existing-id"
        self.assertEqual(json.loads(m["collect"](source, keep))["api"][m["AUDIENCE"]], "existing-id")
        self.assertEqual(m["inputs"](args(google_audience="origin"))[m["AUDIENCE"]], ORIGIN)

    def test_only_verified_purchases_regardless_of_development_flags(self):
        flag, users = m["BYPASS"], m["BYPASS_USERS"]
        for stage in (False, True):
            for raw in ("true", "1", "no ", "unexpected", None):
                source = Source()
                if raw is None:
                    source.settings["api"].pop(flag)
                else:
                    source.settings["api"][flag] = raw
                source.settings["api"][users] = FAKE
                payload = m["collect"](source, m["inputs"](args()), stage=stage)
                self.assertFalse(any(flag in path for path in source.calls))
                values = CONFIG["normalize"](payload, stage=stage)
                self.assertEqual(values["api"][flag], "false")
                self.assertTrue(all(users not in row for row in values.values()))
                changed = json.loads(payload)
                changed["api"][flag] = "true"
                self.assertRaisesRegex(SystemExit, "unverified-purchases", CONFIG["normalize"],
                                       json.dumps(changed), stage=stage)
            for key in (flag, users):
                source = Source()
                self.assertRaisesRegex(SystemExit, "purchase-policy", m["collect"], source,
                                       {key: "true"}, stage=stage)
                self.assertFalse(source.calls)

    def test_reject_other_services_before_reading_any_settings(self):
        for change in ({"id": "srv-injected/path"}, {"type": "cron_job"}, {"ownerId": "different"},
                       {"repo": "https://example.invalid"}, {"suspended": "suspended"}):
            source = Source()
            source.services["worker"].update(change)
            with self.assertRaises(SystemExit):
                m["collect"](source, {})
            self.assertTrue(all(p.startswith("?") for p in source.calls))
        with self.assertRaisesRegex(SystemExit, "render-match"):
            m["discover"](lambda path: Source()(path) * 2)

    def test_reject_irrelevant_local_files_and_wrong_data(self):
        for path in ("/etc/passwd", "/etc/secrets/../other", "nested/key", "x%2Fsecret",
                     "x?query", "https://example.invalid/file", ".."):
            source = Source()
            source.settings["api"][CONFIG["APPLE_KEY"]] = path
            with self.assertRaisesRegex(SystemExit, "render-file-path"):
                m["collect"](source, m["inputs"](args()))
            self.assertFalse(any("/secret-files/" in p for p in source.calls))
        for bad in ({"key": "other", "value": FAKE}, {"name": "other", "content": FAKE},
                    {"content": None}, {"value": None}):
            source = Source()
            def mismatch(path):
                reply = source(path)
                if not path.startswith("?") and set(bad).intersection(reply):
                    reply.update(bad)
                return reply
            with self.assertRaises(SystemExit) as caught:
                m["collect"](mismatch, m["inputs"](args()))
            self.assertNotIn(FAKE, str(caught.exception))

    def test_render_http_fixed_origin_no_redirect_no_body_no_leaked_error(self):
        with patch.object(sys.stdin, "isatty", return_value=True), \
                patch.object(sys.stderr, "isatty", return_value=True), \
                patch.object(getpass, "getpass", return_value=FAKE), \
                patch.object(request, "build_opener") as opener:
            get = m["render"]()
            opener.return_value.open.side_effect = error.HTTPError(
                "https://example.invalid", 403, FAKE, {}, io.BytesIO(FAKE.encode()))
            with self.assertRaisesRegex(SystemExit, "^Emlis-STOP render-http-403$"):
                get("/srv-api/env-vars/SUPABASE_URL")
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(req.get_method(), "GET")
            self.assertIsNone(req.data)
            self.assertEqual(req.full_url, "https://api.render.com/v1/services/srv-api/env-vars/SUPABASE_URL")
            self.assertNotIn(FAKE, req.full_url)
            self.assertEqual(req.unredirected_hdrs["Authorization"], "Bearer " + FAKE)
            self.assertIsNone(opener.call_args.args[0].redirect_request())

    def test_no_key_via_pipe_and_no_unfiltered_child_output(self):
        with patch.object(sys.stdin, "isatty", return_value=False), patch.object(getpass, "getpass") as prompt:
            with self.assertRaisesRegex(SystemExit, "private-terminal"):
                m["render"]()
            prompt.assert_not_called()
        with patch.object(subprocess, "run") as run, redirect_stdout(io.StringIO()) as output:
            run.return_value = subprocess.CompletedProcess([], 1, FAKE.encode(), FAKE.encode())
            with self.assertRaisesRegex(SystemExit, "^Emlis-STOP secret-import-review$"):
                m["transfer"](args(apply=True), FAKE.encode())
            self.assertEqual(run.call_args.kwargs["input"], FAKE.encode())
            self.assertNotIn(FAKE, str(run.call_args.args))
            self.assertIn("--apply", run.call_args.args[0])
            self.assertFalse(output.getvalue())


if __name__ == "__main__":
    unittest.main()
