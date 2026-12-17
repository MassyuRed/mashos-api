"""Interactive Cloud Shell installation. Both sibling files must be verified first.

python3 -I -B project.py --policy-sha REVIEWED_PUBLISH_COMMIT
Only the final READY line contains routing identifiers. Never post it publicly.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time


def sibling():
    # -I omits the script directory from sys.path. Load only the verified sibling.
    spec = importlib.util.spec_from_file_location(
        "emlis_bootstrap", Path(__file__).resolve().with_name("bootstrap.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


boot = sibling()
require = boot.require
PREFIX = "emlis-prod-"
LABEL = "emlis-managed"
PURPOSE = "production-v1"


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def inventory():
    # Listing must also work with no default project selected in Cloud Shell.
    response = subprocess.run(
        ["gcloud", "projects", "list", "--quiet",
         "--format=json(projectId,projectNumber,name,lifecycleState,labels)"],
        env=dict(os.environ, CLOUDSDK_CORE_LOG_HTTP="false", CLOUDSDK_CORE_DISABLE_FILE_LOGGING="true",
                 CLOUDSDK_CORE_DISABLE_USAGE_REPORTING="true",
                 CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK="true"),
        stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=120)
    require(response.returncode == 0 and not re.search(
        "partial|unreachable|incomplete|failed|error:", response.stderr, re.I), "projects-list")
    projects = json.loads(response.stdout)
    require(isinstance(projects, list) and all(p.get("projectId") for p in projects), "inventory")
    return projects


def checked_number(row, project, name):
    number = str(row.get("projectNumber", ""))
    require(row.get("projectId") == project and row.get("name") == name
            and row.get("lifecycleState") == "ACTIVE"
            and re.fullmatch("[1-9][0-9]{4,19}", number), "project-identity")
    return number


def managed(row, source, project):
    labels = row.get("labels") or {}
    require(re.fullmatch(PREFIX + "[0-9a-f]{16}", project) and source != project
            and digest(project) not in boot.EXCLUDED
            and labels.get(LABEL) == PURPOSE
            and labels.get("emlis-origin") == digest(source + "/" + project)[:24],
            "unmanaged-project")
    return checked_number(row, project, boot.MARK)


def discover():
    rows = inventory()
    sources = [p for p in rows if digest(p["projectId"]) == boot.VALIDATION]
    require(len(sources) == 1, "validation")
    source = sources[0]["projectId"]
    checked_number(sources[0], source, "Emlis Validation")
    candidates = [p for p in rows if p.get("name") == boot.MARK
                  or p["projectId"].startswith(PREFIX)
                  or (p.get("labels") or {}).get(LABEL) == PURPOSE]
    require(len(candidates) <= 1, "multiple-targets")
    if not candidates:
        return source, None, None
    target = candidates[0]["projectId"]
    return source, target, managed(candidates[0], source, target)


def billing(project):
    info = boot.gcloud(project, "billing-check", "billing", "projects", "describe", project)
    require(info.get("projectId") == project, "billing-identity")
    account = info.get("billingAccountName", "")
    # The API omits default-valued fields on some clients. A closed account
    # is still associated with the project and must never be replaced.
    if account == "" and info.get("billingEnabled", False) is False:
        return None
    require(info.get("billingEnabled") is True
            and re.fullmatch(r"billingAccounts/[A-Z0-9]{6}-[A-Z0-9]{6}-[A-Z0-9]{6}", account),
            "billing-inactive")
    return account.split("/")[1]


def check_new_project(source, project, number):
    # Project search can lag a successful create. Detect simultaneous installs
    # before linking either new project, not only after assigning access.
    for wait in (0, 2, 4, 8, 15, 20, 30, 40):
        time.sleep(wait)
        selected = discover()
        if selected == (source, project, number):
            return
        require(selected == (source, None, None), "selection-changed")
    raise SystemExit("Emlis-STOP project-visibility")


def check_unlinked_project(project):
    # Resuming an interrupted create is allowed. Re-enabling billing after
    # deployment might restart old workloads, so never do that here.
    services = boot.gcloud(project, "prior-use", "services", "list", "--enabled")
    blocked = {name + ".googleapis.com" for name in (
        "run", "cloudscheduler", "artifactregistry", "cloudfunctions", "compute", "sqladmin",
        "container", "appengine", "firebase", "firebasehosting", "fcm",
    )}
    require(isinstance(services, list) and
            not blocked.intersection(item["config"]["name"] for item in services), "prior-use")


def confirm(resume, linked):
    require(sys.stdin.isatty(), "interactive-shell-required")
    if resume:
        print("前回この手順で作成した Emlis Production の設定を再開します。")
    else:
        print("Google Cloud に本番専用の Emlis Production を新しく作成します。")
    if not linked:
        print("検証用と同じ有効な請求先に接続します。今後の利用分はこの請求先に課金されます。")
    else:
        print("検証用と同じ請求先に接続済みです。今後の利用分はこの請求先に課金されます。")
    print("配備用の API、実行アカウント、東京の非公開の保存先、指定した GitHub 処理の短時間認証を設定します。")
    print("サーバーの起動、データ移行、秘密鍵の作成、Render の変更は行いません。")
    require(input("進めますか？ 続ける場合は yes、やめる場合は no を入力してください。\n").strip().lower()
            in ("yes", "はい"), "cancelled")


def install(policy_sha, *, resume_only=False):
    boot.identity(policy_sha)
    source, project, number = discover()
    if resume_only:
        # The preceding invocation already confirmed creation by direct lookup.
        # Never create an additional target just because search is still behind.
        for delay in (3, 6, 12, 18, 25, 35):
            if project:
                break
            print("本番用プロジェクトが一覧に表示されるのを待っています。", flush=True)
            time.sleep(delay)
            source, project, number = discover()
        require(project is not None and number, "resume-not-visible")
    account = billing(source)
    require(account, "validation-billing")
    linked = billing(project) if project else None
    require(linked in (None, account), "different-billing")
    confirm(bool(project), bool(linked))
    require(discover() == (source, project, number) and billing(source) == account, "selection-changed")
    if not project:
        project = PREFIX + secrets.token_hex(8)
        origin = digest(source + "/" + project)[:24]
        print("本番専用プロジェクトを作成しています。", flush=True)
        # Put the markers on the creation request itself, including on a timeout.
        boot.gcloud(project, "create", "projects", "create", project, "--name=" + boot.MARK,
                    f"--labels={LABEL}={PURPOSE},emlis-origin={origin}", "--no-enable-cloud-apis")
    target = boot.gcloud(project, "target", "projects", "describe", project)
    actual = managed(target, source, project)
    require(number in (None, actual), "number-changed")
    if number is None:
        check_new_project(source, project, actual)
    elif not linked:
        check_unlinked_project(project)
    require(billing(project) == linked, "billing-changed")
    if not linked:
        print("検証用と同じ請求先に接続しています。", flush=True)
        boot.gcloud(project, "link", "billing", "projects", "link", project, "--billing-account=" + account)
        for delay in (1, 2, 4, 8, 15):
            time.sleep(delay)
            observed = billing(project)
            if observed:
                break
        require(observed == account, "billing-link")
    print("東京への配備に使う権限と保存先を設定しています。数分かかる場合があります。", flush=True)
    boot.Setup(project, actual, policy_sha, apply=True, bind=False).run()
    require(discover() == (source, project, actual) and billing(project) == account, "final-check")
    print("Emlis-PRODUCTION-READY " + actual + ":" + project)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--policy-sha", required=True)
    parser.add_argument("--resume-only", action="store_true")
    args = parser.parse_args()
    install(args.policy_sha, resume_only=args.resume_only)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Emlis-STOP interrupted")
    except subprocess.TimeoutExpired:
        raise SystemExit("Emlis-STOP timeout")
    except Exception:
        raise SystemExit("Emlis-STOP response")
