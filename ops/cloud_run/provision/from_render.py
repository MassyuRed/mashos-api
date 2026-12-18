"""One-time local bridge. Run with python3 -IB from_render.py in a private Cloud Shell.

Use a temporary Render API key limited to the intended workspace: Services Read
and Environment variables and secret files Read. Revoke it after use. No key,
source value, or file content is accepted on the command line. Only direct
service settings are supported. No environment groups or filesystem fallback.

Pass --project ID --number NUMBER --out refs.json --api-origin URL
--cors-origins URL[,URL] --google-audience endpoint|origin|keep.
The default reads Render and validates in a private pipe only. --apply lets
the adjacent import_secrets.py write to the verified Google project. This does
not change Render or the Pub/Sub subscription. Its OIDC audience must match.
"""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import resource
import runpy
import subprocess
import sys
import time
from urllib import error, request
from urllib.parse import urlencode
import warnings

IMPORTER = Path(__file__).resolve().with_name("import_secrets.py")
CONFIG = runpy.run_path(str(IMPORTER))
require = CONFIG["require"]
SERVICES = {
    "api": ("mashos-api", "web_service"),
    "worker": ("mashos-astor-worker", "background_worker"),
    "push": ("report-distribution-push", "cron_job"),
    "daily": ("daily-rollover", "cron_job"),
}
# This is a destination policy, never a portable development setting.
# A verified Sandbox purchase is independent of either verification bypass.
BYPASS = "COCOLON_IAP_ALLOW_UNVERIFIED"
BYPASS_USERS = BYPASS + "_USER_IDS"
API = "COCOLON_IAP_PUBLIC_API_BASE_URL"
CORS = "MYMODEL_CORS_ORIGINS"
AUDIENCE = "COCOLON_IAP_GOOGLE_PUBSUB_AUDIENCE"
FILES = {CONFIG["FCM"], CONFIG["APPLE_KEY"], CONFIG["GOOGLE_KEY"]}
BASE = "https://api.render.com/v1/services"


def inputs(args):
    require(re.fullmatch(r"emlis-prod-[a-f0-9]{16}", args.project)
            and re.fullmatch(r"[1-9][0-9]{4,19}", args.number), "target")
    require(args.api_origin in ("https://api.emlis.app",
            f"https://emlis-api-{args.number}.asia-northeast1.run.app"), "api-origin")
    origins = args.cors_origins.split(",")
    require(len(origins) == len(set(origins)) and all(
        CONFIG["origin"](s) and not s.endswith("/") and "onrender.com" not in s
        for s in origins), "cors-origins")
    require(not args.apply or not os.path.lexists(args.out), "output-exists")
    settings = {API: args.api_origin, CORS: args.cors_origins}
    if args.google_audience != "keep":
        settings[AUDIENCE] = args.api_origin + (
            "/subscription/webhooks/google" if args.google_audience == "endpoint" else "")
    return settings


def render():
    # getpass must never degrade to echoing or accepting input from a pipe.
    require(sys.stdin.isatty() and sys.stderr.isatty(), "private-terminal")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        key = getpass.getpass("Render API key (hidden): ")
    require(key.isascii() and key.isprintable() and key and not any(c.isspace() for c in key),
            "render-key")
    return service_reader(key)


def service_reader(key):
    opener = request.build_opener(CONFIG["NoRedirect"]())

    def get(path):
        req = request.Request(BASE + path, headers={"Accept": "application/json"}, method="GET")
        req.add_unredirected_header("Authorization", "Bearer " + key)
        for attempt in range(3):
            try:
                with opener.open(req, timeout=30) as reply:
                    require(reply.status == 200 and reply.geturl() == req.full_url,
                            "render-response")
                    data = reply.read(1024 * 1024 + 1)
                    require(len(data) <= 1024 * 1024, "render-size")
                    return json.loads(data, object_pairs_hook=CONFIG["unique"])
            except error.HTTPError as exc:
                exc.close()
                if exc.code == 429 and attempt < 2:
                    time.sleep(30)
                    continue
                if exc.code == 404 and "/secret-files/" in path:
                    raise SystemExit("Emlis-STOP render-direct-file-missing") from None
                raise SystemExit("Emlis-STOP render-http-" + str(exc.code)) from None
    return get


