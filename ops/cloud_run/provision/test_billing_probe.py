"""Offline checks of the empty pre-cutover requests, including negative responses."""
import hashlib
import hmac
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
B = runpy.run_path(str(HERE / "billing_probe.py"))
TOKYO = "https://emlis-api-1234567890.asia-northeast1.run.app"
SECRET = "whsec_fixture"


class Billing(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.enterContext(patch("time.sleep"))
        self.calls = []

    def reply(self, url, body, headers):
        self.calls.append(url)
        self.assertNotIn(SECRET, str(headers) + url)
        self.assertEqual(body, b"{}")
        self.assertEqual(set(headers), {"Content-Type", "Stripe-Signature"})
        parts = dict(item.split("=") for item in headers["Stripe-Signature"].split(","))
        digest = hmac.new(SECRET.encode(), parts["t"].encode() + b"." + body, hashlib.sha256).hexdigest()
        error = "event" if digest == parts["v1"] else "signature"
        return 400, {}, json.dumps({"detail": {"code": "billing_" + error + "_invalid"}}).encode()

    def test_legacy_key_must_match(self):
        B["verify"](B["RENDER"], SECRET, self.reply)
        self.assertEqual(self.calls, [B["RENDER"] + B["WEB"]] * 2)
        with self.assertRaisesRegex(SystemExit, "billing-response"):
            B["verify"](B["RENDER"], SECRET + "x", self.reply)

    def test_temporary_failure_only_repeats_empty_request(self):
        responses = iter([TimeoutError(), 503])
        def fetch(*args):
            result = next(responses, None)
            if isinstance(result, Exception):
                raise result
            return (result, {}, b"") if result else self.reply(*args)
        client = Mock(side_effect=fetch)
        B["verify"](B["RENDER"], SECRET, client)
        self.assertEqual(client.call_count, 4)
        self.assertEqual([x.args for x in client.call_args_list[:3]], [client.call_args_list[0].args] * 3)

    def test_forbidden_origins_do_not_receive_signatures(self):
        for url in [TOKYO + ".example.com", TOKYO + "/x", B["RENDER"] + "@example.com", "http://example.org"]:
            fetch = Mock()
            with self.assertRaisesRegex(SystemExit, "billing-target"):
                B["verify"](url, SECRET, fetch)
            fetch.assert_not_called()

    def test_redirect_unexpected_success_and_different_error_are_not_accepted(self):
        good = b'{"detail":"Unauthorized webhook"}'
        for answer in [(401, {"Location": "/other"}, good), (200, {}, good), (403, {}, good),
                       (401, {}, b'{"detail":"bad"}'), (401, {}, good + b" " * 2048)]:
            fetch = Mock(return_value=answer)
            with self.assertRaisesRegex(SystemExit, "billing-response"):
                B["verify"](TOKYO, SECRET, fetch)
            self.assertEqual(fetch.call_count, 1)


if __name__ == "__main__":
    unittest.main()
