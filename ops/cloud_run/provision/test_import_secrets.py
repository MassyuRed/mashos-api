"""Fictional settings, in-memory Secret Manager and no live credentials."""
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

m = runpy.run_path(str(Path(__file__).with_name("import_secrets.py")))
normalize, provision = m["normalize"], m["provision"]
PROJECT, NUMBER = "emlis-prod-" + "b" * 16, "987654321"
SENTINEL = "test-private-value"
PEM = "-----BEGIN PRIVATE KEY-----\n" + SENTINEL + "\n-----END PRIVATE KEY-----"
ACCOUNT = {"type": "service_account", "project_id": "example",
           "client_email": "test@example.iam.gserviceaccount.com",
           "private_key": PEM, "token_uri": "https://oauth2.googleapis.com/token"}


def sample():
    result = {role: dict.fromkeys(keys, SENTINEL) for role, keys in m["SOURCE_ALLOWED"].items()}
    for role, settings in result.items():
        settings["SUPABASE_URL"] = "https://example.invalid"
        if role != "daily":
            settings[m["FCM"]] = ACCOUNT
    result["api"].update(COCOLON_IAP_ALLOW_UNVERIFIED="false",
                         ASTOR_WORKER_QUEUE_ENABLED="true", EMLIS_AI_RESPONSE_PROFILE="natural_reply.v1",
                         COCOLON_IAP_APPLE_PRIVATE_KEY_FILE=PEM,
                         COCOLON_IAP_GOOGLE_SERVICE_ACCOUNT_JSON_FILE=json.dumps(ACCOUNT),
                         COCOLON_IAP_PUBLIC_API_BASE_URL="https://api.example.invalid",
                         MYMODEL_CORS_ORIGINS="https://app.example.invalid")
    return result


class Manager:
    def __init__(self):
        self.rows = {}
        self.writes = []

    def __call__(self, path, body=None, optional=False):
        if body:
            self.writes.append(path)
        if path.startswith("?secretId="):
            identifier = path.split("=")[1]
            info = dict(name=f"projects/{NUMBER}/secrets/{identifier}", **body)
            self.rows[identifier] = {"meta": info, "policy": {"etag": "initial"}, "versions": []}
            return info
        identifier = path[1:].split("/")[0].split(":")[0]
        if path.endswith("/versions/1:access") and optional:
            return self.rows[identifier].get("stored")
        if optional:
            return self.rows.get(identifier, {}).get("meta")
        row = self.rows[identifier]
        if ":getIamPolicy" in path:
            return row["policy"]
        if ":setIamPolicy" in path:
            row["policy"] = body["policy"]
            return row["policy"]
        if ":addVersion" in path:
            row["versions"].append({"state": "ENABLED", "name": row["meta"]["name"] + "/versions/1"})
            row["stored"] = dict(body, name=row["versions"][0]["name"])
            return row["versions"][0]
        if ":access" in path:
            return row["stored"]
        if "/versions?" in path:
            return {"versions": row["versions"]}
        raise AssertionError(path)


