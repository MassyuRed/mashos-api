"""Owner operation on the existing Play subscription. No notification data is read."""
import base64
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib import request, error

PROJECT_HASH = "bb62a4de7866c34fcfa118d4475e0fc4aef728dcffe7d401b6a0c754fa03ab1f"
PUBSUB = "https://pubsub.googleapis.com/v1/"
RENDER = "https://mashos-api.onrender.com"
PATH = "/subscription/webhooks/google"
AUDIENCE = "COCOLON_IAP_GOOGLE_PUBSUB_AUDIENCE"
SENDER = "COCOLON_IAP_GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL"


def require(ok, reason):
    if not ok:
        raise SystemExit("Emlis-STOP play-" + reason)


def subscription(query, project):
    require(sha256(project.encode()).hexdigest() == PROJECT_HASH, "project")
    root = "projects/" + project + "/"
    page = query(PUBSUB + root + "subscriptions?pageSize=2")
    rows = page.get("subscriptions", [])
    require(len(rows) == 1 and not page.get("nextPageToken"), "count")
    row, = rows
    for key, collection in (("name", "subscriptions"), ("topic", "topics")):
        require(re.fullmatch(re.escape(root + collection + "/") + r"[A-Za-z][A-Za-z0-9._+~-]{2,254}",
                             row.get(key, "")), "identity")
    push = row.get("pushConfig", {})
    oidc = push.get("oidcToken", {})
    require(row.get("state") == "ACTIVE" and not row.get("detached")
            and not row.get("filter") and "noWrapper" not in push
            and set(push) <= {"pushEndpoint", "oidcToken", "attributes", "pubsubWrapper"}
            and set(oidc) == {"audience", "serviceAccountEmail"}
            and oidc["audience"] == push.get("pushEndpoint")
            and re.fullmatch(r"[a-z0-9.-]+@" + re.escape(project) + r"\.iam\.gserviceaccount\.com",
                             oidc["serviceAccountEmail"]), "auth")
    return {key: row[key] for key in ("name", "topic", "pushConfig")}


def routed(row, target):
    result = deepcopy(row)
    push = result["pushConfig"]
    push["pushEndpoint"] = push["oidcToken"]["audience"] = target + PATH
    return result


def tokyo(config):
    return "https://emlis-api-" + config["number"] + ".asia-northeast1.run.app"


def setting(admin, query, config, api, key):
    require(key in (AUDIENCE, SENDER), "reference")
    unit, = api["template"]["containers"]
    sid = "emlis-api-" + key.lower().replace("_", "-")
    ref = {"secret": sid, "version": "1"}
    require([x for x in unit["env"] if x["name"] == key] ==
            [{"name": key, "valueSource": {"secretKeyRef": ref}}], "reference")
    name = f'projects/{config["number"]}/secrets/{sid}/versions/1'
    value = query(admin["P"]["SM"] + name + ":access")
    require(value["name"] == name, "binding")
    return base64.b64decode(value["payload"]["data"], validate=True)


def verify_tokyo(link, query, config, sender):
    admin = link["ADMIN"]
    state, _, (public, *_) = link["LOGGING"]["inspect"](query, config)
    api = query(admin["endpoint"](config, "api"))
    admin["R"]["ready"]("api", api)
    require(state == "enabled" and api["uid"] == public["uid"] and api["etag"] == public["etag"]
            and api.get("ingress") == "INGRESS_TRAFFIC_ALL" and api.get("invokerIamDisabled") is True
            and not api.get("defaultUriDisabled") and not api.get("iapEnabled")
            and tokyo(config) in [api.get("uri"), *(api.get("urls") or [])], "api")
    for key, expected in ((AUDIENCE, tokyo(config) + PATH), (SENDER, sender)):
        require(setting(admin, query, config, api, key) == expected.encode(), "binding")
    return api["uid"], api["etag"]


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def reachable(base):
    # An empty request without a bearer token must stop before any payload handling.
    opener = request.build_opener(NoRedirect())
    req = request.Request(base + PATH, b"{}", {"Content-Type": "application/json"})
    try:
        response = opener.open(req, timeout=10)
    except error.HTTPError as exc:
        response = exc
    with response:
        require(response.status == 401 and not response.headers.get("location")
                and json.loads(response.read(2048)).get("detail") == "Unauthorized webhook", "probe")


