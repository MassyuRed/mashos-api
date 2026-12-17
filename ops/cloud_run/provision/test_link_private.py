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
        self.enterContext(patch.dict(L["BRIDGE"]["CONFIG"], normalize=lambda x: None))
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
