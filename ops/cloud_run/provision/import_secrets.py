"""One-time, admin-only import into Tokyo-replicated, per-role Secret Manager secrets.

Supply a JSON mapping {role: {setting: string}} on a private pipe. File settings
take their contents, never local paths. Use --project ID --number NUMBER --out
FILE --apply only after reviewing the settings. The default only validates input.
Output contains version references only; there is no source export or rotation.
"""
import argparse
import base64
import hmac
import json
import os
import re
import stat
import subprocess
import sys
from urllib import error, request
from urllib.parse import urlsplit

SOURCE_ALLOWED = {
    "push": frozenset({
        "FCM_PUSH_ENABLED",
        "FCM_SERVICE_ACCOUNT_FILE",
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_URL",
    }),
    "daily": frozenset({
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_URL",
    }),
    "worker": frozenset({
        "ASTOR_ENABLE_EMOTION_REPORT_V2",
        "ASTOR_WORKER_JOB_TYPES",
        "ASTOR_WORKER_STALE_RUNNING_SECONDS",
        "COCOLON_ANALYSIS_MODEL",
        "COCOLON_ANALYSIS_MODEL_API_KEY",
        "COCOLON_ANALYSIS_MODEL_ENDPOINT",
        "COCOLON_ANALYSIS_MODEL_SOURCE",
        "COCOLON_ANALYSIS_OBSERVED_MODE",
        "COCOLON_ANALYSIS_PLAN_READ_ROLLOUT",
        "COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT",
        "EMLIS_NATURAL_REPLY_API_KEY",
        "EMLIS_NATURAL_REPLY_ENDPOINT",
        "EMLIS_NATURAL_REPLY_MODEL",
        "EMLIS_WEB_PUSH_ALLOWED_USER_IDS",
        "EMLIS_WEB_PUSH_ENABLED",
        "EMLIS_WEB_PUSH_VAPID_PRIVATE_KEY",
        "EMLIS_WEB_PUSH_VAPID_SUBJECT",
        "FCM_PUSH_ENABLED",
        "FCM_SERVICE_ACCOUNT_FILE",
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_URL",
    }),
    "api": frozenset({
        "ASTOR_WORKER_QUEUE_ENABLED",
        "COCOLON_ANALYSIS_MODEL",
        "COCOLON_ANALYSIS_MODEL_API_KEY",
        "COCOLON_ANALYSIS_MODEL_ENDPOINT",
        "COCOLON_ANALYSIS_MODEL_SOURCE",
        "COCOLON_ANALYSIS_OBSERVED_MODE",
        "COCOLON_ANALYSIS_PERIOD_COMPARISON_MODE",
        "COCOLON_ANALYSIS_PLAN_READ_ROLLOUT",
        "COCOLON_ANALYSIS_PREMIUM_RELATION_ROLLOUT",
        "COCOLON_EMLIS_CONTEXT_UPDATE",
        "COCOLON_EMLIS_LIMITED_COMPOSER_ENABLED",
        "COCOLON_EMLIS_LIMITED_COMPOSER_ROLLOUT_STAGE",
        "COCOLON_EMLIS_THREAD_DEVELOPMENT",
        "COCOLON_ENV",
        "COCOLON_IAP_ALLOW_UNVERIFIED",
        "COCOLON_IAP_ANDROID_PACKAGE_NAME",
        "COCOLON_IAP_ANDROID_PLUS_PRODUCT_IDS",
        "COCOLON_IAP_ANDROID_PREMIUM_PRODUCT_IDS",
        "COCOLON_IAP_APPLE_APP_ID",
        "COCOLON_IAP_APPLE_BUNDLE_ID",
        "COCOLON_IAP_APPLE_ISSUER_ID",
        "COCOLON_IAP_APPLE_KEY_ID",
        "COCOLON_IAP_APPLE_PRIVATE_KEY_FILE",
        "COCOLON_IAP_APPLE_TRY_SANDBOX",
        "COCOLON_IAP_GOOGLE_PUBSUB_AUDIENCE",
        "COCOLON_IAP_GOOGLE_PUBSUB_SERVICE_ACCOUNT_EMAIL",
        "COCOLON_IAP_GOOGLE_SERVICE_ACCOUNT_JSON_FILE",
        "COCOLON_IAP_IOS_PLUS_PRODUCT_IDS",
        "COCOLON_IAP_IOS_PREMIUM_PRODUCT_IDS",
        "COCOLON_IAP_IOS_REVIEW_CHECKOUT_USER_ID",
        "COCOLON_IAP_PUBLIC_API_BASE_URL",
        "COCOLON_IAP_TEST_CHECKOUT_USER_ID",
        "EMLIS_AI_OBSERVATION_DIAGNOSTIC_LOCKDOWN_LOG_ENABLED",
        "EMLIS_AI_REPLY_TIMEOUT_SECONDS",
        "EMLIS_AI_RESPONSE_PROFILE",
        "EMLIS_NATURAL_REPLY_API_KEY",
        "EMLIS_NATURAL_REPLY_ENDPOINT",
        "EMLIS_NATURAL_REPLY_MODEL",
        "EMLIS_STRIPE_ACCOUNT_DELETE_GUARD",
        "EMLIS_STRIPE_ENABLED",
        "EMLIS_STRIPE_MODE",
        "EMLIS_STRIPE_PLUS_PRICE_ID",
        "EMLIS_STRIPE_PORTAL_CONFIGURATION_ID",
        "EMLIS_STRIPE_PREMIUM_PRICE_ID",
        "EMLIS_STRIPE_SECRET_KEY",
        "EMLIS_STRIPE_WEBHOOK_SECRET",
        "EMLIS_STRIPE_WEB_ORIGIN",
        "EMLIS_WEB_PUSH_ALLOWED_USER_IDS",
        "EMLIS_WEB_PUSH_ENABLED",
        "EMLIS_WEB_PUSH_VAPID_PRIVATE_KEY",
        "EMLIS_WEB_PUSH_VAPID_SUBJECT",
        "FCM_PUSH_ENABLED",
        "FCM_SERVICE_ACCOUNT_FILE",
        "FOLLOWER_SHARING_ENABLED",
        "INTERNAL_ROLLOVER_TOKEN",
        "MYMODEL_CORS_ORIGINS",
        "PIECE_MODEL_SOURCE",
        "PIECE_V2_PUBLICATION_ENABLED",
        "PIECE_V2_PUBLICATION_READY",
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_URL",
    }),
}
# Initial replies and follow-up effects now run on the worker. Keep only these
# settings consistent with the API, each under a separate worker-owned secret.
WORKER_FROM_API = frozenset({
    "ASTOR_WORKER_QUEUE_ENABLED",
    "EMLIS_AI_RESPONSE_PROFILE",
    "COCOLON_EMLIS_CONTEXT_UPDATE",
})
ALLOWED = {**SOURCE_ALLOWED, "worker": SOURCE_ALLOWED["worker"] | WORKER_FROM_API}
FCM = "FCM_SERVICE_ACCOUNT_FILE"
FCM_SOURCES = {FCM, "FCM_SERVICE_ACCOUNT_JSON", "FCM_SERVICE_ACCOUNT_JSON_BASE64"}
GOOGLE_KEY = "COCOLON_IAP_GOOGLE_SERVICE_ACCOUNT_JSON_FILE"
APPLE_KEY = "COCOLON_IAP_APPLE_PRIVATE_KEY_FILE"
FIXED = {"EMLIS_STRIPE_CHECKOUT_ENABLED", "EMLIS_STRIPE_PREMIUM_CHECKOUT_ENABLED",
         "COCOLON_EMLIS_THREAD_MODE", "COCOLON_EMLIS_THREAD_RELEASE_APPROVED"}
