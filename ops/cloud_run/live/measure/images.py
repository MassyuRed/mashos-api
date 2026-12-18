"""Cloud Shell only. Build offline-tested code in a single-use Tokyo repository."""
import base64
import json
import time
import os
from pathlib import Path
import re
import runpy
import subprocess
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
FILES = ("Dockerfile", "trial.py", "split.py", "database.py", "entry.py", "cmee.py", "schema.json")
REGION = "asia-northeast1"
HOST = REGION + "-docker.pkg.dev"
API_DIGEST = "sha256:8a1c80ef9bad00eb86fd7ab99808a648b945365afb9568a4f00bc361057c0f81"
WORKER_DIGEST = "sha256:51f14430b6d46920af95d283e4fa18ccf83e5a4be5f10843861732639927d9a3"
MARK = "Emlis disposable synthetic reply trial"


def _repo(project, stamp):
    if not (re.fullmatch(r"emlis-prod-[a-f0-9]{16}", project)
            and re.fullmatch(r"[a-z0-9][a-z0-9-]{6,30}[a-z0-9]", stamp)):
        raise RuntimeError("measure-image-scope")
    return "emlis-measure-" + stamp


def _run(stage, command, config=None, timeout=180):
    env = dict(os.environ, CLOUDSDK_CORE_LOG_HTTP="false", CLOUDSDK_CORE_DISABLE_FILE_LOGGING="true",
               CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK="true")
    if config:
        env["DOCKER_CONFIG"] = str(config)
    try:
        proc = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                              env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError("measure-" + stage + "-timeout") from None
    except OSError:
        raise RuntimeError("measure-" + stage + "-client") from None
    if proc.returncode:
        # Never return a URL, digest, token or raw diagnostic as an error.
        if stage.startswith("local-") and b"no such image" in proc.stderr.lower():
            return ""
        if stage in ("push","publish","remote","build","credential","pull"):
            combined = (proc.stdout + proc.stderr).lower()
            for reason, pattern in (
                ("auth", rb"unauthorized|unauthenticated|credentials|401 |authentication required"),
                ("denied", rb"permission|denied|forbidden|403 "),
                ("missing", rb"not found|does not exist|name unknown|404 "),
                ("quota", rb"quota|too many requests|429 "),
                ("space", rb"no space left|disk full"),
                ("transport", rb"reset by peer|broken pipe|timeout|timed out|unexpected eof|connection refused"),
                ("format", rb"manifest|unsupported|invalid media|unknown flag|attestation"),
                ("service", rb"bad gateway|unavailable|internal server error|502 |503 |504 "),
            ):
                if re.search(pattern, combined):
                    raise RuntimeError("measure-" + stage + "-" + reason)
        raise RuntimeError("measure-" + stage)
    return proc.stdout.decode("utf-8", errors="replace")


def _registry(project, *args):
    out = _run("registry-" + args[1], [
        "gcloud", "artifacts", *args, "--project=" + project, "--location=" + REGION,
        "--quiet", "--format=json",
    ])
    if args[1] == "list":
        try:
            rows = json.loads(out)
        except ValueError:
            raise RuntimeError("measure-registry-response") from None
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise RuntimeError("measure-registry-response")
        return rows


def _owned(project, stamp):
    name = _repo(project, stamp)
    path = f"projects/{project}/locations/{REGION}/repositories/{name}"
    rows = _registry(project, "repositories", "list")
    matches = [r for r in rows if r.get("name", "").split("/")[-1] == name]
    if not matches:
        return False
    row = matches[0]
    if (len(matches) != 1 or row.get("name") != path or row.get("format") != "DOCKER"
            or row.get("description") != MARK or row.get("labels", {}).get("emlis-measure") != stamp
            or row.get("mode", "STANDARD_REPOSITORY") != "STANDARD_REPOSITORY"):
        raise RuntimeError("measure-repository-identity")
    packages = _registry(project, "packages", "list", "--repository=" + name)
    if any(p.get("name") != path + "/packages/trial" for p in packages):
        raise RuntimeError("measure-unexpected-package")
    return True


