"""Separate Tokyo app access and Web checkout controls. Offline by default."""
import argparse
import base64
from copy import deepcopy
from getpass import getpass
from hashlib import sha256
import json
from pathlib import Path
import re
import resource
import runpy
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "d0e1930350f9ac9b6bd9e3d2e36c3a4caebb89513825eb5d1fff011912b89a91"
SITE = "https://emlis.app"
PREFIX = "EMLIS_STRIPE_"
ACCESS = "EMLIS_PUBLIC_ACCESS_ENABLED"
EARLY = PREFIX + "EARLY_PLUS_ENABLED"
APP_ACTIONS = {"open-app": True, "close-app": False}
SWITCHES = (PREFIX + "CHECKOUT_ENABLED", PREFIX + "PREMIUM_CHECKOUT_ENABLED")
STATES = {"closed": ("false", "false"), "plus": ("true", "false"), "both": ("true", "true")}
ACTIONS = {"start-plus": ("closed", "plus"), "add-premium": ("plus", "both"),
           "start-early-plus": ("closed", "early-plus")}
# Only non-credential settings. Never read a key, hook signature secret or customer data.
PUBLIC = {"MYMODEL_CORS_ORIGINS", *(PREFIX + s for s in (
    "WEB_ORIGIN", "MODE", "ENABLED", "ACCOUNT_DELETE_GUARD",
    "PLUS_PRICE_ID", "PREMIUM_PRICE_ID", "PORTAL_CONFIGURATION_ID"))}


class Stop(Exception):
    """Messages are fixed diagnostic codes. Never print server payloads or user input."""


def check(ok, code):
    if not ok:
        raise Stop(code)


def runtime(root):
    # Pin the same control-plane sources as setup_link, without loading
    # the one-time image list or invoking installation or bootstrap.
    manifest = root / "provision/setup_link.py"
    check(sha256(manifest.read_bytes()).hexdigest() == MANIFEST, "operator-source")
    for path, digest in runpy.run_path(str(manifest))["FILES"].items():
        if path.endswith(".py") or path == "provision/first.json":
            check(sha256((root / path).read_bytes()).hexdigest() == digest, "operator-source")
    return runpy.run_path(str(root / "provision/api_access.py"))


def flags(service):
    container, = service["template"]["containers"]
    env = container["env"]
    settings = {row["name"]: row for row in env}
    check(len(settings) == len(env), "duplicate-settings")
    values = []
    for name in SWITCHES:
        row = settings.get(name, {})
        check(set(row) == {"name", "value"} and row["value"] in ("true", "false"), "checkout-settings")
        values.append(row["value"])
    return next((state for state, pair in STATES.items() if pair == tuple(values)), "inconsistent")


def access(service):
    rows = [row for row in service["template"]["containers"][0]["env"] if row["name"] == ACCESS]
    if not rows:
        return False  # Also require confirmation from the deployed code before opening.
    check(len(rows) == 1 and set(rows[0]) == {"name", "value"}
          and rows[0]["value"] in ("true", "false"), "access-setting")
    return rows[0]["value"] == "true"


def early(service):
    rows = [row for row in service["template"]["containers"][0]["env"] if row["name"] == EARLY]
    if not rows:
        return False
    check(len(rows) == 1 and set(rows[0]) == {"name", "value"}
          and rows[0]["value"] in ("true", "false"), "early-setting")
    return rows[0]["value"] == "true"


def changed(service, state):
    body = {"name": service["name"], "etag": service["etag"],
            "template": {"containers": deepcopy(service["template"]["containers"])}}
    env = body["template"]["containers"][0]["env"]
    if state in APP_ACTIONS:
        row = {"name": ACCESS, "value": "true" if APP_ACTIONS[state] else "false"}
        env[:] = [item for item in env if item["name"] != ACCESS] + [row]
        check(access(body) is APP_ACTIONS[state] and flags(body) == flags(service), "access-patch")
        return body
    if state in ("early-plus", "closed"):
        env[:] = [item for item in env if item["name"] != EARLY]
        if state == "early-plus":
            check(not access(service) and not early(service) and flags(service) == "closed", "early-patch")
            env.append({"name": EARLY, "value": "true"})
            state = "plus"
    for row in env:
        if row["name"] in SWITCHES:
            row["value"] = STATES[state][SWITCHES.index(row["name"])]
    check(flags(body) == state, "checkout-patch")
    return body


