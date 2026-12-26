"""Emlis owner setup. python3 -IB cloud.py [--enable-and-apply|--apply|--verify]
No changes by default. No test incident, model invocation or user data.
"""
import base64
import datetime as dt
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

TARGET = "46cff8653b1d71a305a95868ed6a96dea52103f2bcb2c1fe696b86a3e1e2b355"
HOST_SHA256 = "10d813b07342c17c00a6fa090779d70c4f5801e7a098dc93e971120a55f85c32"
PATH = "/emlis-9b-readiness-v1"
READY = "EMLIS_9B_READY_V1"
CHECK = "Emlis 9B readiness v1"
ALERT = "Emlis 9B availability v1"
CHANNEL = "Emlis 9B owner v1"
REGIONS = ["ASIA_PACIFIC", "EUROPE", "USA_OREGON"]
METRIC = "monitoring.googleapis.com/uptime_check/check_passed"
SECRET = "emlis-worker-emlis-natural-reply-endpoint"
PROJECT_ID = re.compile(r"emlis-prod-[a-f0-9]{16}")
HOST = r"[a-z0-9]{5,50}-8888\.proxy\.runpod\.net"
COLLECTIONS = ("uptimeCheckConfigs", "notificationChannels", "alertPolicies")
MON = "https://monitoring.googleapis.com/v3/"
SM = "https://secretmanager.googleapis.com/v1/"


CRM = "https://cloudresourcemanager.googleapis.com/v1/"
USAGE = "https://serviceusage.googleapis.com/v1/"
PERMISSIONS = {
    "monitoring.uptimeCheckConfigs.create": "check",
    "monitoring.alertPolicies.create": "alert",
    "monitoring.notificationChannels.create": "email",
    "monitoring.timeSeries.list": "metrics",
    "serviceusage.services.use": "quota",
}


class Stop(Exception):
    pass


def need(ok, label):
    if not ok:
        raise Stop(label)


def gcloud(*args):
    result = subprocess.run(
        ["gcloud", *args, "--quiet"], timeout=120, stdin=subprocess.DEVNULL,
        capture_output=True, encoding="utf-8",
        env=dict(os.environ, CLOUDSDK_CORE_LOG_HTTP="false",
                 CLOUDSDK_CORE_DISABLE_FILE_LOGGING="true",
                 CLOUDSDK_CORE_DISABLE_USAGE_REPORTING="true",
                 CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK="true"))
    need(result.returncode == 0 and not re.search(
        r"partial|unreachable|incomplete|failed|error:|impersonat", result.stderr, re.I), "gcloud")
    return result.stdout.strip()


def match_project(row):
    pid = row.get("projectId", "")
    number = str(row.get("projectNumber", ""))
    return (PROJECT_ID.fullmatch(pid) and re.fullmatch("[1-9][0-9]{4,19}", number)
            and hashlib.sha256((number + ":" + pid).encode()).hexdigest() == TARGET
            and row.get("name") == "Emlis Production"
            and row.get("lifecycleState") == "ACTIVE"
            and (row.get("labels") or {}).get("emlis-managed") == "production-v1")