def discover(get):
    # https://api-docs.render.com/reference/list-services
    ids, owners = {}, set()
    for role, (name, kind) in SERVICES.items():
        rows = get("?" + urlencode({"name": name, "type": kind,
                                    "includePreviews": "false", "limit": "2"}))
        require(isinstance(rows, list) and len(rows) == 1, "render-match-" + role)
        service = rows[0]["service"]
        sid = service["id"]
        prefix = "crn-" if kind == "cron_job" else "srv-"
        require(re.fullmatch(prefix + r"[a-z0-9]+", sid) and service["name"] == name
                and service["type"] == kind and service["suspended"] == "not_suspended"
                and service["repo"].removesuffix(".git") == "https://github.com/MassyuRed/mashos-api"
                and service["ownerId"], "render-service-" + role)
        ids[role] = sid
        owners.add(service["ownerId"])
    require(len(owners) == 1 and len(set(ids.values())) == 4, "render-workspace")
    return ids


def collect(get, overrides, *, stage=False):
    # https://api-docs.render.com/reference/retrieve-env-var
    # https://api-docs.render.com/reference/retrieve-secret-file
    allowed = CONFIG["selected"](source=True) if stage else CONFIG["SOURCE_ALLOWED"]
    require(BYPASS in allowed["api"] and not any(BYPASS_USERS in keys for keys in allowed.values())
            and not {BYPASS, BYPASS_USERS}.intersection(overrides), "purchase-policy")
    ids = discover(get)
    result = {}
    for role, sid in ids.items():
        values = {**overrides, BYPASS: "false"} if role == "api" else {}
        for name in sorted(allowed[role] - values.keys()):
            var = get(f"/{sid}/env-vars/{name}")
            require(var.get("key") == name and isinstance(var.get("value"), str),
                    "render-env-" + role + "-" + name)
            value = var["value"]
            if name in FILES:
                # Render supports secret file basenames and /etc/secrets/<name>.
                match = re.fullmatch(r"(?:/etc/secrets/)?([a-zA-Z0-9_][a-zA-Z0-9_.-]{0,254})", value)
                require(match, "render-file-path-" + role + "-" + name)
                filename = match.group(1)
                file = get(f"/{sid}/secret-files/{filename}")
                require(file.get("name") == filename and isinstance(file.get("content"), str)
                        and file["content"].strip(), "render-file-" + role + "-" + name)
                value = file["content"]
            values[name] = value
        result[role] = values
    require("onrender.com" not in result["api"][AUDIENCE].lower(), "google-audience")
    return json.dumps(result, ensure_ascii=False).encode()


def transfer(args, payload):
    # subprocess.run(input=...) creates a private OS pipe to the fixed importer.
    # Never print child output verbatim, even on an unexpected failure.
    command = [sys.executable, "-IB", str(IMPORTER), "--project", args.project,
               "--number", args.number, "--out", args.out]
    if args.apply:
        command.append("--apply")
    lock = getattr(args, "link_lock", None)
    if lock is not None:
        command.append("--private-link")
    proc = subprocess.run(command, input=payload, capture_output=True, close_fds=True,
                          pass_fds=() if lock is None else (lock,))
    marker = "Emlis-SECRETS-READY" if args.apply else "Emlis-SECRET-INPUT-CHECKED"
    require(proc.returncode == 0 and proc.stdout.strip() == marker.encode(),
            "secret-import-review" if args.apply else "secret-input")
    print(marker)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for name in ("project", "number", "out", "api-origin", "cors-origins"):
        cli.add_argument("--" + name, required=True)
    cli.add_argument("--google-audience", choices=("endpoint", "origin", "keep"), required=True)
    cli.add_argument("--apply", action="store_true")
    args = cli.parse_args()
    overrides = inputs(args)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    payload = collect(render(), overrides)
    CONFIG["normalize"](payload)
    transfer(args, payload)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit("Emlis-STOP interrupted") from None
    except Exception:
        raise SystemExit("Emlis-STOP render-input") from None
