"""One interactive, owner-only change to the Tokyo API network boundary."""
import argparse
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import re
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
    # Keep /healthz for the container startup probe only. Cloud Run reserves some paths ending in z.
    200: ("/app/bootstrap",),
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
        for index, path in enumerate(paths, 1):
            label = f"get-{status}-{index}"
            for count in range(16):
                code, headers, data = fetch(base + path, "GET", {})
                if path != "/app/bootstrap" or code not in (403, 404, 503) or count == 15:
                    break
                time.sleep(2)
            require(code == status, label + "-http-" + str(code))
            require(len(data) <= 65536, label + "-size")
            require("location" not in headers, label + "-redirect")
            require(b"onrender.com" not in data.lower(), label + "-old-host")
            payload = json.loads(data)
            require(isinstance(payload, dict) and payload, "external-json")
            if path == "/app/bootstrap":
                require(isinstance(payload.get("feature_flags"), dict), "external-bootstrap")
    web_access(base, origins, fetch)


# Only perform OPTIONS and a read without credentials. No actual save, edit,
# publication or deletion. Use the same header sets as the two Web applications.
COMMON = {"authorization", "content-type", "x-platform"}
KEYED = COMMON | {"idempotency-key"}
PIECE = KEYED | {"x-piece-" + name for name in (
    "image-policy", "image-quota", "publication", "palette", "decoration-palette",
    "color-palette", "layout-edit", "plus-editor")}
MAP = COMMON | {"x-watashi-map-" + name for name in (
    "renderer", "continuation", "continuation-items", "continuation-status", "retained-read")}
PREFLIGHT = (
    ("/emotion/submit", "POST", KEYED),
    ("/emotion/piece/preview", "POST", PIECE),
    ("/emotion/piece/save", "POST", PIECE),
    ("/emotion/piece/id/visibility", "PATCH", PIECE),
    ("/emotion/piece/id", "DELETE", KEYED),
    ("/self-structure/latest?ensure=false&background=true", "GET", MAP),
)


def tokens(headers, key):
    # A proxy may send a separate Vary field for its own Accept-Encoding.
    # Only combine list-valued fields. Access-Control-Allow-Origin is a singleton.
    values = headers.get_all(key, []) if hasattr(headers, "get_all") else [headers.get(key, "")]
    return {s.strip().lower() for value in values for s in value.split(",") if s.strip()}


def check_origin(headers, site, accepted, label="external"):
    require("location" not in headers, label + "-redirect")
    allowed = headers.get("access-control-allow-origin")
    if accepted:
        for key, value, reason in (("access-control-allow-origin", site, "origin"),
                                   ("access-control-allow-credentials", "true", "credentials")):
            values = headers.get_all(key, []) if hasattr(headers, "get_all") else [headers.get(key)]
            require(values == [value], label + "-" + reason)
        require("origin" in tokens(headers, "vary"), label + "-vary")
    else:
        require(allowed is None, label + "-foreign")


def web_access(base, origins, fetch):
    outside = "https://outside.invalid"
    require(origins and outside not in origins, "external-origins")
    for number, site in enumerate([*origins, outside], 1):
        accepted = site in origins
        for index, (path, verb, requested) in enumerate(PREFLIGHT, 1):
            hdr = {"Origin": site, "Access-Control-Request-Method": verb,
                   "Access-Control-Request-Headers": ", ".join(sorted(requested))}
            code, headers, _ = fetch(base + path, "OPTIONS", hdr)
            label = f"web-{number}-{index}-http-{code}"
            check_origin(headers, site, accepted, label)
            if accepted:
                require(code == 200, label)
                require(requested <= tokens(headers, "access-control-allow-headers"), label + "-headers")
                require(verb.lower() in tokens(headers, "access-control-allow-methods"), label + "-methods")
            else:
                require(code == 403, label)
        # A successful preflight does not imply a Web client can read the
        # actual response. Confirm the authentication boundary on both sides.
        code, headers, _ = fetch(base + "/piece/library", "GET", {"Origin": site})
        label = f"web-{number}-read-http-{code}"
        check_origin(headers, site, accepted, label)
        require(code == (401 if accepted else 403), label)


def identity(config, doc):
    endpoint = A["endpoint"](config, "api").removeprefix(P["RUN"])
    require(doc["name"] in (endpoint, endpoint.replace(config["project"], config["number"], 1))
            and doc.get("uid") and doc.get("etag") and not doc.get("deleteTime")
            and doc["labels"].get("emlis") == "production"
            and doc["labels"].get("emlis-role") == "api", "api-identity")
    return doc


def internal_requested(doc):
    return doc["ingress"] == INTERNAL and doc.get("invokerIamDisabled", False) is False


def settled(doc):
    return (not doc.get("reconciling") and bool(doc.get("generation"))
            and doc["generation"] == doc.get("observedGeneration"))


def closed(doc):
    return internal_requested(doc) and settled(doc)


def request_change(query, config, before, opening):
    url = A["endpoint"](config, "api")
    body = {"name": before["name"], "etag": before["etag"], "invokerIamDisabled": opening,
            "ingress": EXTERNAL if opening else INTERNAL}
    return query(url + MASK, body, "PATCH")


def verify_change(config, before, after, opening):
    identity(config, after)
    require(after["uid"] == before["uid"] and after["etag"] != before["etag"]
            and settled(after) and after["ingress"] == (EXTERNAL if opening else INTERNAL)
            and after.get("invokerIamDisabled", False) is opening, "api-change-unknown")
    return after