def change(link, query, project, config, action, folder, confirm, probe=reachable):
    registered = project == "registered"
    if registered:
        require(action in ("inspect", "tokyo"), "action")
        admin = link["ADMIN"]
        api = query(admin["endpoint"](config, "api"))
        sender = setting(admin, query, config, api, SENDER)
        match = re.fullmatch(rb"[a-z0-9.-]+@([a-z0-9-]+)\.iam\.gserviceaccount\.com", sender)
        require(match, "sender")
        project = match[1].decode("ascii")
    # subscription checks the original fixed project hash before contacting Pub/Sub.
    before = subscription(query, project)
    if registered:
        require(before["pushConfig"]["oidcToken"]["serviceAccountEmail"].encode() == sender, "binding")
    origin = tokyo(config)
    old, new = routed(before, RENDER), routed(before, origin)
    require(before in (old, new), "destination")
    if action == "inspect":
        return "render" if before == old else "tokyo"
    require(action in ("tokyo", "render"), "action")
    receipt = folder / "play.sha256"
    binding = sha256(json.dumps([old, new], sort_keys=True).encode()).hexdigest().encode()
    saved = os.path.lexists(receipt)
    if saved:
        link["private_file"](receipt, "play-receipt")
        require(receipt.read_bytes() == binding, "receipt")
    elif before == new:
        raise SystemExit("Emlis-STOP play-receipt")
    after = new if action == "tokyo" else old
    if before == after:
        return action
    sender = before["pushConfig"]["oidcToken"]["serviceAccountEmail"]
    if action == "tokyo":
        revision = verify_tokyo(link, query, config, sender)
    confirm(action)
    if action == "tokyo":
        require(verify_tokyo(link, query, config, sender) == revision, "changed")
    probe(origin if action == "tokyo" else RENDER)
    require(subscription(query, project) == before, "changed")
    if not saved:
        link["BRIDGE"]["CONFIG"]["write_private"](receipt, binding)
    # No optimistic lock in modifyPushConfig. Mutate only once, then reread
    # both fields and the unchanged sender, topic and delivery options.
    try:
        query(PUBSUB + before["name"] + ":modifyPushConfig", {"pushConfig": after["pushConfig"]})
    except (Exception, KeyboardInterrupt):
        pass
    try:
        for delay in (0, 1, 2, 4):
            if delay:
                time.sleep(delay)
            current = subscription(query, project)
            if current == after:
                return action
            if current != before:
                break
    except (Exception, SystemExit, KeyboardInterrupt):
        pass
    raise SystemExit("Emlis-STOP play-inspect")


def confirm(action):
    print("Google Playの購入通知の送信先と認証先を" +
          ("東京の受付" if action == "tokyo" else "Renderの受付") + "に変更します。")
    print("受信準備と復旧先を確認した場合のみ yes を入力してください。一般販売は開始しません。")
    require(input().strip() == "yes", "cancelled")


def run(link, project, action):
    require(sys.stdin.isatty() and sys.stdout.isatty(), "terminal")
    config = link["LOGGING"]["target"]()
    folder = Path.home() / ".emlis-production"
    if action != "inspect":
        require(folder.resolve() == folder and folder.is_dir() and folder.stat().st_uid == os.getuid()
                and folder.stat().st_mode & 0o077 == 0, "directory")
    query = link["ADMIN"]["connect"](config)
    result = change(link, query, project, config, action, folder, confirm)
    print("Emlis-PLAY-ROUTE " + result)