def verify_binding(api, config, service, keys):
    """Require the deployed API bindings. Do not recreate or alter any of them."""
    platform = api["P"]
    unit = service["template"]
    container, = unit["containers"]
    check(service["ingress"] == api["EXTERNAL"] and service.get("invokerIamDisabled") is True
          and not service.get("defaultUriDisabled") and api["origin"](config) in [
              service.get("uri"), *service.get("urls", [])], "public-api")
    check(unit["scaling"].get("minInstanceCount") == 1
          and not container["resources"].get("cpuIdle")
          and container["startupProbe"]["httpGet"]["path"] == "/healthz", "active-api")
    settings = {item["name"]: item for item in container["env"]}
    for key, value in platform["ACTIVE"].items():
        check(settings.get(key) == {"name": key, "value": value}, "active-api")
    for name in keys:
        ref = settings.get(name, {}).get("valueSource", {}).get("secretKeyRef", {})
        check(ref.get("secret") == platform["IMPORT"]["secret_id"]("api", name)
              and re.fullmatch(r"[1-9][0-9]*", ref.get("version", ""))
              and set(ref) == {"secret", "version"}
              and settings[name] == {"name": name, "valueSource": {"secretKeyRef": ref}}, "pinned-reference")
    return settings


def public_settings(query, api, config, settings, keys):
    values = {}
    for name in sorted(keys & PUBLIC):
        ref = settings[name]["valueSource"]["secretKeyRef"]
        path = f'projects/{config["number"]}/secrets/{ref["secret"]}/versions/{ref["version"]}'
        response = query(api["P"]["SM"] + path + ":access")
        check(response["name"] == path, "setting-version")
        values[name] = base64.b64decode(response["payload"]["data"], validate=True).decode("ascii")
    return values


def checks(api, values):
    origins = values["MYMODEL_CORS_ORIGINS"].split(",")
    cors = {"official_cors": SITE in origins and len(origins) == len(set(origins))
            and all(api["P"]["IMPORT"]["origin"](url) and not url.endswith("/") for url in origins)}
    plus = values[PREFIX + "PLUS_PRICE_ID"]
    premium = values[PREFIX + "PREMIUM_PRICE_ID"]
    return {
        "production_mode": values[PREFIX + "MODE"] == "live" and values[PREFIX + "ENABLED"] == "true",
        "deletion_guard": values[PREFIX + "ACCOUNT_DELETE_GUARD"] == "true",
        "official_return": values[PREFIX + "WEB_ORIGIN"] == SITE,
        **cors,
        "portal_format": bool(re.fullmatch("bpc_[A-Za-z0-9_]{1,150}", values[PREFIX + "PORTAL_CONFIGURATION_ID"])),
        "plus_format": bool(re.fullmatch("price_[A-Za-z0-9_]{1,150}", plus)),
        "premium_distinct": bool(re.fullmatch("price_[A-Za-z0-9_]{1,150}", premium)) and premium != plus,
    }


