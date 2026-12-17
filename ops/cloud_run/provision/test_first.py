from contextlib import redirect_stdout
from pathlib import Path
import hashlib
import io
import runpy
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
F = runpy.run_path(str(HERE / "first.py"))
T = runpy.run_path(str(HERE / "test_create.py"))
ID, NUMBER = T["ID"], T["NUM"]
PIN = hashlib.sha256((NUMBER + ":" + ID).encode()).hexdigest()


class First(unittest.TestCase):
    def setUp(self):
        self.cloud = T["Cloud"]()
        self.enterContext(patch.dict(F["PROJECT"], discover=lambda: ("val", ID, NUMBER), billing=lambda p: "same"))
        self.enterContext(patch.dict(F["P"], connect=lambda config: self.cloud.query))
        self.setup = self.enterContext(patch.object(F["boot"], "Setup"))
        self.enterContext(patch("sys.stdin.isatty", return_value=True))
        self.answer = self.enterContext(patch("builtins.input", return_value="yes"))
        self.out = self.enterContext(redirect_stdout(io.StringIO()))

    def test_only_verified_resources_allow_binding(self):
        self.cloud.reject = "emlis-api"
        with self.assertRaises(SystemExit):
            F["install"](T["IMAGES"], PIN)
        self.assertFalse(self.cloud.existing)
        self.assertEqual(self.setup.return_value.run.call_count, 1)
        self.cloud.reject = ""
        for _ in range(2):
            F["install"](T["IMAGES"], PIN)
        self.assertEqual(len(self.cloud.existing), 4)
        self.assertIn("Emlis-PRIVATE-BOUND", self.out.getvalue())
        self.assertNotIn(ID, self.out.getvalue())
        self.assertEqual(self.setup.return_value.run.call_count, 5)

    def test_no_other_project_no_unattended_run(self):
        with self.assertRaisesRegex(SystemExit, "wrong-project"):
            F["install"](T["IMAGES"], "0"*64)
        self.answer.assert_not_called()
        self.answer.return_value = "no"
        with self.assertRaisesRegex(SystemExit, "cancelled"):
            F["install"](T["IMAGES"], PIN)
        self.assertFalse(self.cloud.calls)
        self.setup.assert_not_called()