def identity():
    accounts = json.loads(gcloud("auth", "list", "--filter=status:ACTIVE",
                                 "--format=json(account,status)"))
    need(len(accounts) == 1 and accounts[0].get("status") == "ACTIVE", "active-account")
    email = accounts[0]["account"].lower()
    need(re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", email)
         and not email.endswith(("gserviceaccount.com", "googleusercontent.com")),
         "personal-account")
    fields = "--format=json(projectId,projectNumber,name,lifecycleState,labels)"
    matches = [r for r in json.loads(gcloud("projects", "list", fields)) if match_project(r)]
    need(len(matches) == 1, "project")
    project = matches[0]["projectId"]
    flag = "--project=" + project
    need(match_project(json.loads(gcloud("projects", "describe", project, fields, flag))),
         "project-changed")
    token = gcloud("auth", "print-access-token", flag)
    need(token and not re.search(r"\s", token), "auth")
    return project, str(matches[0]["projectNumber"]), email, token


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def diagnosis(payload):
    # Output fixed labels only, never echo Google messages or metadata.
    try:
        problem = json.loads(payload)["error"]
        reasons = {d.get("reason") for d in problem.get("details", []) if isinstance(d, dict)}
        message = problem.get("message", "").lower()
        for reason, code in [
                ("IAM_PERMISSION_DENIED", "iam"), ("SERVICE_DISABLED", "api-disabled"),
                ("ACCESS_TOKEN_SCOPE_INSUFFICIENT", "scope"), ("SERVICE_NOT_VISIBLE", "api-access"),
                ("BILLING_DISABLED", "billing"), ("USER_PROJECT_DENIED", "quota-project"),
                ("CONSUMER_INVALID", "consumer"), ("SECURITY_POLICY_VIOLATED", "security-policy"),
                ("ORG_RESTRICTION_VIOLATION", "org-policy"),
                ("VPC_SERVICE_CONTROLS", "perimeter"), ("RATE_LIMIT_EXCEEDED", "quota-limit")]:
            if reason in reasons:
                return code
        for word, code in [
                ("billing", "billing"), ("free trial", "trial"), ("free tier", "trial"),
                ("user project", "quota-project"), ("quota project", "quota-project"),
                ("scope", "scope"), ("access is not configured", "api-disabled"),
                ("not been used", "api-disabled"), ("is disabled", "disabled"),
                ("perimeter", "perimeter"), ("organization", "org-policy"), ("quota", "quota-limit"),
                ("disallowed", "restricted"), ("not allowed", "restricted"), ("restricted", "restricted"),
                ("uptimecheckconfigs.create", "check-create"), ("permission", "permission"),
                ("alertstrateg", "strategy"), ("notificationprompts", "prompts"),
                ("alignment", "alignment"), ("filter", "filter"), ("label", "label"),
                ("region", "region"), ("host", "host"), ("matcher", "match"),
                ("httpcheck", "http-check"), ("notification", "channel")]:
            if word in message:
                return code
        return "google-response"
    except (TypeError, AttributeError, ValueError, KeyError):
        return "nonstandard-response"


class ApiDisabled(Stop):
    """A definitive rejection, not a timeout or an unknown write outcome."""
    def __init__(self, label, payload):
        super().__init__(label + "-http-403 reason=api-disabled")
        self.service, self.consumer = "unknown", None
        try:
            problem = json.loads(payload)["error"]
            for detail in problem.get("details", []):
                if detail.get("reason") == "SERVICE_DISABLED":
                    metadata = detail.get("metadata", {})
                    service = metadata.get("service")
                    self.consumer = metadata.get("consumer")
                    self.service = {"monitoring.googleapis.com":"monitoring",
                                    "cloudresourcemanager.googleapis.com":"resource-manager",
                                    "serviceusage.googleapis.com":"service-usage",
                                    "logging.googleapis.com":"logging",
                                    "stackdriver.googleapis.com":"stackdriver",
                                    "cloudbilling.googleapis.com":"billing",
                                    "iam.googleapis.com":"iam"}.get(service, "other" if service else "unknown")
                    break
        except (ValueError, AttributeError, KeyError, TypeError):
            pass

    def target(self, project, number):
        if not self.consumer:
            return "unknown"
        if self.consumer in ("projects/" + project, "projects/" + number):
            return "production"
        return "other"


def inspect_access(project, number, token):
    # Read-only diagnosis. No grants, role changes, billing changes, or account switching.
    try:
        reply = read_url(CRM + "projects/" + project + ":testIamPermissions", "iam-test",
                         token=token, body={"permissions": list(PERMISSIONS)})
        missing = [label for key, label in PERMISSIONS.items() if key not in reply.get("permissions", [])]
        iam = "missing-" + "-".join(missing) if missing else "ok"
    except Exception:
        iam = "unknown"
    try:
        reply = read_url(USAGE + "projects/" + number + "/services/monitoring.googleapis.com",
                         "service-state", token=token)
        service = {"ENABLED": "on", "DISABLED": "off"}.get(reply.get("state"), "unknown")
    except Exception:
        service = "unknown"
    return "iam=" + iam + " monitoring=" + service


