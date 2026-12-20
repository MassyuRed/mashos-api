"""Pinned, owner-only first connection in Cloud Shell. Offline unless explicitly requested."""
from datetime import datetime
import hashlib
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
from urllib.error import HTTPError, URLError


FILES = {
    "access/bootstrap.py": "f02980b6d673d42d6213c41aee03c72f78cf896a416e0ecd6969631312750620",
    "access/repin.py": "94c5aae425e33fd917cdc2c273245a04f5f2903199c2dbf5084734527ea4ad6d",
    "access/project.py": "669c7bb5fcb53fecc21903f113ac0eb833a128331f8692eae68efe6ece783ec8",
    "provision/first.py": "d65048e26d73c9fcf9e8c45da308b5d88ebd7e7a940feb13a9f45fee1072af38",
    "provision/first.json": "ee7ea648e347aadf8392ccb1dcb7146b138a73bc54a519f9d7412d7c391248a3",
    "provision/offline.py": "f8909c944e91407b69b80a615881edfad1065c9088aa1352cbc290a534754803",
    "provision/create.py": "7fe1576cced7069db5899a7ecad7aec627011b42567b0617818140c1fba048bd",
    "provision/import_secrets.py": "b90c58036ffd224c55f87cdad3d696f51cdec6d1a06dbab6b46207da024250eb",
    "deploy/rollout.py": "c709cbe067b33f8c68b2ed813b0babe9232a965dfdfc8f932804044d5453e742",
    "provision/schedules.py": "d9aee64be764025776addd367bcf2b85b98a79b241622e5c5aa978c009d0c4e8",
    "provision/activate.py": "5b7310556bb4a5309d34ee2a7e7653f42702758ba6365f10d4dd73e5f86552c9",
    "provision/logging_guard.py": "2c4ffd42f775dee79047aa1b58926bb1c719b0816a3910261f05e984c03343cf",
    "provision/attach.py": "2432867c2ebc2b8c1cc7559f1e4d8228099547232d97f5f90baa5e8ceebf3147",
    "provision/from_render.py": "8f0345cc5e514ab30c9a7c55267e7a8fb771d40997a90b6a85c05127dd9115bf",
    "provision/measure_settings.py": "8889d5bb7ef15fbfb8f380d91af6827794c438f6346f682c9dcfc31e013dccfe",
    "provision/measure_login.py": "dbee903e781ed10ccc416ba7b234dbae708d8b6c86bf252b4a400408081d04c3",
    "provision/link_login.py": "89bd83e14a2f0d94291ba723194dd17246fbd4a77e88bfdf5262cab97f51e560",
    "provision/link_private.py": "30711226f553959cec8e5e5c2824da9351827e3744590833857902b75a138188",
    "provision/private_images.json": "170a77817e4957ac242f41a577af55599bb9c48715af91062dc152b87b99d226",
    "provision/play_notifications.py": "7f6e70535df71897ee6c48fefb35ba5fd7598c114a431bb72909cb766c56aad9",
    "provision/api_access.py": "0da73d6a5e16efdb4f8d0b08dff8f29a706b28c0c8bb29bcd2b1df05b9e9c6a6",
    "provision/timers.py": "8ff1ef4e727e95af8cd5373118e1b198b9efcb881727186f63603f5c8015a62d",
    "provision/handoff.py": "adf0aef4108f8901239a4e2626dc4cd2e5a9f93eaff1a759b4543f89cbe3e080",
    "provision/billing_probe.py": "c8f23f8bb7d2898f6d1453999070c1ceafaf20aafa8dbcea021ffce9496bdaad"
}


def prepare(root, revision):
    base = "https://raw.githubusercontent.com/MassyuRed/mashos-api/" + revision + "/ops/cloud_run/"
    for name, digest in FILES.items():
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        subprocess.run(["curl", "-q", "-fsS", "--proto", "=https", "--retry", "2", "--max-time", "60",
                        "--max-filesize", "524288", "-o", str(path), base + name], check=True)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise SystemExit("Emlis-STOP link-source")
    # Load the entire login path before asking for approval. No session starts on import.
    here = root / "provision"
    runpy.run_path(str(here / "link_login.py"))
    link = runpy.run_path(str(here / "link_private.py"))
    return link, link["load"](here / "private_images.json"), link["load"](here / "first.json")["target_hash"]


def handoff_status(link, timers, day):
    """Read the actual subscription and next dispatch. No secret values or test deliveries."""
    cfg = link["LOGGING"]["target"]()
    remote = link["ADMIN"]["connect"](cfg)
    def get(url):
        return remote(url)
    play, daily = "unknown", "unknown"
    try:
        p = link["PLAY"]
        project, = [x["projectId"] for x in link["FIRST"]["PROJECT"]["inventory"]()
                    if x["lifecycleState"] == "ACTIVE"
                    and hashlib.sha256(x["projectId"].encode()).hexdigest() == p["PROJECT_HASH"]]
        row = p["subscription"](get, project)
        if row == p["routed"](row, p["tokyo"](cfg)):
            play = "tokyo"
        elif row == p["routed"](row, p["RENDER"]):
            play = "render"
    except (Exception, SystemExit):
        pass
    try:
        project, s = cfg["project"], timers["S"]
        job = get(timers["scheduler"](project, "daily"))
        s["check_schedule"](project, "daily", job)
        first = s["stamp"](day + "T00:00:00+09:00")
        when = datetime.fromisoformat(job["scheduleTime"].replace("Z", "+00:00"))
        if when.tzinfo is not None:
            slot = "scheduled" if s["scheduled_minute"](when, first) else "different"
            daily = slot + " next=" + when.astimezone(s["JST"]).isoformat()
            code = (job.get("status") or {}).get("code")
            daily += " code=" + (str(code) if type(code) is int else "unset")
            daily += " attempted=" + str(int(bool(job.get("lastAttemptTime"))))
            doc, _, _, grant = timers["permissions"](get, cfg, "daily")
            daily += f" grant={int(grant)} runs={int(doc.get('executionCount', 0))}"
            daily += " latest=" + str(int(bool(doc.get("latestCreatedExecution"))))
    except (Exception, SystemExit):
        daily += " review"
    print("Emlis-CHECK play=" + play + " daily=" + daily)


