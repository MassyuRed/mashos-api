"""One-shot synthetic first reply measurement. No routing changes or live database."""
import argparse
import json
import math
from pathlib import Path
import re
import runpy
import secrets
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode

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


def check_jobs(q, config, active=None):
    jobs = q(location(config) + "?pageSize=100&fields=jobs(name),nextPageToken")
    names = [row["name"].split("/")[-1] for row in jobs.get("jobs", [])]
    expected = {"emlis-daily", "emlis-push"}
    if active:
        expected.add(active)
    require(not jobs.get("nextPageToken") and len(names) == len(expected)
            and set(names) == expected, "inspect-existing-jobs")


def closed(q, config):
    check_jobs(q, config)
    state, _, _ = G["inspect"](q, config)
    require(state == "enabled", "log-guard")
    project, number = config["project"], config["number"]
    pins = json.loads((HERE / "private_images.json").read_bytes(), object_pairs_hook=P["unique"])
    require(pins["api"] == I["API_DIGEST"], "api-version")
    specs = G["FIRST"]["OFFLINE"]["plan"](project, number, pins)
    for role, expected in specs.items():
        P["check_state"](role, expected, q(A["endpoint"](config, role)))
    # The worker identity must still be free of production database and delivery secrets.
    inventory = q(P["SM"] + f"projects/{number}/secrets?pageSize=100&fields=secrets(name),nextPageToken")
    allowed = {f"projects/{number}/secrets/" + value["secret"] for value in NAMES.values()}
    require(not inventory.get("nextPageToken")
            and {item["name"] for item in inventory.get("secrets", [])} <= allowed, "other-settings")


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


def ready(doc, spec):
    task = doc["template"]
    unit = task["template"]
    container, = unit["containers"]
    desired = spec["template"]["template"]
    source = desired["containers"][0]
    require(not doc.get("executionCount") and not doc.get("latestCreatedExecution")
            and not doc.get("reconciling") and not doc.get("deleteTime")
            and doc["terminalCondition"]["state"] == "CONDITION_SUCCEEDED"
            and task["taskCount"] == task["parallelism"] == 1
            and unit.get("maxRetries") == 0 and unit["timeout"] == "610s"
            and unit["serviceAccount"] == desired["serviceAccount"]
            and not unit.get("volumes") and not unit.get("vpcAccess")
            and not any(container.get(k) for k in ("command", "volumeMounts", "workingDir"))
            and container["args"] == source["args"] and container["image"] == source["image"]
            and sorted(container["env"], key=lambda x: x["name"]) == source["env"], "job-drift")


def cleanup(q, config, spec, url, uid):
    try:
        doc = q(url)
    except HTTPError as exc:
        if exc.code == 404 and not uid:
            return
        raise
    owned(doc, spec, url, config["number"], uid)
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


def perform(config, q, stamp, *, registered_only=False):
    project = config["project"]
    name = I["_repo"](project, stamp)
    url = location(config) + "/" + name
    stage = "preflight"
    try:
        closed(q, config)
        require(sys.stdin.isatty(), "private-terminal")
        print("東京で架空の1・10・100人の保存とAIの返答を試します。最大8件が重なり利用料がかかり得ます。")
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
            image = I["build"](project, stamp, I["API_DIGEST"], before_upload=before_upload,serial_first=registered_only)
            require(upload_started and refs == NAMES, "pre-upload")
            stage = "pre-run"
            remaining = ready_at - time.monotonic()
            if remaining > 0:
                print("Google側に読取権限が反映されるまで待ちます。", flush=True)
                time.sleep(remaining)
            closed(q, config)
            spec = job(config, stamp, image, refs)
            uid = None
            stage = "create"
            try:
                for delay in (0, 30, 60, 90, 120):
                    time.sleep(delay)
                    try:
                        op = q(location(config) + "?jobId=" + name, spec, "POST")
                        break
                    except HTTPError as exc:
                        # Retry only a refused create. Never retry an accepted operation or :run.
                        if exc.code != 403 or delay == 120:
                            raise
                require(wait(q, config, op), "create-failed")
                stage = "identity"
                doc = q(url)
                uid = owned(doc, spec, url, config["number"], None)
                ready(doc, spec)
                check_jobs(q, config, name)
                stage = "run"
                print("架空入力の試験中です。終了まで画面を閉じないでください。", flush=True)
                ok = wait(q, config, q(url + ":run", {"etag": doc["etag"]}, "POST"), seconds=810)
                stage = "output"
                return result(q, config, name, ok)
            finally:
                try:
                    cleanup(q, config, spec, url, uid)
                except (Exception, SystemExit, KeyboardInterrupt):
                    raise SystemExit("Emlis-STOP check-job " + stamp) from None
        finally:
            try:
                if upload_started:
                    line = F["finish_current"](F["session"](project),project,config["number"],stamp)
                    print(line,flush=True)
                    require(line=="Emlis-CLEAN storage=0 job=0 settings=3/3","incomplete-cleanup")
            except (Exception, SystemExit, KeyboardInterrupt):
                raise SystemExit("Emlis-STOP check-cleanup " + stamp + " stage=" + stage) from None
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
    args=parser.parse_args()
    if not args.apply:
        print("Emlis-OFFLINE no cloud access")
        return
    config = G["target"]()
    outcome = perform(config, A["connect"](config), "m" + secrets.token_hex(7),registered_only=args.registered_only)
    if outcome.startswith("Emlis-STOP"):
        raise SystemExit(outcome)
    print(outcome)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt):
        raise SystemExit("Emlis-STOP measure-auth") from None