def completed_open(query, config, before, operation):
    # A lost reply to PATCH itself has no receipt. Never infer ownership just
    # from seeing a public service. For a known operation use only its result.
    require(operation, "api-operation-missing")
    if operation.get("done") is not True:
        P["validated"](operation, config["project"], config["number"])
        name = operation["name"]
        operation = query(P["RUN"] + name)
        require(operation.get("name") == name, "api-operation-identity")
    require(operation.get("done") is True and not operation.get("error")
            and isinstance(operation.get("response"), dict), "api-operation-unknown")
    receipt = verify_change(config, before, operation["response"], True)
    require(receipt["latestReadyRevision"] == before["latestReadyRevision"]
            and receipt["template"] == before["template"], "api-operation-revision")
    return receipt


def close(query, config, expected=None):
    # Emergency closure must also work after the first scheduled executions,
    # on a broken revision, or when the logging configuration has drifted.
    current = identity(config, query(A["endpoint"](config, "api")))
    if expected:
        require(current["uid"] == expected["uid"] and current["etag"] == expected["etag"],
                "api-changed")
    if internal_requested(current):
        require(settled(current), "inspect-api-access")
        return
    op = request_change(query, config, current, False)
    P["wait"](query, op, config["project"], config["number"])
    verify_change(config, current, query(A["endpoint"](config, "api")), False)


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


def probe_reason(phase, exc):
    # No server-provided text, origins, paths, signatures or request headers.
    if isinstance(exc, SystemExit) and type(exc.code) is str:
        reason = exc.code.removeprefix("Emlis-STOP ")
        if re.fullmatch(r"get-(?:200|401|410)-[1-6]-(?:http-[1-5][0-9]{2}|size|redirect|old-host)"
                        r"|web-[0-9]{1,2}-(?:[1-6]|read)-http-[1-5][0-9]{2}"
                        r"(?:-(?:redirect|origin|credentials|vary|foreign|headers|methods))?"
                        r"|external-(?:json|health|bootstrap|origins)|api-(?:revision|changed)"
                        r"|billing-(?:response-[1-5]-http-[1-5][0-9]{2}|probe|target|secret)", reason):
            return reason
    for kind, tag in ((TimeoutError, "timeout"), (error.URLError, "connection"),
                      (ValueError, "format"), (KeyboardInterrupt, "interrupted")):
        if isinstance(exc, kind):
            return phase + "-" + tag
    return phase + "-check"


def expose(query, config, images, limit, origins, confirm, check=probe):
    snapshot, _ = ready(query, config, images, limit)
    confirm()
    again, before = ready(query, config, images, limit)
    require(again == snapshot, "api-changed")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    secret = L["BILLING"]["signing_secret"](query, config, before, P)
    operation = None
    try:
        operation = request_change(query, config, before, True)
        P["wait"](query, operation, config["project"], config["number"])
        after = verify_change(config, before, query(A["endpoint"](config, "api")), True)
    except (Exception, SystemExit, KeyboardInterrupt):
        # A successful switch can outlive the connection that was checking it.
        # Do not retry opening. Close only when the exact operation completed
        # and a fresh service read still has its UID and etag.
        try:
            receipt = completed_open(query, config, before, operation)
            close(query, config, receipt)
        except (Exception, SystemExit, KeyboardInterrupt):
            raise SystemExit("Emlis-STOP inspect-api-access") from None
        raise SystemExit("Emlis-STOP api-open-interrupted-closed") from None
    phase = "revision"
    try:
        require(after["latestReadyRevision"] == before["latestReadyRevision"]
                and after["template"] == before["template"], "api-revision")
        A["R"]["ready"]("api", after)
        phase = "routes"
        check(origin(config), origins)
        phase = "billing"
        L["BILLING"]["verify"](origin(config), secret)
        del secret
        phase = "logging"
        state, _, (api, *_) = G["inspect"](query, config)
        require(state == "enabled" and (api["uid"], api["etag"]) == (after["uid"], after["etag"]),
                "api-changed")
    except (Exception, SystemExit, KeyboardInterrupt) as exc:
        try:
            close(query, config, after)
        except (Exception, SystemExit, KeyboardInterrupt):
            raise SystemExit("Emlis-STOP inspect-api-access") from None
        raise SystemExit("Emlis-STOP api-probe-closed " + probe_reason(phase, exc)) from None


def confirm(action):
    if action == "open":
        print("東京の受付をインターネットから接続可能にします。URLを知る人は誰でも接続できます。")
        print("購入情報を含まない空の通知で、Apple・Google Playの拒否とStripeの署名照合を確認します。")
        print("本人認証はアプリで行い、販売、他の3処理、配布先は変更しません。")
        print("切替の承認、旧担当停止、DB、復旧先を確認し、ほかの更新を停止してください。")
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
    if args.cors_origins == "registered":
        # Reuse only the Web origins from setup. Never use a name or version supplied by the file.
        key = L["BRIDGE"]["CORS"]
        sid = P["IMPORT"]["secret_id"]("api", key)
        require(refs["secrets"]["api"][key] == {"secret": sid, "version": "1"}, "origin-reference")
        name = f'projects/{config["number"]}/secrets/{sid}/versions/1'
        value = A["connect"](config)(P["SM"] + name + ":access")
        require(value["name"] == name, "origin-version")
        args.cors_origins = base64.b64decode(value["payload"]["data"], validate=True).decode("ascii")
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
        if internal_requested(doc):
            require(settled(doc), "inspect-api-access")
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