def main(argv):
    if not argv:
        print("Emlis-OFFLINE no cloud access")
        return
    revision, *options = argv
    if not re.fullmatch("[a-f0-9]{40}", revision):
        raise SystemExit("Emlis-STOP revision")
    if options[:1] == ["--handoff-status"]:
        if len(options) != 2 or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", options[1]):
            raise SystemExit("Emlis-STOP status-day")
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise SystemExit("Emlis-STOP private-terminal")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            link, _, _ = prepare(root, revision)
            handoff_status(link, runpy.run_path(str(root / "provision/timers.py")), options[1])
        return
    if options[:1] == ["--release-policy"]:
        if len(options) != 2 or options[1] not in ("inspect", "apply"):
            raise SystemExit("Emlis-STOP policy-options")
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise SystemExit("Emlis-STOP private-terminal")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            link, _, _ = prepare(root, revision)
            runpy.run_path(str(root / "access/repin.py"))["run"](link, options[1])
        return
    if options[:1] == ["--timers"]:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise SystemExit("Emlis-STOP private-terminal")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            _, images, _ = prepare(root, revision)
            runpy.run_path(str(root / "provision/timers.py"))["run"](images, options[1:])
        return
    if options[:1] in (["--handoff"], ["--access"]):
        if len(options) != 2 or (options[0] == "--access" and options[1] not in ("inspect", "close")):
            raise SystemExit("Emlis-STOP handoff-options")
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise SystemExit("Emlis-STOP private-terminal")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            _, images, _ = prepare(root, revision)
            access = runpy.run_path(str(root / "provision/api_access.py"))
            if options[0] == "--access":
                access["main"](options[1:])
            else:
                runpy.run_path(str(root / "provision/handoff.py"))["run"](access, images, options[1])
        return
    if options[:1] == ["--play"]:
        if len(options) != 3 or options[2] not in ("inspect", "tokyo", "render"):
            raise SystemExit("Emlis-STOP play-options")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            link, _, _ = prepare(root, revision)
            link["PLAY"]["run"](link, *options[1:])
        return
    verify = options == ["--verify"]
    if not verify:
        if len(options) != 5 or options[0] not in ("--apply", "--stage") or options[3] != "endpoint":
            raise SystemExit("Emlis-STOP link-options")
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise SystemExit("Emlis-STOP private-terminal")
    with tempfile.TemporaryDirectory() as folder:
        link, images, target = prepare(Path(folder), revision)
        if verify:
            print("Emlis-LINK-VERIFIED")
            return
        _, api, origins, audience, project = options
        if hashlib.sha256(project.encode()).hexdigest() != link["PLAY"]["PROJECT_HASH"]:
            raise SystemExit("Emlis-STOP play-project")
        config = link["BRIDGE"]["CONFIG"]
        # Show only canonical, non-secret addresses. link_private rechecks the
        # selected production project, logging, internal ingress and image pins.
        if not all(config["origin"](x) and "onrender.com" not in x and not x.endswith("/")
                   for x in [api, *origins.split(",")]):
            raise SystemExit("Emlis-STOP link-origin")
        print("東京の受付", api)
        print("接続を許可するWebサイト", origins)
        print("Google Playの通知で照合する宛先", api + link["PLAY"]["PATH"])
        if options[0] == "--stage":
            link["run"](images, target, origins, audience, api, play_project=project, owner_login=True, stage=True)
            return
        link["run"](images, target, origins, audience, api, play_project=project, owner_login=True)


def explain(exc):
    # Do not expose exception text, locals, response bodies, resource IDs,
    # URLs or filenames supplied by an operator or remote server.
    stage = "link"
    approved = {Path(k).name for k in FILES if k.endswith(".py")}
    trace = exc.__traceback__
    while trace:
        module = Path(trace.tb_frame.f_code.co_filename).name
        if module in approved:
            stage = Path(module).stem + "-" + str(trace.tb_lineno)
        trace = trace.tb_next
    if isinstance(exc, HTTPError):
        prefixes = {"cloudscheduler": "scheduler", "cloudresourcemanager": "project",
                    "monitoring": "monitor", "pubsub": "play", "logging": "logs",
                    "run": "run", "iam": "iam", "secretmanager": "store"}
        for service, label in prefixes.items():
            if str(exc.url).startswith("https://" + service + ".googleapis.com/"):
                stage += "-" + label
                break
        reason = "HTTP-" + str(int(exc.code))
    else:
        reason = next((label for cls, label in (
            (KeyError, "field"), (IndexError, "list"), (TypeError, "type"),
            (PermissionError, "permission"), (TimeoutError, "timeout"), (URLError, "transport"),
            (ValueError, "format"), (OSError, "io"), (subprocess.SubprocessError, "process"),
            (RuntimeError, "runtime"), (AttributeError, "shape")) if isinstance(exc, cls)), "check")
    return "Emlis-STOP " + stage + "-" + reason


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        raise SystemExit("Emlis-STOP interrupted") from None
    except Exception as exc:
        raise SystemExit(explain(exc)) from None