def anonymous_checks(api, config, enabled, *, bootstrap_only=False, early_sales=None):
    # Only GET and OPTIONS. No cloud authorization, data, customer or Checkout request.
    base = api["origin"](config)
    fetch = api["anonymous"]
    code, headers, data = fetch(base + "/app/bootstrap", "GET", {})
    check(code == 200 and "location" not in headers and isinstance(json.loads(data).get("feature_flags"), dict),
          "bootstrap")
    features = json.loads(data)["feature_flags"]
    matches = features.get("public_access_enabled") is enabled
    if early_sales is not None:
        matches = (matches and not enabled and features.get("web_registration_enabled") is True
                   and features.get("web_plus_early_supported") is True
                   and features.get("web_plus_sales_enabled") is early_sales)
    if bootstrap_only:
        return matches
    for site, allowed in ((SITE, True), ("https://outside.invalid", False)):
        status = base + "/subscription/web/status"
        code, headers, _ = fetch(status, "GET", {"Origin": site})
        check(code == (401 if allowed else 403), "anonymous-status")
        api["check_origin"](headers, site, allowed)
        request = {"Origin": site, "Access-Control-Request-Method": "POST",
                   "Access-Control-Request-Headers": "authorization, content-type, x-platform"}
        code, headers, _ = fetch(base + "/subscription/web/checkout", "OPTIONS", request)
        check(code == (200 if allowed else 403), "checkout-preflight")
        api["check_origin"](headers, site, allowed)
        if allowed:
            check(api["COMMON"] <= api["tokens"](headers, "access-control-allow-headers")
                  and "post" in api["tokens"](headers, "access-control-allow-methods"), "checkout-headers")
    return matches


def inspect(api, query, config, action):
    endpoint = api["A"]["endpoint"](config, "api")
    doc = api["identity"](config, query(endpoint))
    release = api["A"]["R"]
    release["current"](config["project"], "api", doc)
    release["ready"]("api", doc)
    state = flags(doc)
    enabled = access(doc)
    if action in ("stop", "close-app"):
        return doc, state, {}, {}
    # The production API permits the official site independently of the
    # registered CORS list. Purchase eligibility has its own origin checks.
    keys = set() if action == "open-app" else PUBLIC | {PREFIX + "SECRET_KEY", PREFIX + "WEBHOOK_SECRET"}
    settings = verify_binding(api, config, doc, keys)
    values = public_settings(query, api, config, settings, keys)
    result = checks(api, values) if keys else {}
    logging, _, (api_state, *_) = api["G"]["inspect"](query, config, billing=True)
    check((doc["uid"], doc["etag"]) == (api_state["uid"], api_state["etag"]), "concurrent-update")
    result["request_log_exclusion"] = logging == "enabled"
    early_sales = None
    if action == "start-early-plus" or (action == "inspect" and early(doc)):
        early_sales = state == "plus" and early(doc)
    result["api_access_matches"] = anonymous_checks(api, config, enabled, early_sales=early_sales)
    return doc, state, values, result


def confirm(action, values):
    if action in APP_ACTIONS:
        print("一般利用の受付だけを" + ("開きます。" if APP_ACTIONS[action] else "閉じます。") +
              "購入設定は変わりません。")
    elif action != "stop":
        if action == "start-early-plus":
            print("先行利用中のWeb版でPlusの申込だけを開きます。公式トップの導線とPremiumは閉じたままです。")
        print("本番の価格・契約管理・通知先と販売表示を確認し、通常反映を止めてください。")
        print("確認するのは月額の Price ID です。APIキーや署名鍵は入力しないでください。")
        for tier in ("PLUS", "PREMIUM") if action == "add-premium" else ("PLUS",):
            expected = getpass(tier + " の承認済み本番 Price ID（非表示） ")
            check(expected == values[PREFIX + tier + "_PRICE_ID"], "approved-price-mismatch")
    else:
        print("新しいWeb申込だけを停止します。発行済みの決済画面、契約、請求、通知は維持されます。")
    phrase = {"open-app": "OPEN APP ONLY", "close-app": "CLOSE APP ONLY",
              "start-early-plus": "OPEN EARLY PLUS ONLY",
              "start-plus": "OPEN PLUS ONLY", "add-premium": "OPEN PREMIUM ALSO",
              "stop": "STOP WEB CHECKOUT"}[action]
    check(input(f"この変更を承認した場合のみ {phrase} と入力してください。\n") == phrase, "cancelled")


