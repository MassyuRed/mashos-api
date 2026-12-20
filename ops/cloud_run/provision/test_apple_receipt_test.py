"""No external connections. Disposable application identity and temporary files."""
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
A = runpy.run_path(str(HERE / "apple_receipt_test.py"))


class AppleReceipt(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.call = A["probe_route"]

    def test_targets_and_replay(self):
        for env, host in (("sandbox","api.storekit-sandbox.apple.com"), ("production","api.storekit.apple.com")):
            fetch = Mock(side_effect=[{"testNotificationToken":"xyz="}, {},
                                      {"sendAttempts":[{"sendAttemptResult":"SUCCESS"}]}])
            self.assertEqual(self.call(self.root, env, "fake", fetch, lambda _: None), "success")
            self.assertEqual(self.call(self.root, env, "fake", fetch, lambda _: None), "inspect-existing")
            base = "https://" + host + "/inApps/v1/notifications/test"
            self.assertEqual([c.args for c in fetch.call_args_list], [
                ("POST",base,"fake"),("GET",base+"/xyz%3D","fake"),("GET",base+"/xyz%3D","fake")])
        self.assertTrue(all(p.read_bytes() == b"" for p in self.root.iterdir()))

    def test_transport(self):
        fetch = Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            self.call(self.root, "production", "fake", fetch)
        self.assertEqual(self.call(self.root, "production", "fake", fetch), "inspect-existing")
        self.assertEqual(fetch.call_count, 1)
        self.assertIsNone(A["LocalOnly"]().redirect_request(None,None,None,None,None,"https://invalid/"))

    def test_auth_error_at_request_is_not_delivery_failure(self):
        from urllib.error import HTTPError
        fetch = Mock(side_effect=HTTPError("https://example.invalid",401,"private",None,None))
        self.assertEqual(self.call(self.root,"production","fake",fetch), "request-http-401")
        self.assertEqual(self.call(self.root,"production","fake",fetch), "inspect-existing")
        fetch.assert_called_once()

    def test_no_echo(self):
        fetch = Mock(side_effect=[{"testNotificationToken":"../bad"}, {"testNotificationToken":"ref"},
                                  {"firstSendAttemptResult":"unknown-provider-response"}])
        self.assertEqual(self.call(self.root, "production", "fake", fetch), "inspect-receipt")
        self.assertEqual(self.call(self.root, "sandbox", "fake", fetch, lambda _:None), "inspect-delivery")

    def test_pinned_references(self):
        self.assertEqual(json.loads((HERE / "first.json").read_text())["target_hash"], A["PIN"])
        original = A["configured"].__globals__
        names = ["COCOLON_IAP_APPLE_" + x for x in ("APP_ID","BUNDLE_ID","ISSUER_ID","KEY_ID","PRIVATE_KEY_FILE")]
        settings = {name: {"secret":"emlis-api-"+name.lower().replace("_","-"),"version":"1"} for name in names}
        cfg = {"project":"test","number":"1234","secrets":{"api":settings}}
        path = self.root / "refs.json"
        path.write_text(json.dumps(cfg))
        os.chmod(path, 0o600)
        def read(method,url,auth):
            self.assertEqual((method,auth), ("GET","mock"))
            self.assertTrue(url.startswith("https://secretmanager.googleapis.com/v1/projects/1234/secrets/"))
            data = b"6757227422" if "apple-app-id" in url else b"placeholder"
            return {"name":url.split("/v1/")[1].split(":")[0],"payload":{"data":base64.b64encode(data)}}
        with patch("subprocess.run",return_value=Mock(returncode=0,stdout=b"mock")) as proc:
            with self.assertRaises(SystemExit):
                A["configured"](self.root)
            proc.assert_not_called()
            with patch.dict(original,PIN=hashlib.sha256(b"1234:test").hexdigest(),query=read):
                with self.assertRaisesRegex(SystemExit, "apple-bundle"):
                    A["configured"](self.root)
                proc.reset_mock()
                with patch.dict(original,BUNDLE_PIN=hashlib.sha256(b"placeholder").hexdigest()):
                    self.assertEqual(len(A["configured"](self.root)),5)
                settings[names[-1]]["version"]="latest"
                path.write_text(json.dumps(cfg))
                with self.assertRaises(SystemExit):
                    A["configured"](self.root)
                proc.assert_called_once()

    @unittest.skipUnless(importlib.util.find_spec("cryptography"),"Cloud Shell dependency")
    def test_short_lived(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key = ec.generate_private_key(ec.SECP256R1())
        pem = key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        jwt = A["token"]({"ISSUER_ID":"example","BUNDLE_ID":"test.example","KEY_ID":"test","PRIVATE_KEY_FILE":pem})
        header, body, signature = [base64.urlsafe_b64decode(p + "=" * (-len(p)%4)) for p in jwt.split(".")]
        claims = json.loads(body)
        self.assertEqual(json.loads(header)["alg"],"ES256")
        self.assertEqual((claims["bid"],claims["exp"]-claims["iat"],len(signature)),("test.example",300,64))
