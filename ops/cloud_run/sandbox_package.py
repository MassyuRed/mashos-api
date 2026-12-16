"""Build one deterministic Docker input from a pinned candidate, without any cloud access.

Use a new .tar file outside the source tree. The output is private build input,
not an OCI image. No previous working directory or arbitrary source is accepted.
"""
import argparse
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
STAGE = runpy.run_path(str(HERE / "stage.py"))
VERSIONS = json.loads((HERE / "sandbox_versions.json").read_text(encoding="utf-8"))
SECRET = re.compile(rb'-----BEGIN (?:[A-Z0-9]+ )?PRIVATE KEY-----|(?:sk_live_|rk_live_|whsec_|AIzaSy)[A-Za-z0-9_-]{16,}')


def digest(value):
    return sha256(value).hexdigest()


def reviewed_files(root, role):
    pinned = VERSIONS[role]
    raw = (root / "manifest.json").read_bytes()
    if digest(raw) != pinned["original_manifest"]:
        raise ValueError("Candidate differs from the reviewed stage")
    record = json.loads(raw)
    if record["runtime_argv"] is not None or record["role"] != role or not record["candidate_patches"]:
        raise ValueError("Not a sandbox candidate")
    inventory = {}
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("Unexpected filesystem object")
        if path.is_file():
            inventory[name] = path
    if inventory.keys() != set(record["sha256"]) | {"manifest.json"}:
        raise ValueError("Unexpected candidate file set")
    files = {}
    for name, expected in record["sha256"].items():
        content = inventory[name].read_bytes()
        if digest(content) != expected:
            raise ValueError("Staged file changed")
        files[name] = content
    versions = pinned["dependencies"]
    if not versions or any(not re.fullmatch("[a-z0-9][a-z0-9.-]*", k)
                           or not re.fullmatch("[0-9][A-Za-z0-9.+!-]*", v) for k, v in versions.items()):
        raise ValueError("Expected exact package versions")
    files["constraints.txt"] = "".join(f"{k}=={v}\n" for k, v in sorted(versions.items())).encode()
    files["Dockerfile"] = (HERE / "Dockerfile.sandbox").read_bytes()
    files["sandbox_entry.py"] = (HERE / "sandbox_entry.py").read_bytes()
    if any(SECRET.search(data) for data in files.values()):
        raise ValueError("Suspected credential in build input")
    record["sha256"] = {k:digest(v) for k, v in files.items()}
    record["sandbox"] = {"source_manifest":digest(raw), "mode":"startup-only"}
    files["manifest.json"] = (json.dumps(record, sort_keys=True, indent=2) + "\n").encode()
    return files


def write_tar(files, output):
    # Write the checked bytes, never a second read of the tree. No ownership,
    # timestamps, local paths, extra files, caches or symlinks enter the tar.
    with tarfile.open(fileobj=output, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for name, data in sorted(files.items()):
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            entry.mode = 0o444
            archive.addfile(entry, io.BytesIO(data))


def make(role, output, repo):
    if output.suffix != ".tar" or output.resolve().is_relative_to(repo.resolve()):
        raise ValueError("Use a new .tar outside the repository")
    with TemporaryDirectory(prefix="emlis-build-") as tmp:
        source = Path(tmp) / role
        STAGE["stage"](repo, role, source, candidate=True)
        files = reviewed_files(source, role)
    fd = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as target:
            write_tar(files, target)
        return dict(role=role, files=len(files), sha256=digest(output.read_bytes()),
                    manifest_sha256=digest(files["manifest.json"]), mode="startup-only")
    except BaseException:
        output.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=sorted(VERSIONS))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(make(args.role, args.output, HERE.parents[1]), sort_keys=True))
    except (ValueError, OSError, subprocess.CalledProcessError) as err:
        sys.exit(f"Build input rejected ({type(err).__name__}). Check pinned objects and output location.")
