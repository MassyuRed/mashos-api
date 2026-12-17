"""One interactive, owner-only change to the Tokyo API network boundary."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import resource
import runpy
import sys
import time
from urllib import request, error

HERE = Path(__file__).resolve().parent
L = runpy.run_path(str(HERE / "link_private.py"))
G, A, require = L["LOGGING"], L["ADMIN"], L["require"]
P = A["P"]
INTERNAL = "INGRESS_TRAFFIC_INTERNAL_ONLY"
EXTERNAL = "INGRESS_TRAFFIC_ALL"
MASK = "?updateMask=ingress,invokerIamDisabled"
ROUTES = {
    200: ("/healthz", "/app/bootstrap"),
    401: ("/ranking/emotions", "/ranking/emotions/self", "/nexus/emotion-ranking",
          "/piece/library", "/account/web-push/config", "/emotion/piece/history"),
    410: ("/ranking/input_count", "/profile-create/questions", "/mymodel/qna/discoveries/history"),
}


def origin(config):
    return f"https://emlis-api-{config['number']}.asia-northeast1.run.app"


def anonymous(url, method, headers):
    # Never use the authenticated control-plane client here. No redirect, cookies or tokens.
    opener = request.build_opener(P["NoRedirect"]())
    try:
        response = opener.open(request.Request(url, headers=headers, method=method), timeout=8)
    except error.HTTPError as exc:
        response = exc
    with response:
        return response.status, response.headers, response.read(65537)


def probe(base, origins, fetch=anonymous):
    for status, paths in ROUTES.items():
        for path in paths:
            for count in range(6):
                code, headers, data = fetch(base + path, "GET", {})
                if path != "/healthz" or code not in (403, 404, 503) or count == 5:
                    break
                time.sleep(2)
            require(code == status and len(data) <= 65536 and "location" not in headers
                    and b"onrender.com" not in data.lower(), "external-response")
            payload = json.loads(data)
            require(isinstance(payload, dict) and payload, "external-json")
            if path == "/healthz":
                require(payload.get("status") == "ok", "external-health")
            if path == "/app/bootstrap":
                require(isinstance(payload.get("feature_flags"), dict), "external-bootstrap")
    keys = {"authorization", "content-type", "x-platform", "idempotency-key"}
    for site in [*origins, "https://outside.invalid"]:
        hdr = {"Origin": site, "Access-Control-Request-Method": "POST",
               "Access-Control-Request-Headers": ", ".join(sorted(keys))}
        code, headers, _ = fetch(base + "/emotion/submit", "OPTIONS", hdr)
        allowed = headers.get("access-control-allow-origin")
        require("location" not in headers, "external-redirect")
        if site in origins:
            require(code == 200 and allowed == site and
                    keys <= {k.strip().lower() for k in headers["access-control-allow-headers"].split(",")}
                    and "POST" in headers["access-control-allow-methods"].split(", "), "external-web")
        else:
            require(code == 403 and allowed is None, "external-origin")


def identity(config, doc):
    endpoint = A["endpoint"](config, "api").removeprefix(P["RUN"])
    require(doc["name"] in (endpoint, endpoint.replace(config["project"], config["number"], 1))
            and doc.get("uid") and doc.get("etag") and not doc.get("deleteTime")
            and doc["labels"].get("emlis") == "production"
            and doc["labels"].get("emlis-role") == "api", "api-identity")
    return doc


def closed(doc):
    return doc["ingress"] == INTERNAL and doc.get("invokerIamDisabled", False) is False


def apply(query, config, before, opening):
    url = A["endpoint"](config, "api")
    body = {"name": before["name"], "etag": before["etag"], "invokerIamDisabled": opening,
            "ingress": EXTERNAL if opening else INTERNAL}
    op = query(url + MASK, body, "PATCH")
    P["wait"](query, op, config["project"], config["number"])
    after = identity(config, query(url))
    require(after["uid"] == before["uid"] and after["etag"] != before["etag"]
            and not after.get("reconciling") and after["generation"] == after["observedGeneration"]
            and after["ingress"] == body["ingress"]
            and after.get("invokerIamDisabled", False) is opening, "api-change-unknown")
    return after


def close(query, config, expected=None):
    # Emergency closure must also work after the first scheduled executions,
    # on a broken revision, or when the logging configuration has drifted.
    current = identity(config, query(A["endpoint"](config, "api")))
    if expected:
        require(current["uid"] == expected["uid"] and current["etag"] == expected["etag"],
                "api-changed")
    if not closed(current):
        apply(query, config, current, False)


def ready(query, config, images, limit):
    require(1 <= A["checked_limit"](limit) <= A["OPEN_LIMIT"], "initial-concurrency-bridge")
    docs = A["inspect"](query, config, P["plan"](config, images), {"api", "worker"}, limit)
    doc = identity(config, docs["api"])
    require(closed(doc) and not doc.get("defaultUriDisabled") and not doc.get("iapEnabled")
            and origin(config) in [doc.get("uri"), *(doc.get("urls") or [])], "api-not-closed")
    state, _, (api, *_) = G["inspect"](query, config)
    require(state == "enabled" and (api["uid"], api["etag"]) == (doc["uid"], doc["etag"]),
            "api-logging")
    return [(r, d["uid"], d["etag"]) for r, d in sorted(docs.items())], doc


def expose(query, config, images, limit, origins, confirm, check=probe):
    snapshot, _ = ready(query, config, images, limit)
    confirm()
    again, before = ready(query, config, images, limit)
    require(again == snapshot, "api-changed")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    secret = L["BILLING"]["signing_secret"](query, config, before, P)
    # If the result of the mutation is ambiguous do not issue another write blindly.
    try:
        after = apply(query, config, before, True)
    except (Exception, SystemExit, KeyboardInterrupt):
        raise SystemExit("Emlis-STOP inspect-api-access") from None
    try:
        require(after["latestReadyRevision"] == before["latestReadyRevision"]
                and after["template"] == before["template"], "api-revision")
        A["R"]["ready"]("api", after)
        check(origin(config), origins)
        L["BILLING"]["verify"](origin(config), secret)
        del secret
        state, _, (api, *_) = G["inspect"](query, config)
        require(state == "enabled" and (api["uid"], api["etag"]) == (after["uid"], after["etag"]),
                "api-changed")
    except (Exception, SystemExit, KeyboardInterrupt):
        try:
            close(query, config, after)
        except (Exception, SystemExit, KeyboardInterrupt):
            raise SystemExit("Emlis-STOP inspect-api-access") from None
        raise SystemExit("Emlis-STOP api-probe-closed") from None


def confirm(action):
    if action == "open":
        print("東京の受付をインターネットから接続可能にします。URLを知る人は誰でも接続できます。")
        print("購入情報を含まない空の通知で、Apple・Google Playの拒否とStripeの署名照合を確認します。")
        print("本人認証はアプリで行い、販売、他の3処理、配布先は変更しません。")
        print("取扱条件、切替の承認、旧担当停止、DB、復旧先を確認し、ほかの更新を停止してください。")
    else:
        print("東京の受付を内部限定に戻します。端末と決済通知からの新規接続が止まります。")
    require(input("適用する場合は " + action + " を入力してください。\n").strip() == action, "cancelled")


def checked_refs(config, args):
    require(args.initial_concurrency and args.cors_origins and args.google_audience, "destinations")
    private = Path.home() / ".emlis-production"
    require(private.resolve() == private and private.stat().st_uid == os.getuid()
            and private.stat().st_mode & 0o077 == 0, "private-directory")
    for filename in ("refs.json", "destinations.sha256"):
        L["private_file"](private / filename, "private-file")
    refs = L["load"](private / "refs.json")
    require(all(refs[k] == config[k] for k in ("project", "number")), "ref-target")
    args.api_origin, args.project, args.number, args.apply = origin(config), config["project"], config["number"], False
    overrides = L["BRIDGE"]["inputs"](args)
    binding = sha256(json.dumps([args.project, args.number, args.google_audience, overrides],
                                sort_keys=True).encode()).hexdigest()
    require((private / "destinations.sha256").read_bytes() == binding.encode(), "destination-mismatch")
    print("東京の受付", args.api_origin, "Web", args.cors_origins)
    return refs


def main(argv=None):
    cli = argparse.ArgumentParser(allow_abbrev=False)
    cli.add_argument("action", nargs="?", choices=("inspect", "close", "open"))
    cli.add_argument("--initial-concurrency", type=int)
    cli.add_argument("--cors-origins")
    cli.add_argument("--google-audience", choices=("endpoint", "origin", "keep"))
    args = cli.parse_args(argv)
    if not args.action:
        print("Emlis-OFFLINE no cloud access")
        return
    require(sys.stdin.isatty() and sys.stdout.isatty(), "private-terminal")
    config = G["target"]()
    query = A["connect"](config)
    if args.action != "open":
        doc = identity(config, query(A["endpoint"](config, "api")))
        if args.action == "inspect" or closed(doc):
            print("Emlis-API-INTERNAL" if closed(doc) else "Emlis-API-NOT-INTERNAL")
            return
        confirm("close")
        close(query, config, doc)
        print("Emlis-API-INTERNAL")
        return
    refs = checked_refs(config, args)
    expose(query, refs, L["load"](HERE / "private_images.json"), args.initial_concurrency,
           args.cors_origins.split(","), lambda: confirm("open"))
    print("Emlis-API-PROBE-OK")


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt):
        raise SystemExit("Emlis-STOP inspect-api-access") from None