def read_url(url, label, *, token, body=None):
    need(token and url.startswith((MON, SM, CRM, USAGE)), "destination")
    if url.startswith(CRM):
        need(url.endswith(":testIamPermissions") and body == {"permissions": list(PERMISSIONS)}, "scope")
    if url.startswith(USAGE):
        need(url.endswith("/services/monitoring.googleapis.com") and body is None, "scope")
    headers = {"Cache-Control": "no-cache", "Authorization": "Bearer " + token,
               "Content-Type": "application/json"}
    if url.startswith(MON):
        project = url[len(MON):].split("/")[1]
        need(PROJECT_ID.fullmatch(project) or re.fullmatch("[0-9]{5,20}", project), "quota-target")
        headers["X-Goog-User-Project"] = project
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers=headers)
    opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(
        context=ssl.create_default_context()))
    try:
        with opener.open(request, timeout=35) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as error:
        try:
            payload = error.read(32768)
            reason = diagnosis(payload)
        except Exception:
            reason = "no-detail"
        if error.code == 403 and reason == "api-disabled" and url.startswith(MON):
            raise ApiDisabled(label, payload) from None
        raise Stop(label + "-http-" + str(error.code) + " reason=" + reason) from None
    except (OSError, ValueError):
        raise Stop(label + "-check-before-retry") from None


def resolve_host(project, token):
    path = f"projects/{project}/secrets/{SECRET}/versions/latest:access"
    result = read_url(SM + path, "endpoint", token=token)
    value = base64.b64decode(result["payload"]["data"], validate=True).decode("ascii")
    match = re.fullmatch(r"https://(" + HOST + r")/cocolon-emlis/v1/chat/completions", value)
    need(match, "endpoint-format")
    need(hashlib.sha256(match[1].encode("ascii")).hexdigest() == HOST_SHA256, "gpu-host-changed")
    return match[1]


def check_config(project, host):
    return dict(displayName=CHECK, period="60s", timeout="10s",
                checkerType="STATIC_IP_CHECKERS", selectedRegions=REGIONS,
                monitoredResource=dict(type="uptime_url", labels=dict(project_id=project, host=host)),
                httpCheck=dict(requestMethod="GET", useSsl=True, validateSsl=True, port=443,
                               path=PATH, acceptedResponseStatusCodes=[dict(statusValue=200)]),
                contentMatchers=[dict(matcher="MATCHES_REGEX", content="^" + READY + "$")])


def policy_config(check_id, channel_name):
    need(re.fullmatch("[A-Za-z0-9_-]+", check_id), "check-id")
    condition = dict(
        filter=f'metric.type="{METRIC}" AND metric.label.check_id="{check_id}" AND resource.type="uptime_url"',
        comparison="COMPARISON_GT", thresholdValue=1, duration="120s",
        aggregations=[dict(alignmentPeriod="60s", perSeriesAligner="ALIGN_NEXT_OLDER",
                           crossSeriesReducer="REDUCE_COUNT_FALSE", groupByFields=["resource.label.*"])],
        trigger=dict(count=1))
    return dict(displayName=ALERT, enabled=True, combiner="OR", notificationChannels=[channel_name],
                alertStrategy=dict(notificationPrompts=["OPENED", "CLOSED"]),
                conditions=[dict(displayName="Emlis 9B unavailable from two locations",
                                 conditionThreshold=condition)])


