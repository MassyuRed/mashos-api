"""Owner cutover only. Only empty objects on the wire. No customer, event or purchase IDs."""
import base64
from hashlib import sha256
import hmac
import json
import re
import time
from urllib import request, error

KEY = "EMLIS_STRIPE_WEBHOOK_SECRET"
RENDER = "https://mashos-api.onrender.com"
WEB = "/subscription/web/webhook"
STORES = ("/subscription/webhooks/apple", "/subscription/webhooks/apple/sandbox",
          "/subscription/webhooks/google")
BODY = b"{}"


def require(ok, reason):
    if not ok:
        raise SystemExit("Emlis-STOP billing-" + reason)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def post(url, body, headers):
    # This opener never receives Google, Stripe API or Render authentication.
    opener = request.build_opener(NoRedirect())
    try:
        response = opener.open(request.Request(url, body, headers), timeout=10)
    except error.HTTPError as exc:
        response = exc
    with response:
        return response.status, response.headers, response.read(2049)


def check(fetch, url, status, detail, signature=None, *, index=1):
    headers = {"Content-Type": "application/json"}
    if signature is not None:
        headers["Stripe-Signature"] = signature
    try:
        # Only the fixed empty request may be repeated, never a payment,
        # secret write, permission change, or Cloud Run operation.
        for delay in (1, 2, 0):
            try:
                code, returned, raw = fetch(url, BODY, headers)
                if code not in (429, 502, 503, 504) or not delay:
                    break
            except (TimeoutError, ConnectionError):
                if not delay:
                    raise
            time.sleep(delay)
        require(code == status and len(raw) <= 2048
                and all(k.lower() != "location" for k in returned)
                and json.loads(raw).get("detail") == detail, f"response-{index}-http-{code}")
    except Exception:
        raise SystemExit("Emlis-STOP billing-probe") from None


def verify(base, secret, fetch=post):
    # Production callers supply only the pinned Tokyo URL or the legacy API.
    require(base == RENDER or re.fullmatch(
        r"https://emlis-api-[1-9][0-9]{4,19}\.asia-northeast1\.run\.app", base), "target")
    require(re.fullmatch(r"whsec_[!-~]+", secret), "secret")
    if base != RENDER:
        for index, path in enumerate(STORES, 1):
            check(fetch, base + path, 401, "Unauthorized webhook", index=index)
    # Both return 400. Only a matching key advances from signature failure to
    # missing event ID. The signed bytes cannot identify a payment or user.
    stamp = str(int(time.time()))
    mac = hmac.new(secret.encode(), stamp.encode() + b"." + BODY, sha256).hexdigest()
    invalid = ("1" if mac[0] == "0" else "0") + mac[1:]
    for digest, reason in ((invalid, "signature"), (mac, "event")):
        check(fetch, base + WEB, 400, {"code": "billing_" + reason + "_invalid"},
              "t=" + stamp + ",v1=" + digest, index=4 if reason == "signature" else 5)


def signing_secret(query, config, api, platform):
    # Read exactly the version the checked, still-private revision references.
    sid = platform["IMPORT"]["secret_id"]("api", KEY)
    ref = {"secret": sid, "version": "1"}
    unit, = api["template"]["containers"]
    require(config["secrets"]["api"][KEY] == ref and
            [x for x in unit["env"] if x["name"] == KEY] ==
            [{"name": KEY, "valueSource": {"secretKeyRef": ref}}], "reference")
    name = f'projects/{config["number"]}/secrets/{sid}/versions/1'
    value = query(platform["SM"] + name + ":access")
    require(value["name"] == name, "version")
    try:
        secret = base64.b64decode(value["payload"]["data"], validate=True).decode("ascii")
        require(re.fullmatch(r"whsec_[!-~]+", secret), "secret")
        return secret
    except Exception:
        raise SystemExit("Emlis-STOP billing-secret") from None