class ImportTest(unittest.TestCase):
    def test_file_formats_and_withheld_settings(self):
        settings = sample()
        for key in m["FIXED"]:
            settings["api"][key] = "true"
        account = settings["worker"].pop(m["FCM"])
        settings["worker"]["FCM_SERVICE_ACCOUNT_JSON_BASE64"] = base64.b64encode(
            json.dumps(account).encode()).decode()
        normalized = normalize(json.dumps(settings))
        self.assertEqual({role: len(data) for role, data in normalized.items()},
                         {"api": 61, "worker": 24, "push": 4, "daily": 2})
        self.assertEqual(json.loads(normalized["worker"][m["FCM"]]), ACCOUNT)
        self.assertFalse(set(normalized["api"]) & m["FIXED"])

    def test_only_three_validated_api_fields_are_inherited(self):
        source = sample()
        copied = {"ASTOR_WORKER_QUEUE_ENABLED": "true", "EMLIS_AI_RESPONSE_PROFILE": "natural_reply.v1",
                  "COCOLON_EMLIS_CONTEXT_UPDATE": "false"}
        source["api"].update(copied)
        source["api"]["EMLIS_NATURAL_REPLY_API_KEY"] = "distinct-api-key"
        normalized = normalize(json.dumps(source))
        self.assertEqual({role: set(cfg) for role, cfg in normalized.items()}, m["ALLOWED"])
        self.assertEqual(set(normalized["worker"]) - set(source["worker"]), set(copied))
        self.assertEqual(normalized["worker"]["EMLIS_NATURAL_REPLY_API_KEY"], SENTINEL)
        for key, value in copied.items():
            self.assertEqual(normalized["worker"][key], value)
            self.assertNotIn(key, normalized["daily"])
            self.assertNotIn(key, normalized["push"])
            for invalid in ("", None, "https://old.onrender.com"):
                settings = sample()
                settings["api"][key] = invalid
                with self.assertRaisesRegex(SystemExit, "setting-api-" + key):
                    normalize(json.dumps(settings))
            settings = sample()
            settings["worker"][key] = "override"
            with self.assertRaisesRegex(SystemExit, "settings-worker"):
                normalize(json.dumps(settings))

    def test_invalid_config_rejected_before_auth(self):
        for key, value in (("SUPABASE_URL", "https://old.onrender.com"),
                           ("MYMODEL_CORS_ORIGINS", "https://app.example.invalid/"),
                           ("ASTOR_WORKER_QUEUE_ENABLED", "0"), ("EMLIS_AI_RESPONSE_PROFILE", "legacy"),
                           ("MYMODEL_CORS_ORIGINS", "*"), ("COCOLON_IAP_ALLOW_UNVERIFIED", "true"),
                           ("FCM_SERVICE_ACCOUNT_FILE", "/etc/secrets/example"),
                           ("SUPABASE_SERVICE_ROLE_KEY", "other"), ("PATH", "/dev/null")):
            settings = sample()
            settings["api"][key] = value
            with self.assertRaises((SystemExit, ValueError)):
                normalize(json.dumps(settings))
        with self.assertRaisesRegex(SystemExit, "duplicate-setting"):
            normalize('{"api": {}, "api": {}}')

    def test_import_pins_per_role_and_replays_without_changes(self):
        manager = Manager()
        def run(value):
            return provision(manager, PROJECT, NUMBER, "api", "SUPABASE_URL", value)
        ref = run(SENTINEL)
        self.assertEqual(ref, {"secret": "emlis-api-supabase-url", "version": "1"})
        row = manager.rows[ref["secret"]]
        self.assertEqual(row["policy"]["bindings"], [{"role": m["ACCESSOR"],
                          "members": [f"serviceAccount:emlis-api@{PROJECT}.iam.gserviceaccount.com"]}])
        manager.writes.clear()
        self.assertEqual(ref, run(SENTINEL))
        with self.assertRaisesRegex(SystemExit, "value-mismatch"):
            run("changed")
        row["policy"]["bindings"][0]["members"].append("allUsers")
        with self.assertRaisesRegex(SystemExit, "unexpected-access"):
            run(SENTINEL)
        self.assertEqual(manager.writes, [])

    def test_resume_after_every_new_remote_write_preserves_three_existing_settings(self):
        settings = normalize(json.dumps(sample()))
        with tempfile.TemporaryDirectory() as folder:
            for interrupted in range(1, 3 * 88 + 1):
                with self.subTest(write=interrupted):
                    manager = Manager()
                    for suffix in ("ENDPOINT", "MODEL", "API_KEY"):
                        key = "EMLIS_NATURAL_REPLY_" + suffix
                        provision(manager, PROJECT, NUMBER, "worker", key, settings["worker"][key])
                    existing = set(manager.rows)
                    manager.writes.clear()

                    def disconnect(path, body=None, optional=False):
                        result = manager(path, body, optional)
                        if body and len(manager.writes) == interrupted:
                            raise ConnectionError
                        return result

                    with self.assertRaises(ConnectionError):
                        m["import_all"](disconnect, PROJECT, NUMBER, settings, m["Pending"](folder))
                    pending = m["Pending"](folder)
                    for role, values in settings.items():
                        for key, value in values.items():
                            provision(manager, PROJECT, NUMBER, role, key, value, pending=pending, check=True)
                    self.assertEqual(len(manager.writes), interrupted)
                    m["import_all"](manager, PROJECT, NUMBER, settings, pending)
                    self.assertIsNone(pending.identifier)
                    self.assertEqual(len(manager.writes), 264)
                    self.assertFalse(any(key in p for p in manager.writes for key in existing))
                    self.assertEqual(len(manager.rows), 91)
                    for item in manager.rows.values():
                        self.assertEqual(len(item["versions"]), 1)
                        self.assertEqual(len(item["policy"]["bindings"]), 1)

    def test_iam_propagation_only_retries_get(self):
        manager = Manager()
        reads = []
        def delayed(path, body=None, optional=False):
            result = manager(path, body, optional)
            if ":getIamPolicy" in path and "bindings" in result:
                reads.append(path)
                if len(reads) < 3:
                    return {"etag": "stale"}
            return result

        with patch("time.sleep") as wait:
            provision(delayed, PROJECT, NUMBER, "api", "SUPABASE_URL", SENTINEL)
        self.assertEqual(wait.call_count, 2)
        self.assertEqual(len(manager.writes), 3)

    def test_output_no_payloads_and_private(self):
        manager = Manager()
        with tempfile.TemporaryDirectory() as folder, contextlib.ExitStack() as stack:
            outfile = Path(folder) / "refs.json"
            reader, writer = os.pipe()
            reader = stack.enter_context(os.fdopen(reader, "r"))
            with os.fdopen(writer, "wb") as stream:
                stream.write(json.dumps(sample()).encode())
            stack.enter_context(patch.object(sys, "stdin", reader))
            stack.enter_context(patch.object(sys, "argv", [
                "import_secrets.py", "--project", PROJECT, "--number", NUMBER,
                "--out", str(outfile), "--apply"]))
            stack.enter_context(patch.dict(m["main"].__globals__, {
                "admin_token": lambda *args: "token", "client": lambda *args: manager}))
            output = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            m["main"]()
            self.assertEqual(outfile.stat().st_mode & 0o777, 0o600)
            self.assertEqual(len(manager.rows), 91)
            refs = json.loads(outfile.read_text())["secrets"]
            for key in m["WORKER_FROM_API"]:
                worker_ref, api_ref = refs["worker"][key], refs["api"][key]
                self.assertNotEqual(worker_ref["secret"], api_ref["secret"])
                self.assertEqual(worker_ref["version"], "1")
                worker = manager.rows[worker_ref["secret"]]
                api = manager.rows[api_ref["secret"]]
                self.assertEqual(worker["stored"]["payload"], api["stored"]["payload"])
                for row in (api, worker):
                    self.assertEqual(row["stored"]["name"], row["meta"]["name"] + "/versions/1")
                self.assertEqual(worker["policy"]["bindings"][0]["members"], [
                    f"serviceAccount:emlis-worker@{PROJECT}.iam.gserviceaccount.com"])
            self.assertNotIn(SENTINEL, output.getvalue() + outfile.read_text())
            self.assertEqual(json.loads(outfile.read_text())["number"], NUMBER)

    def test_reject_unknown_project(self):
        with patch.object(subprocess, "run") as gcloud:
            with self.assertRaisesRegex(SystemExit, "target"):
                m["admin_token"]("unrelated", NUMBER)
            gcloud.assert_not_called()


if __name__ == "__main__":
    unittest.main()