def verify_applied(before, after, wanted):
    state = "plus" if wanted == "early-plus" else wanted
    check(after["uid"] == before["uid"] and after["etag"] != before["etag"]
          and after["latestReadyRevision"] != before["latestReadyRevision"]
          and int(after["generation"]) == int(before["generation"]) + 1
          and (access(after) is APP_ACTIONS[wanted] if wanted in APP_ACTIONS else flags(after) == state),
          "revision-not-confirmed")
    for key in ("name", "labels", "ingress", "invokerIamDisabled", "scaling", "traffic", "defaultUriDisabled"):
        check(after.get(key) == before.get(key), "unexpected-service-change")
    # A fresh revision may get a new revision name. Compare the actual
    # settings, mounts, image and runtime options, not that generated name.
    left = deepcopy(before["template"])
    left.update(changed(before, wanted)["template"])
    right = deepcopy(after["template"])
    for unit in (left, right):
        unit.pop("revision", None)
        for container in unit["containers"]:
            container["env"].sort(key=lambda item: item["name"])
    check(left == right, "unexpected-template-change")


def run(api, query, config, action, *, approve=confirm):
    before, state, values, results = inspect(api, query, config, action)
    enabled = access(before)
    print("Emlis-ACCESS", "open" if enabled else "closed", "CHECKOUT", state,
          *(k + "=" + ("OK" if value else "CHECK") for k, value in results.items()))
    if action == "inspect" or action == "stop" and state == "closed" and not early(before):
        return
    if action == "stop":
        wanted = "closed"
    elif action in APP_ACTIONS:
        check(all(results.values()), "review-access")
        if enabled is APP_ACTIONS[action]:
            return
        if action == "open-app":
            check(state == "closed", "stop-checkout-before-reopening")
        wanted = action
    else:
        if action == "start-early-plus":
            check(not enabled and not early(before), "early-access-required")
        else:
            check(enabled, "open-app-first")
        check(action in ACTIONS and ACTIONS[action][0] == state, "wrong-starting-state")
        check(all(results.values()), "review-settings")
        wanted = ACTIONS[action][1]
    started = time.monotonic()
    approve(action, values)
    current, current_state, current_values, current_results = inspect(api, query, config, action)
    check((current["uid"], current["etag"], current["template"], current_state, current_values, current_results)
          == (before["uid"], before["etag"], before["template"], state, values, results), "concurrent-update")
    check(time.monotonic() - started <= 300, "approval-expired")
    body = changed(before, wanted)
    endpoint = api["A"]["endpoint"](config, "api")
    try:
        # One conditional PATCH. Never replay or restore after a lost response.
        op = query(endpoint + "?updateMask=template.containers", body, "PATCH")
        api["P"]["wait"](query, op, config["project"], config["number"])
        after, _, saved, observed = inspect(api, query, config, action)
        verify_applied(before, after, wanted)
        if action == "close-app":
            check(anonymous_checks(api, config, False, bootstrap_only=True), "access-not-confirmed")
        check((saved, observed) == (values, results), "settings-changed")
    except (Exception, SystemExit, KeyboardInterrupt):
        raise Stop("inspect-before-retry") from None
    print("Emlis-VERIFIED", wanted)


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    choices = parser.add_mutually_exclusive_group()
    for name in ("inspect", *APP_ACTIONS, *ACTIONS, "stop"):
        choices.add_argument("--" + name, const=name, dest="action", action="store_const")
    action = parser.parse_args(argv).action
    if not action:
        print("Emlis-OFFLINE no cloud access")
        return
    check(sys.stdin.isatty() and sys.stdout.isatty(), "private-terminal")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    api = runtime(ROOT)
    config = api["G"]["target"]()
    run(api, api["A"]["connect"](config), config, action)


if __name__ == "__main__":
    try:
        main()
    except Stop as exc:
        raise SystemExit("Emlis-STOP " + str(exc)) from None
    except (Exception, KeyboardInterrupt):
        raise SystemExit("Emlis-STOP preflight-or-connection") from None