REPLICA = {"userManaged": {"replicas": [{"location": "asia-northeast1"}]}}
ACCESSOR = "roles/secretmanager.secretAccessor"


def require(ok, reason):
    if not ok:
        raise SystemExit("Emlis-STOP " + reason)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate-setting")
    return result


def service_key(value):
    obj = json.loads(value, object_pairs_hook=unique) if isinstance(value, str) else value
    require(isinstance(obj, dict) and obj.get("type") == "service_account"
            and obj.get("project_id") and obj.get("client_email", "").endswith(".gserviceaccount.com")
            and obj.get("private_key", "").startswith("-----BEGIN PRIVATE KEY-----")
            and obj["private_key"].strip().endswith("-----END PRIVATE KEY-----")
            and obj.get("token_uri") == "https://oauth2.googleapis.com/token", "service-file")
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def origin(value):
    parsed = urlsplit(value)
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    return bool(parsed.scheme == "https" and parsed.hostname and "." in parsed.hostname
                and re.fullmatch(rf"{label}(?:\.{label})+", parsed.netloc)
                and not parsed.hostname.split(".")[-1].isnumeric()
                and value == "https://" + parsed.netloc + parsed.path
                and parsed.path in ("", "/") and not parsed.query and not parsed.fragment)


def normalize(raw):
    data = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(data, dict) and set(data) == set(SOURCE_ALLOWED), "roles")
    for role, values in data.items():
        require(isinstance(values, dict), "settings")
        if role == "api":
            for name in FIXED:
                values.pop(name, None)
        if FCM in SOURCE_ALLOWED[role]:
            sources = FCM_SOURCES.intersection(values)
            require(len(sources) == 1, "fcm-source")
            source = sources.pop()
            value = values.pop(source)
            if source.endswith("_BASE64"):
                value = base64.b64decode(value, validate=True).decode("utf-8")
            values[FCM] = service_key(value)
        require(set(values) == SOURCE_ALLOWED[role], "settings-" + role)
        if role == "api":
            values[GOOGLE_KEY] = service_key(values[GOOGLE_KEY])
            require(values[APPLE_KEY].startswith("-----BEGIN PRIVATE KEY-----")
                    and values[APPLE_KEY].strip().endswith("-----END PRIVATE KEY-----"), "apple-file")
            require(origin(values["COCOLON_IAP_PUBLIC_API_BASE_URL"])
                    and all(origin(item.strip()) and not item.strip().endswith("/")
                            for item in values["MYMODEL_CORS_ORIGINS"].split(",")),
                    "origin")
            require(str(values["COCOLON_IAP_ALLOW_UNVERIFIED"]).lower() in ("false", "0", "off", "no"),
                    "unverified-purchases")
        for key, value in values.items():
            require(isinstance(value, str) and value.strip() and "\x00" not in value
                    and len(value.encode()) <= (65536 if key.endswith("_FILE") else 32768)
                    and "onrender.com" not in value.lower(), "setting-" + role + "-" + key)
        require(origin(values["SUPABASE_URL"]), "database-origin")
    for key in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY"):
        require(len({cfg[key] for cfg in data.values()}) == 1, "database-mismatch")
    require(data["api"]["ASTOR_WORKER_QUEUE_ENABLED"].strip().lower()
            in {"1", "true", "yes", "y", "on"}, "worker-queue-disabled")
    require(data["api"]["EMLIS_AI_RESPONSE_PROFILE"].strip() == "natural_reply.v1", "worker-profile")
    # Validate all source values first. Never accept worker-side overrides.
    data["worker"].update({key: data["api"][key] for key in WORKER_FROM_API})
    return data


