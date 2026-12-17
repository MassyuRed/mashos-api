"""Cloud Shell only. Build offline-tested code in a single-use Tokyo repository."""
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
FILES = ("Dockerfile", "trial.py", "database.py", "entry.py", "schema.json")
REGION = "asia-northeast1"
HOST = REGION + "-docker.pkg.dev"
API_DIGEST = "sha256:8a1c80ef9bad00eb86fd7ab99808a648b945365afb9568a4f00bc361057c0f81"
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
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError("measure-" + stage) from None
    if proc.returncode:
        # Do not print raw tool output, including any auth helper responses.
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


def build(project, stamp, digest):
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
        _run("build", ["docker", "build", "--platform=linux/amd64", "--build-arg",
                       "API_IMAGE=" + base, "-t", tag, str(context)], config, 900)
        try:
            report = _run("self-test", ["docker", "run", "--rm", "--network=none", "--read-only",
                                       "--tmpfs", "/tmp:rw,nosuid,nodev,size=384m", tag], config, 480)
            if not report.startswith('EMLIS_MEASURE_OFFLINE {"ok":true,'):
                raise RuntimeError("measure-self-test-report")
            _registry(project, "repositories", "create", name, "--repository-format=docker",
                      "--description=" + MARK, "--labels=emlis-measure=" + stamp)
            if not _owned(project, stamp):
                raise RuntimeError("measure-repository-missing")
            _run("push", ["docker", "push", tag], config, 900)
            result = _run("digest", ["docker", "image", "inspect", "--format",
                                     "{{json .RepoDigests}}", tag], config)
            try:
                references = json.loads(result)
            except ValueError:
                raise RuntimeError("measure-digest") from None
            if not (isinstance(references, list) and len(references) == 1
                    and re.fullmatch(re.escape(image) + r"@sha256:[a-f0-9]{64}", references[0])):
                raise RuntimeError("measure-digest")
            return references[0]
        finally:
            _run("local-image-cleanup", ["docker", "image", "rm", tag], config)