def cleanup(project, stamp):
    """Call after the trial job is gone, also safe after a partial or failed push."""
    name = _repo(project, stamp)
    if _owned(project, stamp):
        _registry(project, "repositories", "delete", name)
        if _owned(project, stamp):
            raise RuntimeError("measure-repository-remains")



def _remote(project, tag):
    return _run("remote", ["gcloud","artifacts","docker","images","describe",tag,
                "--project="+project,"--quiet","--format=value(image_summary.digest)"]).strip()


def _confirm(project, image, digest):
    if not re.fullmatch("sha256:[0-9a-f]{64}",digest):
        raise RuntimeError("measure-digest")
    for delay in (0, 3, 8, 20):
        time.sleep(delay)
        try:
            found = _remote(project, image+":once")
        except RuntimeError:
            if delay == 20:
                raise
            continue
        if found and found != digest:
            raise RuntimeError("measure-digest-conflict")
        if found == digest:
            return image+"@"+digest
    raise RuntimeError("measure-digest-missing")


def _serial(project,image):
    token = _run("credential", ["gcloud","auth","print-access-token",
                  "--project="+project,"--quiet"]).strip()
    if not re.fullmatch(r"[!-~]{20,8192}",token):
        raise RuntimeError("measure-credential")
    module = runpy.run_path(str(HERE / "monolithic.py"))
    return module["publish"](project,image,token)


def _worker_base(project):
    return f"{HOST}/{project}/emlis-production/emlis-worker@{WORKER_DIGEST}"


def _build_args(project, base):
    return ["--build-arg", "API_IMAGE=" + base,
            "--build-arg", "WORKER_IMAGE=" + _worker_base(project)]


def _upload(project, image, base, context, *, serial_first=False):
    # Never replace the operator's Docker config. Pass a short-lived token
    # through an anonymous subprocess pipe, then a private memory-backed file.
    tag = image + ":once"
    if not Path("/dev/shm").is_dir():
        raise RuntimeError("measure-private-memory")
    with TemporaryDirectory(prefix="emlis-push-",dir="/dev/shm") as directory:
        config = Path(directory)
        token = _run("credential", ["gcloud","auth","print-access-token",
                     "--project="+project,"--quiet"]).strip()
        if not re.fullmatch(r"[!-~]{20,8192}",token):
            raise RuntimeError("measure-credential")
        encoded = base64.b64encode(("oauth2accesstoken:"+token).encode()).decode("ascii")
        auth = config/"config.json"
        auth.touch(mode=0o600,exist_ok=False)
        auth.write_text(json.dumps({"auths":{HOST:{"auth":encoded}}}))
        del token, encoded
        # The build was validated before creating this temporary registry.
        # Use one platform, without a manifest list of missing attestations.
        time.sleep(6)
        attempted = ""
        if serial_first:
            print("東京へ順に送信しています。",flush=True)
            try:
                digest = _serial(project,image)
            except RuntimeError as exc:
                attempted = str(exc).removeprefix("measure-")
                if attempted.endswith(("-conflict","-digest")):
                    raise
                if not re.fullmatch(r"[a-z-]{1,36}",attempted):
                    attempted = "serial"
            else:
                return _confirm(project,image,digest)
        try:
            out = _run("push",["docker","push",tag],config,600)
        except RuntimeError as failure:
            primary = str(failure).removeprefix("measure-")
        else:
            match = re.search(r"\bdigest:\s*(sha256:[0-9a-f]{64})\b",out)
            if match:
                return _confirm(project,image,match[1])
            primary = "push-report"
        if attempted:
            primary=attempted
        elif primary in ("push-transport","push-timeout","push-service"):
            print("通信を再確認し、足りない部分だけを順に送信します。",flush=True)
            try:
                digest = _serial(project,image)
            except RuntimeError as exc:
                reason = str(exc).removeprefix("measure-")
                if not re.fullmatch(r"[a-z-]{1,36}",reason):
                    reason = "serial"
                primary = reason
            else:
                return _confirm(project,image,digest)
        # BuildKit uploads via its own registry exporter. No new job, secret
        # or inference in this path. Always self-test the final digest again.
        print("一時保管先へ別の送信方法で再試行します。",flush=True)
        meta = config/"result.json"
        time.sleep(12)
        try:
            _run("publish",["docker","buildx","build","--push","--platform=linux/amd64",
                 "--sbom=false","--provenance=false","--metadata-file",str(meta),
                 *_build_args(project, base),"-t",tag,str(context)],config,750)
        except RuntimeError as failure:
            raise RuntimeError("measure-"+primary+"-"+str(failure).removeprefix("measure-")) from None
        try:
            digest = json.loads(meta.read_bytes())["containerimage.digest"]
        except (OSError,ValueError,TypeError,KeyError):
            raise RuntimeError("measure-publish-report") from None
        return _confirm(project,image,digest)


