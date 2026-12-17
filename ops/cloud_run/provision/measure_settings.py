"""Admin bridge for the one-off Tokyo measurement. No job or model call here.

The caller checks the production project pin and obtains operator approval.
Only the three worker references leave this module. Never cache Render input
or infer that the contents of a previously prepared secret are still correct.
"""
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


def validate(settings):
    require(set(settings) == set(NAMES) and all(type(v) is str for v in settings.values()),
            "measure-settings")
    endpoint = settings[ENDPOINT]
    target = re.fullmatch(r"https://([a-z0-9]+-8888\.proxy\.runpod\.net)"
                          r"(?:/[A-Za-z0-9-]+)*/v1/chat/completions", endpoint)
    require(len(endpoint) <= 32768 and target and hmac.compare_digest(
        hashlib.sha256(target[1].encode("ascii")).hexdigest(), HOST_SHA256), "measure-endpoint")
    require(settings[MODEL] == "cocolon-qwen3.5-9b-natural", "measure-model")
    key = settings[KEY]
    require(24 <= len(key) <= 32768 and key.isascii() and key.isprintable()
            and " " not in key and "onrender.com" not in key.lower(), "measure-key")


def _read_worker():
    get = BRIDGE["render"]()
    # This checks all four services and their common owner before any value read.
    worker = BRIDGE["discover"](get)["worker"]
    settings = {}
    for name in NAMES:
        row = get(f"/{worker}/env-vars/{name}")
        require(isinstance(row, dict) and row.get("key") == name, "measure-source")
        settings[name] = row.get("value")
    validate(settings)
    return settings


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


def prepare(project, number, *, apply=False):
    """Read Render on every run. Without apply, return planned references only."""
    try:
        require(type(apply) is bool and re.fullmatch(r"emlis-prod-[a-f0-9]{16}", project)
                and re.fullmatch(r"[1-9][0-9]{4,19}", number), "target")
        require(set(NAMES) <= CONFIG["SOURCE_ALLOWED"]["worker"], "measure-allowlist")
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if apply:
            call = CONFIG["client"](CONFIG["admin_token"](project, number), number)
        settings = _read_worker()
        if not apply:
            return {name: {"secret": "emlis-worker-" + name.lower().replace("_", "-"),
                           "version": "1"} for name in NAMES}
        return _ensure(call, project, number, settings)
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("Emlis-STOP interrupted") from None
    except Exception:
        raise SystemExit("Emlis-STOP measure-settings") from None
