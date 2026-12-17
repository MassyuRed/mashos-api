"""Create a clean, single-role build directory from an exact application commit."""
import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
OPS = HERE.parent
REPO = OPS.parents[1]
SOURCE = runpy.run_path(str(OPS / "stage.py"))
TARGETS = SOURCE["TARGETS"]
APP = SOURCE["INFERENCE"]
SECRET = re.compile(rb'-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----|(?:sk_live_|rk_live_|whsec_|AIzaSy)[A-Za-z0-9_-]{16,}')


def constraints(role):
    # The dependency graph is per role. Only reuse the reviewed version numbers,
    # not the sandbox manifest, command, patched files or test dependencies.
    versions = json.loads((OPS / "sandbox_versions.json").read_bytes())[role]["dependencies"]
    if not versions or any(not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", name)
                           or not re.fullmatch(r"[0-9][A-Za-z0-9.+!-]*", version)
                           for name, version in versions.items()):
        raise ValueError("Invalid dependency pins")
    return "".join(f"{name}=={version}\n" for name, version in sorted(versions.items())).encode()


def cron_adapter(role):
    # Reuse the two already tested count-only adapters, never the fixture loader,
    # offline launcher, or the old CLI that prints per-user errors to stdout.
    source = (OPS / "cron_entry.py").read_text(encoding="utf-8")
    selected = [node for node in ast.parse(source).body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name in {"_count", "_" + role}]
    if [node.name for node in selected] != ["_count", "_" + role]:
        raise ValueError("Missing cron adapter")
    return ("\n\n".join(ast.get_source_segment(source, node) for node in selected)
            + f"\n\nexecute = _{role}\n").encode()


def files_for(role, commit, repo):
    if (role not in TARGETS or not re.fullmatch(r"[a-f0-9]{40}", commit)
            or SOURCE["git"](repo, "cat-file", "-t", commit) != b"commit\n"):
        raise ValueError("Expected a local commit object")
    _, expected, original_argv = TARGETS[role]
    req = f"{APP}/requirements.txt" if role == "api" else "requirements.txt"
    files = dict(SOURCE["blobs"](repo, commit, req, expected))
    if role == "worker" and f"{APP}/astor_worker.py" not in files:
        raise ValueError("Missing worker")
    for name in ("verify.py", "start_api.py"):
        files[name] = (OPS / name).read_bytes()
    files["launch.py"] = (HERE / "launch.py").read_bytes()
    if role in {"push", "daily"}:
        files["schedule.py"] = cron_adapter(role)
    files["constraints.txt"] = constraints(role)
    argv = ["python", "-B", "launch.py", role]
    docker = (HERE / "Dockerfile.in").read_text(encoding="utf-8")
    if role in {"push", "daily"}:
        docker += "COPY schedule.py ./\n"
    docker += f'LABEL org.opencontainers.image.revision="{commit}" app.emlis.role="{role}"\n'
    docker += "RUN --network=none python -B verify.py\nENTRYPOINT " + json.dumps(argv) + "\n"
    files["Dockerfile"] = docker.encode()
    for path, data in files.items():
        if SECRET.search(data) or any(ord(ch) < 32 or ch == "\\" for ch in path):
            raise ValueError("Unusable release input")
    record = {"role": role, "commit": commit, "requirements_blob": expected,
              "runtime_argv": argv, "source_argv": original_argv, "candidate_patches": {},
              "sha256": {name: sha256(data).hexdigest() for name, data in files.items()}}
    files["manifest.json"] = (json.dumps(record, sort_keys=True, indent=2) + "\n").encode()
    return files


def build(role, commit, output, repo=REPO):
    files = files_for(role, commit, repo)
    output.mkdir(mode=0o700)
    try:
        for path, data in files.items():
            dest = output / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as fh:
                fh.write(data)
    except BaseException:
        shutil.rmtree(output)
        raise
    return {"role": role, "source": commit, "files": len(files),
            "manifest_sha256": sha256(files["manifest.json"]).hexdigest()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=sorted(TARGETS))
    parser.add_argument("commit")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.role, args.commit, args.output), sort_keys=True))
    except (KeyError, ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Release context rejected ({type(exc).__name__}). Check source, pins and destination.")
