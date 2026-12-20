"""Simulate only the dedicated GitHub provider. No credentials or network."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
M = runpy.run_path(str(HERE.parent / "access/repin.py"))
L = runpy.run_path(str(HERE / "link_private.py"))
BOOT = L["FIRST"]["boot"]
OLD, NEW, IAM = M["OLD"], M["NEW"], M["IAM"]
CFG = dict(number="123456789", project="emlis-prod-" + "a" * 16)


class Repin(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.enterContext(patch("subprocess.run", side_effect=AssertionError))
        self.enterContext(patch("time.sleep"))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch("sys.stdin.isatty", return_value=True))
        self.enterContext(patch("sys.stdout.isatty", return_value=True))
        self.enterContext(patch.dict(L["LOGGING"], target=lambda: CFG))
        self.enterContext(patch.dict(L["ADMIN"], connect=lambda c: self.query))
        setup = BOOT.Setup(CFG["project"], CFG["number"], OLD)
        self.pool = dict(name=setup.pool, displayName=BOOT.MARK, state="ACTIVE")
        self.name = setup.pool + "/providers/github"
        self.page = dict(workloadIdentityPoolProviders=[dict(name=self.name)])
        self.provider = dict(name=self.name, state="ACTIVE", oidc=dict(issuerUri=BOOT.ISSUER),
                             attributeMapping=setup.mapping, attributeCondition=setup.condition)
        self.writes, self.fault = [], None

    def query(self, url, body=None, method=None):
        if method or body:
            self.assertEqual((method, url), ("PATCH", IAM + self.name + "?updateMask=attributeCondition"))
            self.assertEqual(body, {"name": self.name, "attributeCondition": BOOT.identity(NEW)[1]})
            self.writes.append(body)
            if self.fault == "before":
                raise TimeoutError
            self.provider.update(body)
            if self.fault == "after":
                raise TimeoutError
            if self.fault == "drift":
                self.provider["description"] = "other change"
            return {"done": False}
        return deepcopy({IAM + self.pool["name"]: self.pool,
                         IAM + self.pool["name"] + "/providers?pageSize=2": self.page,
                         IAM + self.name: self.provider}[url])

    def test_one_condition_only_idempotent_on_existing_new_version(self):
        previous = deepcopy(self.provider)
        with patch("builtins.input", return_value=NEW[:12]) as prompt:
            M["run"](L, "inspect")
            prompt.assert_not_called()
            self.assertFalse(self.writes)
            M["run"](L, "apply")
            M["run"](L, "apply")
            prompt.assert_called_once()
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.provider, dict(previous, attributeCondition=
                         previous["attributeCondition"].replace(OLD, NEW)))
        for value in (*CFG.values(), BOOT.ISSUER, BOOT.OWNER):
            self.assertNotIn(value, self.output.getvalue())

    def test_unknown_policy_or_shared_pool_fails_before_prompt(self):
        with patch("builtins.input", side_effect=AssertionError):
            for obj, change in ((self.pool, dict(disabled=True)), (self.page, dict(nextPageToken="more")),
                                (self.provider, dict(attributeCondition="true")),
                                (self.provider, dict(attributeCondition=BOOT.identity("c" * 40)[1])),
                                (self.provider, dict(attributeMapping={})),
                                (self.provider, dict(actorProviders=["other"])),
                                (self.provider["oidc"], dict(allowedAudiences=["other"])),
                                (self.provider["oidc"], dict(issuerUri="https://other.invalid"))):
                with patch.dict(obj, change), self.assertRaises(SystemExit):
                    M["run"](L, "apply")
        self.assertFalse(self.writes)

    def test_expired_wrong_or_concurrent_approval(self):
        with patch("builtins.input", return_value="yes"), self.assertRaisesRegex(SystemExit, "cancelled"):
            M["run"](L, "apply")
        with patch("builtins.input", return_value=NEW[:12]), patch("time.monotonic", side_effect=[0,901]), \
                self.assertRaisesRegex(SystemExit, "expired"):
            M["run"](L, "apply")
        def conflict(prompt):
            self.provider["description"] = "someone else"
            return NEW[:12]
        with patch("builtins.input", side_effect=conflict), self.assertRaisesRegex(SystemExit, "changed"):
            M["run"](L, "apply")
        self.assertFalse(self.writes)

    def test_ambiguous_reply_never_replayed_and_unrelated_change_rejected(self):
        previous = deepcopy(self.provider)
        with patch("builtins.input", return_value=NEW[:12]):
            self.fault = "before"
            with self.assertRaisesRegex(SystemExit, "policy-inspect"):
                M["run"](L, "apply")
            self.assertEqual(len(self.writes), 1)
            self.fault = "after"
            M["run"](L, "apply")
            self.assertEqual(len(self.writes), 2)
            self.provider, self.fault = previous, "drift"
            with self.assertRaisesRegex(SystemExit, "changed"):
                M["run"](L, "apply")
            self.assertEqual(len(self.writes), 3)
