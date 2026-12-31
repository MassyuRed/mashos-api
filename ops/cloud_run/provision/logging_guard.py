"""Cloud Shell, before cutover. Only one Tokyo HTTP log exclusion. No log entries read."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import sys
import time
from urllib.error import HTTPError

HERE = Path(__file__).resolve().parent
FIRST = runpy.run_path(str(HERE / "first.py"))
ADMIN = runpy.run_path(str(HERE / "activate.py"))
P, require = FIRST["P"], FIRST["require"]
LOG = "https://logging.googleapis.com/v2/projects/"
MON = "https://monitoring.googleapis.com/v3/projects/"
NAME = "emlis-tokyo-api-requests-v1"


def exclusion(project):
    return {
        "name": NAME,
        "description": "Emlis Tokyo API automatic request logs only (v1)",
        "filter": (f'logName="projects/{project}/logs/run.googleapis.com%2Frequests" AND '
                   'resource.type="cloud_run_revision" AND '
                   'resource.labels.location="asia-northeast1" AND '
                   'resource.labels.service_name="emlis-api"'),
    }


def target():
    _, project, number = FIRST["PROJECT"]["discover"]()
    pin = json.loads((HERE / "first.json").read_bytes(), object_pairs_hook=P["unique"])
    require(project and sha256((number + ":" + project).encode()).hexdigest()
            == pin["target_hash"], "target")
    return FIRST["OFFLINE"]["config"](project, number)


def status(item, expected):
    require(all(item.get(k) == v for k, v in expected.items())
            and type(item.get("disabled", False)) is bool, "exclusion-drift")
    return "disabled" if item.get("disabled") else "enabled"


def check_alerts(policies, *, billing=False):
    # Changing a log sink still requires the original zero-policy inventory.
    # A billing inspection never changes logging. Its only allowed dependency
    # is the single Emlis HTTP uptime check installed on 26 December.
    rows = policies.get("alertPolicies", [])
    require(isinstance(rows, list) and not policies.get("nextPageToken")
            and policies.get("totalSize", len(rows)) == len(rows), "review-alerts")
    if not rows:
        return
    require(billing and len(rows) == 1, "review-alerts")
    rule = rows[0]
    conditions = rule.get("conditions", [])
    require(rule.get("displayName") == "Emlis 9B availability v1"
            and len(conditions) == 1, "review-alerts")
    threshold = conditions[0].get("conditionThreshold", {})
    expression = re.sub(r"\s", "", threshold.get("filter", ""))
    require(not threshold.get("denominatorFilter") and re.fullmatch(
        r'metric\.type="monitoring\.googleapis\.com/uptime_check/check_passed"'
        r'ANDmetric\.labels?\.check_id="[A-Za-z0-9_-]+"ANDresource\.type="uptime_url"',
        expression), "review-alerts")


def inspect(query, config, *, billing=False):
    project, number = config["project"], config["number"]
    root = LOG + project
    # Standalone production project only. Aggregate sinks must be reviewed separately.
    crm = query(P["CRM"] + "projects/" + number)
    require(crm["name"] == "projects/" + number and crm["projectId"] == project
            and crm["state"] == "ACTIVE" and not crm.get("parent"), "project-or-parent")
    api = ADMIN["endpoint"](config, "api")
    service = query(api + "?fields=name,uid,etag,labels,ingress,invokerIamDisabled,reconciling,urls,uri,defaultUriDisabled")
    path = api.removeprefix(P["RUN"])
    require(service["name"] in (path, path.replace(project, number, 1))
            and service.get("uid") and service.get("etag") and not service.get("reconciling")
            and service["labels"].get("emlis-role") == "api"
            and service["labels"].get("emlis") == "production", "api-identity")
    listing = query(root + "/sinks")
    rows = listing["sinks"]
    sinks = {s["name"]: s for s in rows}
    require(not listing.get("nextPageToken") and len(rows) == 2
            and set(sinks) == {"_Default", "_Required"}, "review-other-sinks")
    locations = {}
    for name, sink in sinks.items():
        dest = sink["destination"]
        match = re.fullmatch(rf"logging\.googleapis\.com/projects/(?:{project}|{number})/"
                             rf"locations/([a-z][a-z0-9-]{{0,45}})/buckets/{name}", dest)
        require(match and not sink.get("disabled"), "sink-destination")
        location = match[1]
        bucket = query(root + f"/locations/{location}/buckets/{name}")
        days = bucket["retentionDays"]
        require(bucket["lifecycleState"] == "ACTIVE" and type(days) is int and days > 0,
                "bucket-state")
        locations[name] = (location, days)

    # Check dependencies without reading alert messages, metric labels or logs.
    metrics = query(root + "/metrics?pageSize=1&fields=metrics(name),nextPageToken")
    # Do not read notification recipients, alert messages, log text or data points.
    fields = "displayName,conditions(conditionThreshold(filter,denominatorFilter))" if billing else "name"
    policies = query(MON + project + "/alertPolicies?pageSize=2&fields=alertPolicies("
                     + fields + "),nextPageToken,totalSize")
    require(not metrics.get("metrics") and not metrics.get("nextPageToken"), "review-log-metrics")
    check_alerts(policies, billing=billing)
    default = dict(sinks["_Default"])
    items = default.pop("exclusions", [])
    require(len(items) <= 1 and all(x["name"] == NAME for x in items), "review-exclusions")
    state = status(items[0], exclusion(project)) if items else "absent"
    default.pop("updateTime", None)
    return state, items, (service, default, sinks["_Required"], locations)


def run(query, config, action):
    require(action in ("inspect", "apply", "restore"), "action")
    before = inspect(query, config)
    state, _, baseline = before
    service, _, _, locations = baseline
    expected = f"https://emlis-api-{config['number']}.asia-northeast1.run.app"
    confirmed = not service.get('defaultUriDisabled') and (
        expected in service.get('urls', []) or expected == service.get('uri'))
    print("Emlis-TOKYO-URL", "listed" if confirmed else "review")
    for name, (location, days) in locations.items():
        print(name, location, days, "days")
    print("Emlis-REQUEST-LOG-EXCLUSION", state)
    if action == "inspect":
        return state
    require(service.get("ingress") == "INGRESS_TRAFFIC_INTERNAL_ONLY"
            and not service.get("invokerIamDisabled"), "private-only")
    disable = action == "restore"
    if (state == "enabled") == (not disable):
        return state
    require(sys.stdin.isatty(), "private-terminal")
    print("東京の受付の自動リクエストログだけを対象にします。")
    if disable:
        print("今後のURL・IPを含み得るログの標準保存を再開します。")
    else:
        print("成功・失敗とも今後の標準保存から外します。監査・アプリのログは維持します。")
    print("既存ログの削除や復元は行いません。実利用なし、外部監視への影響なしを確認してください。")
    require(input("適用する場合は yes を入力してください。\n").strip() == "yes", "cancelled")
    require(inspect(query, config) == before, "concurrent-change")
    # Never replace the entire sink. The exclusions API has no conditional etag.
    project = config["project"]
    url = LOG + project + "/exclusions"
    if state == "absent":
        result = query(url, exclusion(project), "POST")
    else:
        result = query(url + "/" + NAME + "?updateMask=disabled",
                       {"name": NAME, "disabled": disable}, "PATCH")
    wanted = "disabled" if disable else "enabled"
    require(status(result, exclusion(project)) == wanted, "inspect-before-retry")
    for delay in (0, 2, 4, 8):
        if delay:
            time.sleep(delay)
        observed, _, after = inspect(query, config)
        require(after == baseline, "inspect-before-retry")
        if observed == wanted:
            return observed
        require(observed == state, "inspect-before-retry")
    raise SystemExit("Emlis-STOP inspect-before-retry")


def main():
    cli = argparse.ArgumentParser(allow_abbrev=False)
    actions = cli.add_mutually_exclusive_group()
    for action in ("inspect", "apply", "restore"):
        actions.add_argument("--" + action, action="store_const", const=action, dest="mode")
    mode = cli.parse_args().mode
    if not mode:
        print("Emlis-OFFLINE no cloud access")
        return
    config = target()
    connect = ADMIN["connect"](config)
    def checked(url, body=None, method=None):
        try:
            return connect(url, body, method)
        except HTTPError as exc:
            stage = ("monitor" if url.startswith(MON) else "logs" if url.startswith(LOG)
                     else "service" if url.startswith(P["RUN"]) else "project")
            raise SystemExit("Emlis-STOP " + stage + "-" + str(exc.code) + " " + (method or "read")) from None
    state = run(checked, config, mode)
    print("Emlis-LOG-CONFIG", state)


if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        raise SystemExit("Emlis-STOP logging HTTP-" + str(exc.code) + " inspect-before-retry") from None
    except (Exception, KeyboardInterrupt):
        raise SystemExit("Emlis-STOP logging inspect-before-retry") from None
