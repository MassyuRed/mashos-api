"""Offline tests. All synthetic files are temporary and contain no credentials."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

SCRIPT = Path(__file__).resolve().parents[1] / "check_endpoints.py"
CANARY = "DO_NOT_LOG_94828"


class EndpointChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def check(self, expected, *args):
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *args],
                              cwd=self.root, capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, expected)
        self.assertNotIn(CANARY, proc.stdout + proc.stderr)
        self.assertNotIn("onrender.com", proc.stdout.lower())
        return [json.loads(line) for line in proc.stdout.splitlines()]

    def test_mixed_inputs_and_redaction(self):
        api = self.root / (CANARY + ".py")
        api.write_text('os.getenv("RENDER_EXTERNAL_URL")', encoding="utf-8")
        web = self.root / "app/u/[friend_code]/page.tsx"
        web.parent.mkdir(parents=True)
        web.write_text("MASHOS_PUBLIC_API_BASE_URL=https://" + CANARY +
                       ".ONRENDER.com/?value=" + CANARY, encoding="utf-8")
        mobile = self.root / "client.js"
        mobile.write_text('EXPO_PUBLIC_API_BASE_URL="' + CANARY + '"', encoding="utf-8")
        a, b, c = self.check(1, "--api", api, "--web", self.root, "--mobile", mobile)
        self.assertTrue(a["legacy"][0]["render_env"])
        self.assertIn("MASHOS_PUBLIC_API_BASE_URL", b["url_names"])
        self.assertTrue(any(m["old_host"] for m in b["legacy"]))
        self.assertEqual(c["url_names"], ["EXPO_PUBLIC_API_BASE_URL"])
        self.assertFalse(c["legacy"])

    def test_binary_and_compressed_members(self):
        for ext in ("ipa", "apk", "aab"):
            bundle = self.root / ("release." + ext)
            with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr(CANARY + "/index.android.bundle",
                           b"x" * (256 * 1024 - 5) + "onrender.com".encode("utf-16le"))
            report, = self.check(1, "--bundle", bundle)
            self.assertTrue(report["legacy"][0]["old_host"])
            self.assertFalse((self.root / CANARY).exists())

    def test_each_bundle_needs_the_host(self):
        host = "api.example.test"
        (self.root / "good.js").write_text("https://" + host + "/x", encoding="utf-8")
        (self.root / "bad.js").write_text(host + ".evil.test", encoding="utf-8")
        args = ["--require-host", host, "--bundle", "good.js"]
        self.check(0, *args)
        a, b = self.check(1, *args, "--bundle", "bad.js")
        self.assertTrue(a["expected_host_found"])
        self.assertFalse(b["expected_host_found"])

    def test_host_exactly_at_chunk_boundary(self):
        host = "api.example.test"
        data = " " * (256 * 1024 - len(host)) + host
        artifact = self.root / "app.js"
        args = ["--bundle", artifact, "--require-host", host]
        artifact.write_bytes((data + ".evil.test").encode())
        self.check(1, *args)
        artifact.write_bytes(data.encode())
        self.check(0, *args)

    def test_missing_unsupported_and_symlinks_fail_closed(self):
        self.check(2, "--bundle", self.root)
        (self.root / "empty.bundle").touch()
        self.check(2, "--bundle", "empty.bundle")
        self.check(2, "--web", CANARY)
        self.check(2, "--bundle", ".", "--require-host", "https://" + CANARY)
        (self.root / "bad.apk").write_bytes(b"not an archive")
        self.check(2, "--bundle", "bad.apk")
        try:
            (self.root / "link.ts").symlink_to(self.root / "bad.apk")
        except OSError:
            self.skipTest("symlinks unavailable")
        self.check(2, "--web", ".")


if __name__ == "__main__":
    unittest.main()
