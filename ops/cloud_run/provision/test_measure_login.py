"""Offline tests. Do not execute a real CLI, read a real config or use the network."""
from contextlib import redirect_stdout, redirect_stderr
from hashlib import sha256
import io
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch
import zipfile


HERE = Path(__file__).resolve().parent
module = runpy.run_path(str(HERE / "measure_login.py"))
g = module["login"].__globals__
fixtures = runpy.run_path(str(HERE / "test_measure_settings.py"))
HOST = fixtures["HOST"]
VALUES = fixtures["VALUES"]
TOKEN = "fictional-new-session-only"
OLD = "fictional-previous-session"
LINK = b"https://dashboard.render.com/device-authorization/AAAA-BBBB-CCCC-DDDD"
SESSION = f"api:\n  host: https://api.render.com/v1\n  key: {TOKEN}\n"


def write_config(path, contents=SESSION):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents)
    path.chmod(0o600)


class TestMeasureLogin(unittest.TestCase):
    def setUp(self):
        self.old_home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.old_path = self.old_home / ".render" / "cli.yaml"
        write_config(self.old_path, SESSION.replace(TOKEN, OLD))
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(self.old_home), "RENDER_API_KEY": OLD, "RENDER_CLI_CONFIG_PATH": str(self.old_path),
            "RENDER_CLI_CONFIG_DIR": str(self.old_path.parent), "GOOGLE_APPLICATION_CREDENTIALS": OLD,
            "CLOUDSDK_AUTH_ACCESS_TOKEN": OLD, "HTTP_PROXY": OLD, "BROWSER": OLD,
        }))
        self.console = io.StringIO()
        self.enterContext(redirect_stdout(self.console))
        self.enterContext(redirect_stderr(self.console))
        self.tty = self.enterContext(patch.object(self.console, "isatty", return_value=True))
        self.enterContext(patch.object(sys.stdin, "isatty", return_value=True))
        self.run = self.enterContext(patch("subprocess.run", side_effect=AssertionError("external command")))
        self.popen = self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("external process")))
        self.enterContext(patch("urllib.request.build_opener", side_effect=AssertionError("external connection")))
        self.enterContext(patch.dict(g, OWNER_WORKER=sha256(b"same:srv-worker").hexdigest()))
        self.enterContext(patch.dict(g["S"]["validate"].__globals__, HOST_SHA256=sha256(HOST.encode()).hexdigest()))
        self.worker = fixtures["fixtures"]["Source"]()
        self.worker.settings["worker"].update(VALUES)
        self.reader = Mock(return_value=self.worker)
        self.enterContext(patch.dict(g["B"], service_reader=self.reader))

    def tearDown(self):
        self.assertEqual(self.old_path.read_text(), SESSION.replace(TOKEN, OLD))
        for private in [OLD, TOKEN, *VALUES.values()]:
            self.assertNotIn(private, self.console.getvalue())

    def fake_session(self, interrupt=None, save=True, contents=SESSION):
        self.paths, self.events = [], []
        def install(folder):
            self.paths.append(folder)
            return str(folder / "render")
        def login(binary, env):
            self.events.append("login")
            self.assertEqual(binary, str(self.paths[0] / "render"))
            self.env = env
            home = Path(env["HOME"])
            self.paths.append(home)
            self.assertNotEqual(home, self.old_home)
            self.assertEqual(home.stat().st_mode & 0o777, 0o700)
            cfg = Path(env["RENDER_CLI_CONFIG_PATH"])
            self.assertEqual(cfg, home / ".render" / "cli.yaml")
            self.assertFalse(cfg.exists())
            self.assertEqual(env["RENDER_CLI_CONFIG_DIR"], str(cfg.parent))
            self.assertEqual(env["PATH"], str(home / "empty"))
            self.assertTrue(set(env).isdisjoint({
                "RENDER_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS", "CLOUDSDK_AUTH_ACCESS_TOKEN",
                "HTTP_PROXY", "BROWSER"}))
            self.assertNotIn(OLD, env.values())
            if save:
                write_config(cfg, contents)
            if interrupt:
                raise interrupt
        def logout(args, **kwargs):
            self.events.append("logout")
            self.assertEqual(args, [str(self.paths[0] / "render"), "logout", "-o", "text"])
            self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(kwargs["env"], self.env)
            self.assertEqual(kwargs["cwd"], self.env["HOME"])
            self.assertTrue(kwargs["capture_output"])
            self.assertTrue(self.paths[-1].exists())
            return subprocess.CompletedProcess(args, 0, g["LOGOUT_OK"] + b"\n", TOKEN.encode())
        self.run.side_effect = logout
        self.enterContext(patch.dict(g, install=install, login=login))

    def check_cleanup(self, revoked=True):
        self.assertEqual(self.events, ["login", "logout"] if revoked else ["login"])
        self.assertTrue(all(not path.exists() for path in self.paths))

    def test_read_three_settings_once_and_revoke_before_return(self):
        self.fake_session()
        with g["source"]() as get:
            self.reader.assert_called_once_with(TOKEN)
            self.assertEqual(g["S"]["_read_worker"](get), VALUES)
            for used in list(self.worker.calls):
                with self.assertRaisesRegex(SystemExit, "cli-scope"):
                    get(used)
            self.assertEqual(len(set(self.worker.calls)), 7)
            self.assertEqual(len(self.worker.calls), 7)
        self.check_cleanup()

    def test_only_worker_after_discovery_no_other_requests(self):
        get = g["only_worker"](self.worker)
        target = "/srv-worker/env-vars/" + g["S"]["NAMES"][0]
        with self.assertRaisesRegex(SystemExit, "cli-scope"):
            get(target)
        self.assertFalse(self.worker.calls)
        g["B"]["discover"](get)
        for path in ("/srv-api/env-vars/" + g["S"]["NAMES"][0], "/srv-worker/env-vars",
                     "/srv-worker/env-vars/SUPABASE_URL", "/srv-worker/secret-files/file.json",
                     "/srv-worker/env-vars/UNRELATED", target+"?all=true", "https://example.invalid"):
            with self.assertRaisesRegex(SystemExit, "cli-scope"):
                get(path)
        self.assertEqual(len(self.worker.calls), 4)
        get(target)
        with self.assertRaisesRegex(SystemExit, "cli-scope"):
            get(target)
        self.assertEqual(len(self.worker.calls), 5)

    def test_different_worker_or_workspace_never_reads_credentials(self):
        for role, field, replacement in (("worker", "id", "srv-different"),
                                         ("worker", "ownerId", "other"), ("daily", "ownerId", "other")):
            with patch.dict(self.worker.services[role], {field: replacement}), self.assertRaises(SystemExit):
                g["S"]["_read_worker"](g["only_worker"](self.worker))
        self.assertTrue(all(path.startswith("?") for path in self.worker.calls))

    def test_private_terminal_required_before_install(self):
        self.tty.return_value = False
        with self.assertRaisesRegex(SystemExit, "private-terminal"), g["source"]():
            self.fail("unattended session")
        self.run.assert_not_called()
        self.popen.assert_not_called()

    def test_cancel_before_any_token_written(self):
        self.fake_session(KeyboardInterrupt(), save=False)
        with self.assertRaises(KeyboardInterrupt), g["source"]():
            self.fail("cancelled")
        self.check_cleanup(revoked=False)
        self.reader.assert_not_called()

    def test_cancel_after_partial_login_revokes(self):
        self.fake_session(KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt), g["source"]():
            self.fail("cancelled")
        self.check_cleanup()
        self.reader.assert_not_called()

    def test_revoke_after_source_read_error(self):
        self.fake_session()
        with self.assertRaisesRegex(SystemExit, "simulated-error"), g["source"]():
            raise SystemExit("simulated-error")
        self.check_cleanup()

    def test_revoke_even_if_new_config_cannot_be_parsed(self):
        self.fake_session(contents=SESSION.replace("api.render.com", "example.invalid"))
        with self.assertRaisesRegex(SystemExit, "cli-host"), g["source"]():
            self.fail("wrong host")
        self.reader.assert_not_called()
        self.check_cleanup()

    def test_no_shared_or_ambiguous_config(self):
        temp = self.old_home / "fictional-new.yaml"
        temp.symlink_to(self.old_path)
        with self.assertRaisesRegex(SystemExit, "cli-file"):
            g["session_key"](temp)
        temp.unlink()
        write_config(temp)
        temp.chmod(0o644)
        with self.assertRaisesRegex(SystemExit, "cli-file"):
            g["session_key"](temp)
        for contents in (SESSION * 2, SESSION + "  key: " + OLD + "\n", SESSION.replace(TOKEN, "x"),
                         SESSION.replace(TOKEN, TOKEN + " extra"), "api:\n  host: https://api.render.com/v1\n"):
            write_config(temp, contents)
            with self.assertRaises((SystemExit, ValueError)):
                g["session_key"](temp)

    def test_no_writes_if_revocation_is_not_confirmed(self):
        self.fake_session()
        manager = fixtures["fixtures"]["f"]["Manager"]()
        with patch.dict(g["S"]["CONFIG"], client=lambda *_: manager, admin_token=lambda *_: "mock"), \
                patch("resource.setrlimit"):
            for result in (subprocess.CompletedProcess([], 1, g["LOGOUT_OK"], b""),
                           subprocess.CompletedProcess([], 0, TOKEN.encode(), b""),
                           subprocess.TimeoutExpired(["render"], 1), KeyboardInterrupt()):
                self.paths.clear()
                self.events.clear()
                self.run.side_effect = [result]
                with self.assertRaisesRegex(SystemExit, "check-cli-revocation"):
                    g["S"]["prepare"](fixtures["PROJECT"], fixtures["NUMBER"], apply=True, source=g["source"])
                self.assertFalse(manager.writes)
                self.assertTrue(all(not path.exists() for path in self.paths))

    def test_session_privacy_on_download_and_release_hash_check(self):
        payload = b"nonexecutable fixture"
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            def download(args, **kwargs):
                self.assertEqual(args[:2], ["curl", "-q"])
                self.assertEqual(args[-1], g["URL"])
                self.assertEqual(kwargs["env"], {"HOME": tmp, "PATH": "/usr/bin:/bin"})
                self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
                self.assertTrue(kwargs["capture_output"])
                return subprocess.CompletedProcess(args, 0)
            self.run.side_effect = download
            with zipfile.ZipFile(folder / "release.zip", "w") as archive:
                archive.writestr("cli_v2.44.0", payload)
            with patch("platform.machine", return_value="x86_64"), patch.object(sys, "platform", "linux"):
                with self.assertRaisesRegex(SystemExit, "cli-release"):
                    g["install"](folder)
                self.assertFalse((folder / "render").exists())
                digest = sha256((folder / "release.zip").read_bytes()).hexdigest()
                with patch.dict(g, ZIP_SHA=digest):
                    binary = Path(g["install"](folder))
                self.assertEqual(binary.read_bytes(), payload)
                self.assertEqual(binary.stat().st_mode & 0o777, 0o700)

    def login_output(self, chunks, timeout=False, rc=0, error=b""):
        def start(*args, **kwargs):
            self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
            kwargs["stderr"].write(error)
            return self.popen.return_value
        self.popen.side_effect = start
        proc = self.popen.return_value.__enter__.return_value
        proc.poll.return_value = None if timeout else 0
        proc.wait.return_value = rc
        selector = MagicMock()
        selector.__enter__.return_value.select.return_value = [] if timeout else [True]
        with patch("selectors.DefaultSelector", return_value=selector), patch("os.read", side_effect=chunks):
            g["login"]("/nonexistent/render", g["environment"](self.old_home))
        self.assertIs(self.popen.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertTrue(self.popen.call_args.kwargs["stderr"].closed)

    def test_link_only_once_no_untrusted_output(self):
        self.login_output([b"other " + TOKEN.encode() + b"\nhttps://example.invalid/\n" + LINK[:28],
                           LINK[28:] + b"\n" + LINK + b"\n" + g["LOGIN_OK"] + b"\n", b""])
        text = self.console.getvalue()
        self.assertEqual(text.count(LINK.decode()), 1)
        self.assertNotIn("example.invalid", text)

    def test_refuse_success_without_pinned_link(self):
        with self.assertRaisesRegex(SystemExit, "cli-link"):
            self.login_output([b"https://example.invalid/\n" + g["LOGIN_OK"] + b"\n", b""])
        self.assertFalse(self.console.getvalue())

    def test_failure_before_link(self):
        with self.assertRaisesRegex(SystemExit, "cli-start"):
            self.login_output([b""], rc=1, error=TOKEN.encode())
        self.assertFalse(self.console.getvalue())

    def test_wait_errors_do_not_leak_response_or_start_a_second_login(self):
        for message, reason in [(b"Error: timed out", "expired"), (b"expired_token", "expired"),
                                (b"access_denied", "denied"), (b"connection closed", "ended")]:
            self.popen.reset_mock()
            with self.assertRaisesRegex(SystemExit, "cli-wait-"+reason):
                self.login_output([LINK+b"\n", b""], rc=1, error=message+b" "+TOKEN.encode())
            self.popen.assert_called_once()
            self.assertTrue(self.popen.call_args.kwargs["stderr"].closed)
        self.assertEqual(self.console.getvalue().count("承認の受付は終了しました"), 4)

    def test_require_complete_success_line(self):
        with self.assertRaisesRegex(SystemExit, "cli-confirm"):
            self.login_output([LINK+b"\n" + b"not " + g["LOGIN_OK"]+b"\n", b""])

    def test_timeout_after_showing_link(self):
        selector = MagicMock()
        selector.__enter__.return_value.select.side_effect = [[True], []]
        self.popen.side_effect = None
        proc = self.popen.return_value.__enter__.return_value
        proc.poll.return_value = None
        with patch("selectors.DefaultSelector", return_value=selector), patch("os.read", return_value=LINK+b"\n"), \
                self.assertRaisesRegex(SystemExit, "cli-wait-timeout"):
            g["login"]("/nonexistent/render", g["environment"](self.old_home))
        proc.kill.assert_called_once_with()

    def test_timeout_kills_login_process(self):
        with self.assertRaisesRegex(SystemExit, "cli-timeout"):
            self.login_output([], timeout=True)
        self.popen.return_value.__enter__.return_value.kill.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