def _self_test(tag, config, *, cmee=False):
    report = _run("self-test", ["docker", "run", "--rm", "--network=none", "--read-only",
                  "--tmpfs", "/tmp:rw,nosuid,nodev,size=384m", tag, *(["--cmee"] if cmee else [])], config, 480)
    if cmee and not report.startswith('EMLIS_MEASURE_OFFLINE {"ok":true,"cmee_ms":['):
        raise RuntimeError("measure-cmee-offline")
    if not report.startswith('EMLIS_MEASURE_OFFLINE {"ok":true,'):
        raise RuntimeError("measure-self-test-report")


def build(project, stamp, digest, *, before_upload, serial_first=False, cmee=False):
    """The caller owns cleanup(project, stamp) in a finally block."""
    name = _repo(project, stamp)
    if digest != API_DIGEST:
        raise RuntimeError("measure-api-digest")
    base = f"{HOST}/{project}/emlis-production/emlis-api@{digest}"
    image = f"{HOST}/{project}/{name}/trial"
    tag = image + ":once"
    with TemporaryDirectory(prefix="emlis-image-") as temp:
        context, config = Path(temp) / "context", Path(temp) / "docker"
        context.mkdir()
        config.mkdir()
        for filename in FILES:
            src = HERE / filename
            if src.is_symlink() or not src.is_file():
                raise RuntimeError("measure-build-context")
            (context / filename).write_bytes(src.read_bytes())
        # Per-process credential helper. Neither an exported token nor a persistent login.
        (config / "config.json").write_text(json.dumps({"credHelpers": {HOST: "gcloud"}}))
        if _owned(project, stamp):
            raise RuntimeError("measure-repository-exists")
        args = [*_build_args(project, base), "-t", tag, str(context)]
        common = ["docker", "build", "--platform=linux/amd64"]
        try:
            _run("build", [*common, "--provenance=false", "--sbom=false", *args], config, 900)
        except RuntimeError as exc:
            if str(exc)!="measure-build-format":
                raise
            _run("build", [*common,*args],config,900)
        try:
            _self_test(tag,config,cmee=cmee)
            # No cloud repository exists during an operator wait or cancellation.
            before_upload()
            _registry(project, "repositories", "create", name, "--repository-format=docker",
                      "--description=" + MARK, "--labels=emlis-measure=" + stamp)
            if not _owned(project, stamp):
                raise RuntimeError("measure-repository-missing")
            ref = _upload(project,image,base,context,serial_first=serial_first)
            for delay in (0,4,12):
                time.sleep(delay)
                try:
                    _run("pull", ["docker","pull",ref],config,600)
                    break
                except RuntimeError as exc:
                    if delay==12 or str(exc) not in {"measure-pull-transport","measure-pull-service"}:
                        raise
            try:
                _self_test(ref,config,cmee=cmee)
            finally:
                _run("local-reference-cleanup",["docker","image","rm",ref],config)
            return ref
        finally:
            _run("local-image-cleanup", ["docker", "image", "rm", tag], config)
