"""One-shot synthetic first reply measurement. No routing changes or live database."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
import json
import math
import os
from pathlib import Path
import re
import runpy
import secrets
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from http.client import HTTPException

HERE = Path(__file__).resolve().parent
G = runpy.run_path(str(HERE / "logging_guard.py"))
S = runpy.run_path(str(HERE / "measure_settings.py"))
L = runpy.run_path(str(HERE / "measure_login.py"))
F = runpy.run_path(str(HERE / "finish_upload.py"))
I = runpy.run_path(str(HERE.parent / "live/measure/images.py"))
A, P, require = G["ADMIN"], G["P"], G["require"]
REGION, RUN = P["REGION"], P["RUN"]
LOGS = "https://logging.googleapis.com/v2/entries:list"
MARKER = "EMLIS_MEASURE_9B "
NAMES = {k: {"secret": "emlis-worker-" + k.lower().replace("_", "-"), "version": "1"} for k in S["NAMES"]}
SIZES = (1, 10, 100)
UNSTARTED_PIN = "a15433e0d4d73829a83935780b310c525566f7d3748aaafe493af22ad1b35308"
CLEAN = "Emlis-CLEAN storage=0 job=0 settings=3/3"


def connection(config):
    """Refresh credentials and retry reads only. A lost write is never replayed."""
    client = A["connect"](config)
    def read(url, body=None, method=None):
        nonlocal client
        if method not in (None, "GET") or body is not None:
            return client(url, body, method)
        for pause in (0, 2, 5, 12):
            time.sleep(pause)
            try:
                return client(url)
            except HTTPError as exc:
                if exc.code not in (401, 408, 429, 500, 502, 503, 504) or pause == 12:
                    raise
                if exc.code == 401:
                    client = A["connect"](config)
            except (OSError, HTTPException):
                if pause == 12:
                    raise
    return read


def category(exc):
    if isinstance(exc,HTTPError):
        return "HTTP-" + str(exc.code)
    if isinstance(exc,(OSError,HTTPException)):
        return "connection"
    if isinstance(exc,KeyboardInterrupt):
        return "interrupted"
    if isinstance(exc,SystemExit) and re.fullmatch(r"Emlis-STOP (?:[a-z0-9-]{1,45}|(?:job|settings|storage)-(?:GET|DELETE)-[0-9]{3})",str(exc)):
        return str(exc).split()[-1]
    return "review"


def finish_storage(config, stamp):
    project = config["project"]
    # The disposable repository may be disappearing after a lost delete response.
    # A new pass revalidates ownership, packages and the absence of the job.
    for pause in (0, 5, 15, 30):
        time.sleep(pause)
        try:
            line = F["finish_current"](F["session"](project),project,config["number"],stamp)
            require(line == CLEAN, "incomplete-cleanup")
            return line
        except (Exception, SystemExit) as exc:
            retry = category(exc) in {
                "connection","google-login","job-present","jobs","storage-remains",
                "operation-review","storage-DELETE-409","storage-DELETE-404",
            } or re.fullmatch("(storage|job|settings)-GET-(401|408|429|50[0234])",category(exc))
            if pause == 30 or not retry:
                raise


def retire_unstarted(config, q, stamp):
    """Only the known stage=create interruption. No secret values or AI calls."""
    project, number = config["project"], config["number"]
    require(F["sha"](number+":"+project)==F["PIN"] and re.fullmatch("m[a-f0-9]{14}",stamp)
            and F["sha"](stamp)==UNSTARTED_PIN, "interruption")
    name = I["_repo"](project, stamp)
    url = location(config) + "/" + name
    uid = None
    for pause in (0, 3, 8, 15, 30, 45):
        time.sleep(pause)
        try:
            doc = q(url)
        except HTTPError as exc:
            if exc.code != 404:
                raise
            break
        labels = {"emlis":"measure", "emlis-stamp":stamp}
        uid = owned(doc, {"labels":labels}, url, number, uid)
        require(not doc.get("executionCount") and not doc.get("latestCreatedExecution"), "execution-found")
        if doc.get("deleteTime"):
            break
        if doc.get("reconciling"):
            continue
        state = doc.get("terminalCondition",{}).get("state")
        if state not in {"CONDITION_FAILED", "CONDITION_SUCCEEDED"}:
            continue
        unit, = doc["template"]["template"]["containers"]
        spec = job(config, stamp, unit["image"], NAMES)
        ready(doc, spec, allow_failed=True)
        check_jobs(q, config, name)
        cleanup(q, config, spec, url, uid, expected_etag=doc["etag"])
        break
    else:
        raise SystemExit("Emlis-STOP create-pending")
    return finish_storage(config, stamp)


def check_jobs(q, config, active=None):
    jobs = q(location(config) + "?pageSize=100&fields=jobs(name),nextPageToken")
    names = [row["name"].split("/")[-1] for row in jobs.get("jobs", [])]
    expected = {"emlis-daily", "emlis-push"}
    if active:
        expected.add(active)
    require(not jobs.get("nextPageToken") and len(names) == len(expected)
            and set(names) == expected, "inspect-existing-jobs")


@contextmanager
def sealed_guard():
    """Use the same owner-directory lock as link_private, including cleanup."""
    root = Path.home() / ".emlis-production"
    root.mkdir(mode=0o700, exist_ok=True)
    require(root.resolve() == root, "private-directory")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        require(info.st_uid == os.getuid() and not info.st_mode & 0o077, "private-directory")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Emlis-STOP link-running") from None
        yield
    finally:
        os.close(fd)


def check_storage(q, config):
    """Only inspect metadata and access policies. No versions:access requests."""
    project, number = config["project"], config["number"]
    source = P["IMPORT"]
    root = Path.home() / ".emlis-production"
    require(not os.path.lexists(root / "refs.json") and not os.path.lexists(root / "pending-import"),
            "link-incomplete")
    receipts = {p.name.removeprefix("sealed-") for p in root.glob("sealed-*")}
    base = f"projects/{number}/secrets"
    listing = q(P["SM"] + base + "?pageSize=100&fields=secrets(name,labels,annotations,replication),nextPageToken")
    rows = listing.get("secrets", [])
    by_name = {item["name"]: item for item in rows}
    require(not listing.get("nextPageToken") and len(rows) == len(by_name), "other-settings")
    ai = {base + "/" + ref["secret"] for ref in NAMES.values()}
    if not receipts and by_name.keys() <= ai:
        return  # The original pre-import path; registered() checks all three before use.

    # The exact scope of the initial technical import, excluding all six
    # deferred user/contact settings. Do not infer the scope from the server.
    sealed = {source["secret_id"](role, key): role
              for role, keys in source["selected"]().items() for key in keys
              if (role, key) not in source["MEASURED"]}
    require(len(sealed) == 82 and set(by_name) == ai | {base + "/" + k for k in sealed},
            "other-settings")
    require(receipts == set(sealed), "sealed-receipts")
    pending = source["Pending"](root)
    tags = {}
    for key, role in sealed.items():
        receipt = pending.receipt(key)
        name = base + "/" + key
        meta = by_name[name]
        require(receipt and meta.get("annotations") == {"emlis-import": receipt["mark"]}
                and meta.get("replication") == source["REPLICA"]
                and meta.get("labels") == {"emlis": "production", "role": role}, "sealed-identity")
        tags[name] = receipt["etag"]

    # Reject inherited runtime grants even if each individual policy is empty.
    policy = q(P["CRM"] + "projects/" + number + ":getIamPolicy",
               {"options": {"requestedPolicyVersion": 3}})
    P["private"](policy)
    runtime = {f"serviceAccount:emlis-{r}@{project}.iam.gserviceaccount.com" for r in P["KINDS"]}
    runtime.add(f"principalSet://cloudresourcemanager.googleapis.com/projects/{number}/type/ServiceAccount")
    require(not any(runtime.intersection(row["members"]) for row in policy.get("bindings", [])),
            "project-wide-runtime-role")

    def verify(name):
        acl = q(P["SM"] + name + ":getIamPolicy?options.requestedPolicyVersion=3")
        require(acl.get("bindings", []) == [] and acl.get("etag") == tags[name], "sealed-access")

    # One metadata listing and one read per sealed policy. The trial never
    # resolves a sealed version; only the three AI references may reach its job.
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(verify, tags))
    registered(q, config)


def closed(q, config):
    check_jobs(q, config)
    state, _, _ = G["inspect"](q, config)
    require(state == "enabled", "log-guard")
    project, number = config["project"], config["number"]
    pins = json.loads((HERE / "private_images.json").read_bytes(), object_pairs_hook=P["unique"])
    require(pins["api"] == I["API_DIGEST"], "api-version")
    require(pins["worker"] == I["WORKER_DIGEST"], "worker-version")
    specs = G["FIRST"]["OFFLINE"]["plan"](project, number, pins)
    for role, expected in specs.items():
        P["check_state"](role, expected, q(A["endpoint"](config, role)))
    check_storage(q, config)


def location(config):
    return RUN + f'projects/{config["project"]}/locations/{REGION}/jobs'


def job(config, stamp, image, refs):
    project = config["project"]
    name = I["_repo"](project, stamp)
    prefix = I["HOST"] + "/" + project + "/" + name + "/trial@sha256:"
    require(refs == NAMES and re.fullmatch(re.escape(prefix) + "[a-f0-9]{64}", image), "job-source")
    task = P["resource"](project, "worker", "sha256:" + "0"*64, refs)["template"]
    unit, = task["containers"]
    unit["env"] = [v for v in unit["env"] if v["name"] in NAMES]
    unit.update(args=["--live"], image=image)
    task.update(maxRetries=0, timeout="610s")
    return {"labels": {"emlis": "measure", "emlis-stamp": stamp},
            "template": {"taskCount": 1, "parallelism": 1, "template": task}}


def wait(q, config, op, seconds=240):
    until = time.monotonic() + seconds
    pattern = rf'projects/({config["project"]}|{config["number"]})/locations/{REGION}/operations/[a-zA-Z0-9_.:-]+'
    while not op.get("done"):
        require(re.fullmatch(pattern, op["name"]) and time.monotonic() < until, "operation-timeout")
        time.sleep(3)
        op = q(RUN + op["name"])
    return "error" not in op


def owned(doc, spec, url, number, uid):
    target = url.removeprefix(RUN)
    require(doc["name"] in (target, re.sub(r"^projects/[^/]+/", "projects/" + number + "/", target))
            and doc.get("uid") and (not uid or doc["uid"] == uid) and doc.get("etag")
            and doc["labels"].items() >= spec["labels"].items(), "job-identity")
    return doc["uid"]


def ready(doc, spec, *, allow_failed=False):
    task = doc["template"]
    unit = task["template"]
    container, = unit["containers"]
    desired = spec["template"]["template"]
    source = desired["containers"][0]
    require(not doc.get("executionCount") and not doc.get("latestCreatedExecution")
            and not doc.get("reconciling") and not doc.get("deleteTime")
            and (doc["terminalCondition"]["state"] == "CONDITION_SUCCEEDED" or
                 (allow_failed and doc["terminalCondition"]["state"] == "CONDITION_FAILED"))
            and task["taskCount"] == task["parallelism"] == 1
            and unit.get("maxRetries") == 0 and unit["timeout"] == "610s"
            and unit["serviceAccount"] == desired["serviceAccount"]
            and not unit.get("volumes") and not unit.get("vpcAccess")
            and not any(container.get(k) for k in ("command", "volumeMounts", "workingDir"))
            and container["args"] == source["args"] and container["image"] == source["image"]
            and sorted(container["env"], key=lambda x: x["name"]) == source["env"], "job-drift")


def cleanup(q, config, spec, url, uid, *, expected_etag=None, before_run=False):
    try:
        doc = q(url)
    except HTTPError as exc:
        if exc.code == 404 and not uid:
            return
        raise
    uid = owned(doc, spec, url, config["number"], uid)
    if expected_etag is not None or before_run:
        require((not expected_etag or expected_etag == doc["etag"]) and not doc.get("executionCount")
                and not doc.get("latestCreatedExecution") and not doc.get("reconciling"), "job-changed")
        runs = q(url + "/executions?pageSize=1&showDeleted=true")
        require(not runs.get("nextPageToken") and not runs.get("executions"), "execution-found")
        latest = q(url)
        owned(latest, spec, url, config["number"], uid)
        require(latest["etag"] == doc["etag"] and not latest.get("executionCount")
                and not latest.get("latestCreatedExecution") and not latest.get("reconciling"), "job-changed")
    require(wait(q, config, q(url + "?" + urlencode({"etag": doc["etag"]}), None, "DELETE")), "job-delete")
    for delay in (0, 2, 4, 8):
        time.sleep(delay)
        try:
            doc = q(url)
        except HTTPError as exc:
            if exc.code == 404:
                return
            raise
        if doc.get("deleteTime") and doc.get("uid") == uid:
            return
    raise SystemExit("Emlis-STOP job-remains")


def summary(report):
    def integer(v, maximum=111):
        require(type(v) is int and 0 <= v <= maximum, "count")
        return v
    if "cmee_ms" in report:
        times = report["cmee_ms"]
        require(report.get("ok") is True and set(report) == {"ok", "cmee_ms"}
                and type(times) is list and len(times) == 5, "cmee-result")
        return "Emlis-CMEE-READY 5/5 ms=" + "/".join(str(integer(n, 540000)) for n in times)
    if "cmee_done" in report:
        stage = report["stage"]
        require(report.get("ok") is False and stage in ("start", "save", "worker", "model",
                "response", "question", "answer", "reread", "owner", "storage", "provider", "timeout",
                "connection", "payload", "counts"), "cmee-stage")
        done = integer(report["cmee_done"], 5)
        calls = integer(report["calls"], 5)
        received = integer(report["received"], calls)
        code = integer(report["code"], 599)
        return f"Emlis-STOP cmee-{stage} done={done} calls={calls} received={received} code={code}"
    if report.get("ok") is False:
        label = report["stage"]
        require(label in ("setup","storage","configuration","trial","timeout","connection",
                          "provider","payload","response","counts"), "stage")
        origin = report.get("origin","unknown")
        require(origin in ("unknown","bridge","generation"), "provider-class")
        counts = report.get("progress",[])
        require(type(counts) is list and len(counts)<=3, "progress")
        extra = []
        for n, row in zip(SIZES,counts):
            calls = integer(row["calls"],n)
            done = integer(row["completed"],calls)
            reread = integer(row["reread"],done)
            require(integer(row["users"])==n and row["status"] in {"ok","error","timeout"}
                    and (row["status"]!="ok" or reread==n),"progress")
            extra.append(f' {n}={row["status"]}/{calls}/{done}/{reread}/{integer(row["elapsed_ms"],540000)}')
        return (f'Emlis-STOP trial-{label} calls={integer(report.get("calls",0))} '
                f'received={integer(report.get("received",0))} code={integer(report.get("code",0),599)}'
                + (" origin="+origin if origin!="unknown" else "")+"".join(extra))
    require(report.get("ok") is True and len(report["rows"]) == 3, "results")
    parts = []
    for n, row in zip(SIZES, report["rows"]):
        require(all(integer(row[key]) == n for key in ("users","calls","saved","completed","reread")), "missing")
        peak = integer(row["peak"], min(n,20))
        require(peak > 0, "concurrency")
        within = integer(row["within_20s"], n)
        def seconds(group, key):
            value = row[group + "_ms"][key]
            require(type(value) in (int,float) and math.isfinite(value) and 0 <= value <= 540000, "duration")
            return f"{value/1000:.3f}"
        fields = [seconds("visible", k) for k in ("min","p50","p95","max")]
        fields += [str(within), str(peak)] + [seconds(g, "p95") for g in ("save","queue","provider","reply")]
        parts.append(str(n) + "=" + "/".join(fields))
    if any("eligible" in row for row in report["rows"]):
        flags = [integer(row.get("eligible"), n) for n, row in zip(SIZES, report["rows"])]
        require(flags[0] == 0 and min(flags[1:]) > 0, "worker-signals")
        require(all(row["peak"] <= 8 for row in report["rows"]), "concurrency")
        parts.append("flags=" + "/".join(map(str, flags)))
    return "Emlis-9B-READY " + " ".join(parts)


def result(q, config, name, success):
    params = dict(resourceNames=["projects/" + config["project"]], pageSize=2, orderBy="timestamp desc",
                  filter=(f'resource.type="cloud_run_job" AND resource.labels.job_name="{name}" AND '
                          f'resource.labels.location="{REGION}" AND textPayload:"{MARKER.strip()}"'))
    for delay in (0, 3, 5, 8, 13, 20, 25):
        time.sleep(delay)
        records = q(LOGS, params, "POST").get("entries", [])
        if records:
            require(len(records) == 1, "duplicate-report")
            payload = records[0]["textPayload"]
            require(payload.startswith(MARKER) and len(payload) <= 5000, "report-format")
            line = summary(json.loads(payload[len(MARKER):], object_pairs_hook=P["unique"]))
            require(success or line.startswith("Emlis-STOP"), "execution-status")
            return line
    raise SystemExit("Emlis-STOP " + ("result-timeout" if success else "execution-failed"))


def registered(q,config):
    # No Render session and no secret value read in the operator terminal.
    number,project = config["number"],config["project"]
    for ref in NAMES.values():
        path = f"projects/{number}/secrets/" + ref["secret"]
        meta = q(P["SM"]+path)
        require(meta.get("name")==path and meta.get("replication")==P["IMPORT"]["REPLICA"]
                and meta.get("labels")=={"emlis":"production","role":"worker"},"ai-location")
        url = P["SM"]+path
        policy = q(url+":getIamPolicy?options.requestedPolicyVersion=3")
        member = f"serviceAccount:emlis-worker@{project}.iam.gserviceaccount.com"
        require(policy.get("bindings")==[{"role":P["IMPORT"]["ACCESSOR"],"members":[member]}],"ai-policy")
        data = q(url+"/versions?pageSize=2")
        version, = data.get("versions",[])
        require(not data.get("nextPageToken") and version.get("state")=="ENABLED"
                and version.get("name")==path+"/versions/1","ai-version")
    return NAMES


def create_trial(q, config, name, spec):
    # A network error can arrive after Google accepted the create. Poll only the
    # exact unstarted job. Never use this approach for a lost execution request.
    url = location(config) + "/" + name
    try:
        for delay in (0, 30, 60, 90, 120):
            time.sleep(delay)
            try:
                op = q(location(config) + "?jobId=" + name, spec, "POST")
                break
            except HTTPError as exc:
                if exc.code != 403 or delay == 120:
                    raise
        require(wait(q, config, op), "create-failed")
        return
    except HTTPError as exc:
        if exc.code not in (408,500,502,503,504):
            raise
    except (OSError, HTTPException):
        pass
    uid = None
    for delay in (2, 4, 10, 20, 30, 45):
        time.sleep(delay)
        try:
            doc = q(url)
        except HTTPError as exc:
            if exc.code != 404:
                raise
            continue
        uid = owned(doc, spec, url, config["number"], uid)
        if doc.get("reconciling"):
            continue
        ready(doc, spec)
        executions = q(url + "/executions?pageSize=1&showDeleted=true")
        require(not executions.get("nextPageToken") and not executions.get("executions"), "execution-found")
        return uid
    raise SystemExit("Emlis-STOP create-unconfirmed")


def perform(config, q, stamp, *, registered_only=False, fresh=None, cmee=False):
    project = config["project"]
    name = I["_repo"](project, stamp)
    url = location(config) + "/" + name
    stage = "preflight"
    try:
        closed(q, config)
        require(sys.stdin.isatty(), "private-terminal")
        if cmee:
            require(registered_only, "cmee-registered")
            print("東京で架空の感情入力5件を1件ずつ確認します。Free・Plus・Premiumの初回と有料2プランの問い・回答を含みます。")
            print("既存9Bの呼出しは最大5回です。試験の利用料がかかり得ます。")
        else:
            print("東京で現在の受付と更新後のワーカーを使い、架空の1・10・100人の保存と返答を試します。最大8件が重なり利用料がかかり得ます。")
        print("本番DB・通知・決済は使いません。試験ジョブと保管先は終了時に削除します。")
        if registered_only:
            print("東京の登録済み3設定だけを使います。Renderには接続しません。")
        else:
            print("東京に残すのはワーカーのAI接続先・鍵・モデル名です。登録済みなら再利用します。")
            print("必要な場合だけRenderに一時ログインします。更新もできる権限ですが、3設定の読取と照合にだけ使い、すぐ解除します。")
        require(input("進める場合は yes を入力してください。\n").strip() in {"yes","はい"}, "cancelled")
        stage = "settings"
        print("接続設定を確認しています。キーの入力は不要です。",flush=True)
        refs = registered(q,config) if registered_only else S["prepare"](
            project,config["number"],apply=True,source=L["source"])
        require(refs == NAMES, "setting-references")
        ready_at = time.monotonic()+(0 if registered_only else 120)
        print("3件を照合しました。自動で試験と後片付けを進めます。画面は開いたままでお待ちください。",flush=True)
        upload_started = False

        def before_upload():
            nonlocal stage, upload_started
            stage = "pre-upload"
            closed(q, config)
            stage = "upload"
            upload_started = True

        stage = "image"
        try:
            image = I["build"](project, stamp, I["API_DIGEST"], before_upload=before_upload,serial_first=registered_only,
                               **({"cmee": True} if cmee else {}))
            require(upload_started and refs == NAMES, "pre-upload")
            stage = "pre-run"
            if fresh:
                q = fresh(config)
            remaining = ready_at - time.monotonic()
            if remaining > 0:
                print("Google側に読取権限が反映されるまで待ちます。", flush=True)
                time.sleep(remaining)
            closed(q, config)
            spec = job(config, stamp, image, refs)
            if cmee:
                spec["template"]["template"]["containers"][0]["args"] = ["--live", "--cmee"]
            uid = None
            stage = "create"
            try:
                pending_uid = create_trial(q, config, name, spec)
                stage = "identity"
                for delay in (0,2,5,10,15):
                    time.sleep(delay)
                    try:
                        doc = q(url)
                        break
                    except HTTPError as exc:
                        if exc.code != 404 or delay == 15:
                            raise
                uid = owned(doc, spec, url, config["number"], pending_uid)
                ready(doc, spec)
                check_jobs(q, config, name)
                stage = "run"
                print("架空入力の試験中です。終了まで画面を閉じないでください。", flush=True)
                ok = wait(q, config, q(url + ":run", {"etag": doc["etag"]}, "POST"), seconds=810)
                stage = "output"
                line = result(q, config, name, ok)
                if cmee:
                    require(line.startswith(("Emlis-CMEE-READY ", "Emlis-STOP ")), "wrong-trial")
                return line
            finally:
                original = sys.exc_info()[1]
                if original:
                    print("Emlis-DETAIL",stage,category(original),flush=True)
                try:
                    cleanup(q, config, spec, url, uid, before_run=stage in {"identity","create"})
                except (Exception, SystemExit, KeyboardInterrupt) as exc:
                    print("Emlis-DETAIL job",category(exc),flush=True)
                    raise SystemExit("Emlis-STOP check-job " + stamp + " stage=" + stage) from None
        finally:
            try:
                if upload_started:
                    print(finish_storage(config, stamp),flush=True)
            except (Exception, SystemExit, KeyboardInterrupt) as exc:
                prior = exc.__context__
                reason = category(exc)
                if prior:
                    reason += " prior=" + category(prior.__context__ or prior)
                raise SystemExit("Emlis-STOP check-cleanup " + stamp + " stage=" + stage + " reason=" + reason) from None
    except HTTPError as exc:
        raise SystemExit(f"Emlis-STOP {stage} HTTP-{exc.code}") from None
    except RuntimeError as exc:
        tag = str(exc)
        if not re.fullmatch("measure-[a-z-]{1,42}", tag):
            tag = stage
        raise SystemExit("Emlis-STOP " + tag) from None
    except (Exception, KeyboardInterrupt):
        raise SystemExit("Emlis-STOP " + stage) from None


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--registered-only",action="store_true")
    parser.add_argument("--after-create")
    parser.add_argument("--cmee", action="store_true")
    args=parser.parse_args()
    if not args.apply:
        print("Emlis-OFFLINE no cloud access")
        return
    config = G["target"]()
    if args.after_create is not None:
        require(args.registered_only,"registered-only")
        try:
            print("前回の未実行分だけを確認し、残っていれば片付けます。",flush=True)
            print(retire_unstarted(config, connection(config), args.after_create),flush=True)
        except (Exception, SystemExit, KeyboardInterrupt) as exc:
            raise SystemExit("Emlis-STOP previous-create " + category(exc)) from None
    with sealed_guard():
        outcome = perform(config, connection(config), "m" + secrets.token_hex(7),
                          registered_only=args.registered_only, fresh=connection, cmee=args.cmee)
    if outcome.startswith("Emlis-STOP"):
        raise SystemExit(outcome)
    print(outcome)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt):
        raise SystemExit("Emlis-STOP measure-auth") from None