def monthly(check):
    period = check.get("period", "60s")
    need(period in {"60s", "300s", "600s", "900s"} and not check.get("syntheticMonitor"),
         "review-usage")
    regions = check.get("selectedRegions") or ["REGION_UNSPECIFIED"]
    counts = {"USA": 3, "REGION_UNSPECIFIED": 6, "EUROPE": 1, "ASIA_PACIFIC": 1,
              "SOUTH_AMERICA": 1, "USA_IOWA": 1, "USA_OREGON": 1, "USA_VIRGINIA": 1}
    need(all(r in counts for r in regions), "review-regions")
    n = max(3, sum(counts[r] for r in regions), len(check.get("internalCheckers", [])))
    return n * (31 * 86400 // int(period[:-1]))


class Monitoring:
    def __init__(self, project, number, token):
        self.project, self.number, self.token = project, number, token
        self.path = "projects/" + project + "/"

    def name(self, obj, kind):
        name = obj.get("name", "")
        need(re.fullmatch(r"projects/(?:" + self.project + "|" + self.number + ")/" +
                          kind + r"/[a-zA-Z0-9_-]+", name), "resource-identity")
        return name

    def items(self, kind):
        rows, seen, page = [], set(), ""
        while True:
            need(page not in seen and len(seen) < 100, "partial-list")
            seen.add(page)
            suffix = "?" + urllib.parse.urlencode({"pageToken": page}) if page else ""
            result = read_url(MON + self.path + kind + suffix, "list-" + kind, token=self.token)
            rows.extend(result.get(kind, []))
            page = result.get("nextPageToken")
            if not page:
                return rows

    def add(self, kind, spec):
        # Never replay a write without a fresh inventory.
        result = read_url(MON + self.path + kind, "create-" + kind, token=self.token, body=spec)
        resource = self.name(result, kind)
        for attempt in range(5):
            try:
                return read_url(MON + self.path + kind + "/" + resource.split("/")[-1],
                                "confirm-" + kind, token=self.token)
            except Stop as exc:
                if "-http-404 " not in str(exc) or attempt == 4:
                    raise
                time.sleep(3)


def check_same(actual, spec, number):
    http, resource = actual["httpCheck"], actual["monitoredResource"]
    labels = resource["labels"]
    if http.get("requestMethod", "METHOD_UNSPECIFIED") == "METHOD_UNSPECIFIED":
        http = dict(http, requestMethod="GET")
    need(resource["type"] == "uptime_url" and labels["host"] == spec["monitoredResource"]["labels"]["host"]
         and labels.get("project_id", number) in (spec["monitoredResource"]["labels"]["project_id"], number)
         and not actual.get("disabled") and not actual.get("isInternal")
         and set(actual["selectedRegions"]) == set(REGIONS)
         and actual.get("checkerType", "STATIC_IP_CHECKERS") == "STATIC_IP_CHECKERS"
         and actual.get("period", "60s") == "60s" and actual.get("timeout") == "10s"
         and actual["contentMatchers"] == spec["contentMatchers"]
         and all(http.get(k) == v for k, v in spec["httpCheck"].items())
         and not any(http.get(k) for k in ("authInfo", "serviceAgentAuthentication", "headers", "body")),
         "check-conflict")


def policy_same(actual, spec):
    strategy = actual.get("alertStrategy", {})
    need(actual.get("enabled") is True and actual.get("combiner") == "OR"
         and set(strategy.get("notificationPrompts", [])) == {"OPENED", "CLOSED"}
         and not strategy.get("notificationChannelStrategy")
         and not actual.get("validity", {}).get("code")
         and len(actual.get("conditions", [])) == 1
         and actual["notificationChannels"] == spec["notificationChannels"], "policy-conflict")
    current = actual["conditions"][0]["conditionThreshold"]
    expected = spec["conditions"][0]["conditionThreshold"]
    need(not current.get("forecastOptions") and not current.get("denominatorFilter")
         and not current.get("denominatorAggregations")
         and current.get("evaluationMissingData", "EVALUATION_MISSING_DATA_UNSPECIFIED")
         in ("EVALUATION_MISSING_DATA_UNSPECIFIED", "EVALUATION_MISSING_DATA_INACTIVE")
         and all(current.get(k) == v for k, v in expected.items() if k != "filter")
         and re.sub(r"\s", "", current["filter"]) == re.sub(r"\s", "", expected["filter"]),
         "policy-condition")


def valid(row, email):
    return (row.get("type") == "email" and row.get("labels", {}).get("email_address", "").lower() == email
            and row.get("enabled") is True and row.get("verificationStatus") != "UNVERIFIED")


def configure(client, host, email, apply=False, *, check_only=False, expected_id=None):
    checks, channels, policies = (client.items(k) for k in COLLECTIONS)
    spec = check_config(client.project, host)
    ours = [x for x in checks if x.get("displayName") == CHECK or (
        x.get("monitoredResource", {}).get("labels", {}).get("host") == host
        and x.get("httpCheck", {}).get("path") == PATH)]
    alerts = [x for x in policies if x.get("displayName") == ALERT]
    need(len(ours) <= 1 and len(alerts) <= 1 and (not alerts or ours), "conflict")
    if expected_id:
        need(ours and client.name(ours[0], COLLECTIONS[0]).split("/")[-1] == expected_id,
             "check-changed")
    if ours:
        check_same(ours[0], spec, client.number)
    elif sum(map(monthly, checks)) + monthly(spec) > 950000:
        raise Stop("review-monthly-budget")
    available = [x for x in channels if valid(x, email)]
    if alerts:
        available = [x for x in available if x["name"] in alerts[0]["notificationChannels"]]
        need(len(available) == 1, "policy-recipient")
    if not available:
        need(not any(x.get("displayName") == CHANNEL or (x.get("type") == "email" and
                 x.get("labels", {}).get("email_address", "").lower() == email) for x in channels),
             "channel-review")
    if ours:
        identifier = client.name(ours[0], COLLECTIONS[0]).split("/")[-1]
        need(not any(identifier in json.dumps(x.get("conditions", [])) and x not in alerts
                     for x in policies), "related-policy")
    if not apply and not (ours and alerts):
        return False
    if not ours:
        ours.append(client.add(COLLECTIONS[0], spec))
        check_same(ours[0], spec, client.number)
    identifier = client.name(ours[0], COLLECTIONS[0]).split("/")[-1]
    if check_only:
        return identifier
    if not available:
        available.append(client.add(COLLECTIONS[1], dict(type="email", displayName=CHANNEL,
                                labels=dict(email_address=email), enabled=True)))
    need(valid(available[0], email), "verify-channel")
    channel = client.name(available[0], COLLECTIONS[1])
    desired = policy_config(identifier, channel)
    if not alerts:
        alerts.append(client.add(COLLECTIONS[2], desired))
    client.name(alerts[0], COLLECTIONS[2])
    policy_same(alerts[0], desired)
    return identifier


def check_measurements(client, identifier, host):
    # check_passed is sampled at the configured interval and can arrive late.
    now = dt.datetime.now(dt.timezone.utc)
    params = {
        "filter": f'metric.type="{METRIC}" AND metric.labels.check_id="{identifier}" AND resource.type="uptime_url"',
        "interval.startTime": (now - dt.timedelta(seconds=180)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "interval.endTime": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "view": "FULL",
    }
    result = read_url(MON + client.path + "timeSeries?" + urllib.parse.urlencode(params),
                      "measurements", token=client.token)
    need(not result.get("nextPageToken") and not result.get("executionErrors") and not result.get("unreachable"), "partial-results")
    seen = {}
    for series in result.get("timeSeries", []):
        labels = series["metric"]["labels"]
        site = labels.get("checker_location")
        need(site and labels["check_id"] == identifier and
             series["resource"]["labels"]["host"] == host and site not in seen, "measurement-target")
        if series.get("points"):
            seen[site] = series["points"][0]["value"]["boolValue"] is True
    need(len(seen) <= 3, "site-count")
    return len(seen), sum(seen.values())


def enable_monitoring(project, number, email, token):
    # Only the already identified production project and Cloud Monitoring.
    need(PROJECT_ID.fullmatch(project) and
         hashlib.sha256((number + ":" + project).encode()).hexdigest() == TARGET,
         "enable-target")
    url = USAGE + "projects/" + number + "/services/monitoring.googleapis.com"
    state = read_url(url, "service-state", token=token).get("state")
    need(state in ("ENABLED", "DISABLED"), "service-state")
    if state == "DISABLED":
        print("Googleの監視機能を有効にしています。", flush=True)
        try:
            gcloud("services", "enable", "monitoring.googleapis.com",
                   "--project=" + project, "--account=" + email)
        except Exception:
            if read_url(url, "service-state", token=token).get("state") != "ENABLED":
                raise Stop("enable-monitoring") from None
    # Wait for the read path. The write path can propagate separately.
    for attempt in range(25):
        if attempt:
            time.sleep(5)
        if (attempt or state != "ENABLED") and read_url(url, "service-state", token=token).get("state") != "ENABLED":
            continue
        try:
            read_url(MON + "projects/" + project + "/uptimeCheckConfigs?pageSize=1",
                     "monitoring-ready", token=token)
            return
        except Stop as exc:
            if not any(t in str(exc) for t in ("reason=api-disabled", "reason=disabled", "http-503 ")):
                raise
    raise Stop("monitoring-propagating")


def main(args):
    need(args in ([], ["--apply"], ["--enable-and-apply"], ["--verify"]), "arguments")
    project, number, email, token = identity()
    try:
        for delay in (10, 20, 30, 60, 90, 90, 0):
            try:
                return run(args, project, number, email, token)
            except ApiDisabled as exc:
                target = exc.target(project, number)
                info = " service=" + exc.service + " target=" + target
                if (not delay or args not in (["--apply"], ["--enable-and-apply"])
                        or target == "other" or exc.service not in ("monitoring", "unknown")):
                    raise Stop(str(exc) + info) from None
                state = read_url(USAGE + "projects/" + number + "/services/monitoring.googleapis.com",
                                 "service-state", token=token)
                if state.get("state") != "ENABLED":
                    raise Stop(str(exc) + info) from None
                # No retry for a timeout, an IAM denial, or an unrelated service.
                # Always start from inventory instead of replaying any POST.
                print("Googleの監視機能の反映を待っています。", flush=True)
                time.sleep(delay)
    except Stop as exc:
        if "-http-403 " in str(exc):
            raise Stop(str(exc) + " " + inspect_access(project, number, token)) from None
        raise


def run(args, project, number, email, token):
    host = resolve_host(project, token)
    if args == ["--enable-and-apply"]:
        enable_monitoring(project, number, email, token)
    client = Monitoring(project, number, token)
    apply = args in (["--enable-and-apply"], ["--apply"])
    # Only the actual Google checkers count. Do not use Cloud Shell as a fourth site.
    exists = configure(client, host, email, apply=apply, check_only=apply)
    if not exists:
        need(not args, "not-configured")
        print("Emlis-MONITOR PREVIEW")
        return
    if not apply:
        sites, passed = check_measurements(client, exists, host)
        state = "HEALTHY" if passed == 3 else ("PENDING" if sites < 3 and passed == sites else "REVIEW")
        print("Emlis-MONITOR", state, "sites=" + str(sites), "passed=" + str(passed))
        return
    print("Emlis-MONITOR CHECKING period=60 sites=3", flush=True)
    print("Googleの3地点からの判定を確認中です。初回は数分かかります。", flush=True)
    for attempt in range(21):
        if attempt:
            time.sleep(15)
        sites, passed = check_measurements(client, exists, host)
        if sites == passed == 3:
            need(configure(client, host, email, apply=True, expected_id=exists) == exists, "target-changed")
            for index in range(6):
                if configure(client, host, email) == exists:
                    break
                time.sleep(3)
            else:
                raise Stop("confirm-setup")
            print("Emlis-MONITOR HEALTHY sites=3 passed=3 email=open-close")
            return
        if attempt in (3, 7, 11, 15, 19):
            print("Google checks", passed, "/ 3", flush=True)
    print("Emlis-MONITOR", "PENDING" if sites == passed else "REVIEW", "sites="+str(sites), "passed="+str(passed))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Stop as exc:
        sys.exit("Emlis-STOP " + str(exc))
    except (Exception, KeyboardInterrupt):
        sys.exit("Emlis-STOP inspect-before-retry")
