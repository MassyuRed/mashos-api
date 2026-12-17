"""Admin bridge for the one-off Tokyo measurement. No job or model call here.

The caller checks the production project pin and obtains operator approval.
Only the three worker references leave this module. Recheck pinned worker
secrets before opening a temporary source session. Never cache Render input.
"""
import base64
import hashlib
import hmac
from pathlib import Path
import re
import resource
import runpy

BRIDGE = runpy.run_path(str(Path(__file__).resolve().with_name("from_render.py")))
CONFIG = BRIDGE["CONFIG"]
require = CONFIG["require"]
ENDPOINT = "EMLIS_NATURAL_REPLY_ENDPOINT"
MODEL = "EMLIS_NATURAL_REPLY_MODEL"
KEY = "EMLIS_NATURAL_REPLY_API_KEY"
NAMES = (ENDPOINT, MODEL, KEY)
HOST_SHA256 = "10d813b07342c17c00a6fa090779d70c4f5801e7a098dc93e971120a55f85c32"


def _validate(settings):
    require(set(settings) <= set(NAMES) and all(type(v) is str for v in settings.values()),
            "measure-settings")
    if ENDPOINT in settings:
        endpoint = settings[ENDPOINT]
        target = re.fullmatch(r"https://([a-z0-9]+-8888\.proxy\.runpod\.net)"
                              r"(?:/[A-Za-z0-9-]+)*/v1/chat/completions", endpoint)
        require(len(endpoint) <= 32768 and target and hmac.compare_digest(
            hashlib.sha256(target[1].encode("ascii")).hexdigest(), HOST_SHA256), "measure-endpoint")
    if MODEL in settings:
        require(settings[MODEL] == "cocolon-qwen3.5-9b-natural", "measure-model")
    if KEY in settings:
        key = settings[KEY]
        require(24 <= len(key) <= 32768 and key.isascii() and key.isprintable()
                and " " not in key and "onrender.com" not in key.lower(), "measure-key")


def validate(settings):
    require(set(settings) == set(NAMES), "measure-settings")
    _validate(settings)


def _read_worker(get):
    # This checks all four services and their common owner before any value read.
    worker = BRIDGE["discover"](get)["worker"]
    settings = {}
    for name in NAMES:
        row = get(f"/{worker}/env-vars/{name}")
        require(isinstance(row, dict) and row.get("key") == name, "measure-source")
        settings[name] = row.get("value")
    validate(settings)
    return settings


def _references():
    return {name: {"secret": "emlis-worker-" + name.lower().replace("_", "-"),
                   "version": "1"} for name in NAMES}


def _registered(call, project, number):
    """Only missing secret resources may trigger authentication to the source."""
    settings = {}
    expected = [{"role": CONFIG["ACCESSOR"], "members": [
        f"serviceAccount:emlis-worker@{project}.iam.gserviceaccount.com"]}]
    for name, ref in _references().items():
        path = "/" + ref["secret"]
        full = "projects/" + number + "/secrets" + path
        info = call(path, optional=True)
        if info is None:
            continue
        require(info.get("name") == full and info.get("replication") == CONFIG["REPLICA"]
                and info.get("labels") == {"emlis": "production", "role": "worker"}, "secret-identity")
        policy = call(path + ":getIamPolicy?options.requestedPolicyVersion=3")
        require(policy.get("bindings") == expected, "unexpected-access")
        versions = call(path + "/versions?pageSize=2")
        rows = versions.get("versions")
        require(not versions.get("nextPageToken") and isinstance(rows, list) and len(rows) == 1
                and rows[0].get("name") == full + "/versions/1" and rows[0].get("state") == "ENABLED",
                "unexpected-version")
        response = call(path + "/versions/1:access")
        require(response.get("name", full + "/versions/1") == full + "/versions/1", "unexpected-version")
        payload = response["payload"]["data"]
        require(type(payload) is str, "measure-settings")
        settings[name] = base64.b64decode(payload, validate=True).decode("utf-8")
    # Validate even partial imports. A bad existing secret must stop the entire
    # operation without opening a source session or attempting a repair.
    _validate(settings)
    return len(settings) == len(NAMES)


class _NeedsWrite(Exception):
    pass


def _ensure(call, project, number, settings):
    # Run the importer's exact identity, policy, version and byte checks before
    # allowing *any* writes. A conflict in the last secret must stop the batch.
    def read_only(path, body=None, optional=False):
        if body is not None:
            raise _NeedsWrite
        return call(path, optional=optional)

    def provision(client, name):
        return CONFIG["provision"](client, project, number, "worker", name, settings[name])

    refs = {}
    for name in NAMES:
        try:
            refs[name] = provision(read_only, name)
        except _NeedsWrite:
            pass
    for name in NAMES:
        if name not in refs:
            refs[name] = provision(call, name)
    return refs


def prepare(project, number, *, apply=False, source=None):
    """A supplied context factory is entered only when a worker secret is absent."""
    try:
        require(type(apply) is bool and re.fullmatch(r"emlis-prod-[a-f0-9]{16}", project)
                and re.fullmatch(r"[1-9][0-9]{4,19}", number), "target")
        require(set(NAMES) <= CONFIG["SOURCE_ALLOWED"]["worker"], "measure-allowlist")
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if apply or source is not None:
            call = CONFIG["client"](CONFIG["admin_token"](project, number), number)
        if source is None:
            settings = _read_worker(BRIDGE["render"]())
        else:
            if _registered(call, project, number):
                return _references()
            with source() as get:
                settings = _read_worker(get)
        if not apply:
            return _references()
        return _ensure(call, project, number, settings)
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("Emlis-STOP interrupted") from None
    except Exception:
        raise SystemExit("Emlis-STOP measure-settings") from None