def admin_token(project, number):
    require(re.fullmatch("emlis-prod-[a-f0-9]{16}", project)
            and re.fullmatch("[1-9][0-9]{4,19}", number), "target")
    def run(*args):
        result = subprocess.run(["gcloud", *args, "--project=" + project, "--quiet"],
                                env=dict(os.environ, CLOUDSDK_CORE_LOG_HTTP="false",
                                         CLOUDSDK_CORE_DISABLE_FILE_LOGGING="true"),
                                capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
        require(result.returncode == 0, "admin-auth")
        return result.stdout.strip()
    obj = json.loads(run("projects", "describe", project, "--format=json"))
    require(obj.get("projectId") == project and str(obj.get("projectNumber")) == number
            and obj.get("name") == "Emlis Production" and obj.get("lifecycleState") == "ACTIVE"
            and obj.get("labels", {}).get("emlis-managed") == "production-v1", "target-mismatch")
    return run("auth", "print-access-token").decode("ascii")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def client(token, number):
    opener = request.build_opener(NoRedirect())
    base = "https://secretmanager.googleapis.com/v1/projects/" + number + "/secrets"
    def call(path, body=None, optional=False):
        payload = None if body is None else json.dumps(body).encode()
        req = request.Request(base + path, payload, {"Authorization": "Bearer " + token,
                                                     "Content-Type": "application/json"})
        try:
            with opener.open(req, timeout=35) as result:
                return json.load(result)
        except error.HTTPError as exc:
            if optional and exc.code == 404:
                return None
            raise SystemExit("Emlis-STOP secret-api-" + str(exc.code)) from None
    return call


def provision(call, project, number, role, key, value):
    identifier = "emlis-" + role + "-" + key.lower().replace("_", "-")
    path = "/" + identifier
    name = "projects/" + number + "/secrets" + path
    meta = {"replication": REPLICA, "labels": {"emlis": "production", "role": role}}
    info = call(path, optional=True)
    if info is None:
        info = call("?secretId=" + identifier, meta)
    require(info.get("name") == name and all(info.get(k) == v for k, v in meta.items()),
            "secret-identity")
    policy_url = path + ":getIamPolicy?options.requestedPolicyVersion=3"
    policy = call(policy_url)
    expected = [{"role": ACCESSOR, "members": [
        f"serviceAccount:emlis-{role}@{project}.iam.gserviceaccount.com"]}]
    require(policy.get("bindings", []) in ([], expected), "unexpected-access")
    versions = call(path + "/versions?pageSize=2")
    rows = versions.get("versions", [])
    require(not versions.get("nextPageToken") and len(rows) <= 1, "multiple-versions")
    if not rows:
        body = {"payload": {"data": base64.b64encode(value.encode()).decode("ascii")}}
        rows = [call(path + ":addVersion", body)]
    require(rows[0].get("name") == name + "/versions/1" and rows[0].get("state") == "ENABLED",
            "unexpected-version")
    # Check only the supplied version of this managed secret, in memory. A rerun
    # with changed values fails and never rotates any live reference.
    payload = call(path + "/versions/1:access")["payload"]["data"]
    require(hmac.compare_digest(base64.b64decode(payload, validate=True), value.encode()),
            "value-mismatch")
    if not policy.get("bindings"):
        require(policy.get("etag"), "policy-etag")
        call(path + ":setIamPolicy", {"policy": {**policy, "bindings": expected}})
        require(call(policy_url).get("bindings") == expected, "access-check")
    return {"secret": identifier, "version": "1"}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", required=True)
    parser.add_argument("--number", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    require(stat.S_ISFIFO(os.fstat(sys.stdin.fileno()).st_mode), "private-pipe-required")
    raw = sys.stdin.buffer.read(4 * 1024 * 1024 + 1)
    require(len(raw) <= 4 * 1024 * 1024, "input-size")
    settings = normalize(raw)
    if not args.apply:
        print("Emlis-SECRET-INPUT-CHECKED")
        return
    require(not os.path.lexists(args.out), "output-exists")
    api = client(admin_token(args.project, args.number), args.number)
    refs = {role: {k: provision(api, args.project, args.number, role, k, v)
                   for k, v in sorted(values.items())} for role, values in settings.items()}
    fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as out:
        json.dump({"project": args.project, "number": args.number, "secrets": refs}, out)
    print("Emlis-SECRETS-READY")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit("Emlis-STOP interrupted")
    except Exception:
        raise SystemExit("Emlis-STOP import")
