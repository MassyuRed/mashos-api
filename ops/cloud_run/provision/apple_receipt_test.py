"""One transfer check from the project owner's Cloud Shell, never a deployment step."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
from urllib import request, error, parse

PIN = "46cff8653b1d71a305a95868ed6a96dea52103f2bcb2c1fe696b86a3e1e2b355"
# Bundle on all 15 processed, signed Apple notifications before this switch.
BUNDLE_PIN = "6c6ace822fe1422f84533c0ccfd7f9be681b73b50dee692a31fe452575b3af95"
ROOT = Path.home() / ".emlis-production"
HOSTS = {"sandbox": "api.storekit-sandbox.apple.com", "production": "api.storekit.apple.com"}
PATH = "/inApps/v1/notifications/test"
PREFIX = "COCOLON_IAP_APPLE_"


def check(condition, reason):
    if not condition:
        raise SystemExit("Emlis-STOP apple-" + reason)


class LocalOnly(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def query(method, url, bearer):
    opener = request.build_opener(request.ProxyHandler({}), LocalOnly())
    headers = {"Authorization": "Bearer " + bearer, "Accept": "application/json"}
    req = request.Request(url, method=method, headers=headers)
    with opener.open(req, timeout=20) as response:
        check(response.status == 200 and response.url == url, "response")
        return json.loads(response.read(131072))


def configured(root):
    for path, kind in ((root, stat.S_ISDIR), (root / "refs.json", stat.S_ISREG)):
        info = path.lstat()
        check(kind(info.st_mode) and info.st_uid == os.getuid() and info.st_mode & 0o077 == 0, "file")
    cfg = json.loads((root / "refs.json").read_bytes())
    number, project = cfg["number"], cfg["project"]
    check(hashlib.sha256((number + ":" + project).encode()).hexdigest() == PIN, "project")
    names = {}
    for field in ("APP_ID", "BUNDLE_ID", "ISSUER_ID", "KEY_ID", "PRIVATE_KEY_FILE"):
        name = PREFIX + field
        sid = "emlis-api-" + name.lower().replace("_", "-")
        check(cfg["secrets"]["api"][name] == {"secret": sid, "version": "1"}, "ref")
        names[field] = f"projects/{number}/secrets/{sid}/versions/1"
    cmd = ["gcloud", "auth", "print-access-token", "--quiet", "--project=" + project]
    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=90,
                          env=dict(os.environ, CLOUDSDK_CORE_LOG_HTTP="false",
                                   CLOUDSDK_CORE_DISABLE_FILE_LOGGING="true"))
    check(not proc.returncode and proc.stdout.strip(), "auth")
    auth = proc.stdout.decode("ascii").strip()
    values = {}
    for field, name in names.items():
        result = query("GET", "https://secretmanager.googleapis.com/v1/" + name + ":access", auth)
        check(result.get("name") == name, "version")
        values[field] = base64.b64decode(result["payload"]["data"], validate=True).decode("ascii").strip()
        if field == "APP_ID":
            check(values[field] == "6757227422", "app")
        if field == "BUNDLE_ID":
            check(hashlib.sha256(values[field].encode()).hexdigest() == BUNDLE_PIN, "bundle")
    return values


def token(values):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, utils
    key = serialization.load_pem_private_key(values["PRIVATE_KEY_FILE"].encode("ascii"), password=None)
    check(isinstance(key, ec.EllipticCurvePrivateKey) and key.curve.name == "secp256r1", "type")
    def encode(data):
        return base64.urlsafe_b64encode(data).rstrip(b"=")
    now = int(time.time())
    header = {"alg": "ES256", "kid": values["KEY_ID"], "typ": "JWT"}
    body = {"iss": values["ISSUER_ID"], "iat": now, "exp": now + 300,
            "aud": "appstoreconnect-v1", "bid": values["BUNDLE_ID"]}
    msg = b".".join(encode(json.dumps(obj, separators=(",", ":")).encode()) for obj in (header, body))
    signature = utils.decode_dss_signature(key.sign(msg, ec.ECDSA(hashes.SHA256())))
    return (msg + b"." + encode(b"".join(n.to_bytes(32, "big") for n in signature))).decode("ascii")


def probe_route(root, env, bearer, fetch=query, pause=time.sleep):
    base = "https://" + HOSTS[env] + PATH
    # Reserve before POST. Do not replay if the reply or the status read is lost.
    marker = root / ("apple-check-20261220-" + env)
    try:
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return "inspect-existing"
    os.close(fd)
    try:
        result = fetch("POST", base, bearer)
    except error.HTTPError as exc:
        return "request-http-" + str(exc.code)
    ref = result.get("testNotificationToken")
    if not isinstance(ref, str) or not re.fullmatch(r"[a-zA-Z0-9_+=/-]{1,1024}", ref):
        return "inspect-receipt"
    url = base + "/" + parse.quote(ref, safe="")
    for seconds in (3, 5, 8):
        pause(seconds)
        item = fetch("GET", url, bearer)
        attempts = item.get("sendAttempts") or []
        state = (attempts[-1].get("sendAttemptResult") if attempts else item.get("firstSendAttemptResult"))
        if state == "SUCCESS":
            return "success"
        if state:
            return "inspect-delivery"
    return "inspect-pending"


def main():
    check(sys.argv[1:] == ["--test-apple"] and sys.stdin.isatty(), "terminal")
    try:
        import cryptography  # Verify availability before reading the five settings.
        bearer = token(configured(ROOT))
    except ImportError:
        raise SystemExit("Emlis-STOP apple-library") from None
    except Exception:
        raise SystemExit("Emlis-STOP apple-setup") from None
    for env in HOSTS:
        try:
            status = probe_route(ROOT, env, bearer)
        except error.HTTPError as ex:
            status = "status-http-" + str(ex.code)
        except Exception:
            status = "inspect-transport"
        print("Emlis-APPLE", env, status, flush=True)


if __name__ == "__main__":
    main()
