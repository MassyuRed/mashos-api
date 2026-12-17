"""Build a detached shared API/worker source tree from one reviewed Git revision.

Run from the repository root using
    python -B -m ops.cloud_run.live.combined <new-empty-directory-name>
No checkout, index, deployed resource or live DB is modified.
"""
import argparse
import ast
import io
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

from .prepare import INFERENCE, OPS, STAGE, prepare

REPOSITORY = OPS.parents[1]


def _files(directory):
    return {p.relative_to(directory) for p in directory.rglob("*") if p.is_file()}


def _archive(base, revision):
    data = STAGE["git"](REPOSITORY, "archive", "--format=tar", revision, "--", str(INFERENCE))
    with tarfile.open(fileobj=io.BytesIO(data)) as arc:
        for member in arc:
            name = Path(member.name)
            if ".." in name.parts or name.is_absolute():
                raise ValueError("Invalid archive path")
            if member.isdir():
                continue
            if not member.isfile() or INFERENCE not in name.parents:
                raise ValueError("Unexpected runtime member")
            out = base / name
            out.parent.mkdir(parents=True, exist_ok=True)
            with arc.extractfile(member) as source, out.open("xb") as target:
                shutil.copyfileobj(source, target)
            out.chmod(member.mode & 0o755)
    expected = STAGE["git"](REPOSITORY,"ls-tree","-rz","--name-only",revision,"--",str(INFERENCE))
    if _files(base) != {Path(p.decode()) for p in expected.split(b"\0") if p}:
        raise ValueError("Incomplete runtime archive")


def _combine(base, api, worker):
    """The two roles share logging/privacy fixes. Reconcile all divergent hunks."""
    original, left, right = (_files(root) for root in (base, api, worker))
    if original - (left & right):
        raise ValueError("Unexpected deletion from runtime tree")
    # Both prepares first redact the logs. Merge from that common ancestor
    # so that adjacent strict notification checks survive this shared edit.
    ancestor = base.parent / "common"
    redacted = ["api_emotion_submit.py","supabase_client.py"]
    (ancestor / INFERENCE).mkdir(parents=True)
    for module in redacted:
        shutil.copyfile(base / INFERENCE / module, ancestor / INFERENCE / module)
    STAGE["apply_candidate"](ancestor,redacted,"submit_logging.patch")
    modified = []
    for name in sorted(left | right):
        original_file, a, b = (root / name for root in (base, api, worker))
        before = original_file.read_bytes() if name in original else None
        content = a.read_bytes() if name in left else None
        peer = b.read_bytes() if name in right else None
        if content == before:
            content = peer
        elif peer != before and peer != content:
            if before is None:
                raise ValueError(f"Conflicting new module: {name}")
            common = ancestor / name if (ancestor / name).is_file() else original_file
            merge = subprocess.run(["git","merge-file","-p",str(a),str(common),str(b)],
                                   check=False, capture_output=True)
            if merge.returncode:
                raise ValueError(f"Unresolved role conflict: {name}")
            content = merge.stdout
        if content != before:
            if name.suffix != ".py":
                raise ValueError(f"Unexpected change outside Python: {name}")
            ast.parse(content, filename=str(name))
            a.write_bytes(content)
            modified.append(name)
    return modified


def build(target: Path, revision="HEAD"):
    target = Path(target).absolute()
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    pinned = STAGE["git"](REPOSITORY, "rev-parse", "--verify", "--end-of-options",
                          revision+"^{commit}").decode().strip()
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        base, api, worker = (Path(directory) / name for name in ("base", "api", "worker"))
        _archive(base, pinned)
        for name, root in (("api",api),("worker",worker)):
            shutil.copytree(base, root)
            prepare(root, name)
        app = api / INFERENCE / "app.py"
        if 'os.getenv("MYMODEL_CORS_ORIGINS", "*")' in app.read_text(encoding="utf-8"):
            STAGE["apply_candidate"](api, ["app.py"], "cors_candidate.patch")
        if "_CandidateCORS," not in app.read_text(encoding="utf-8"):
            raise ValueError("Review changed CORS middleware")
        modified = _combine(base, api, worker)
        if target.exists() or target.is_symlink():
            raise FileExistsError(target)
        api.rename(target)
    return pinned, modified


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--revision", default="HEAD")
    args = parser.parse_args()
    commit, paths = build(args.target, args.revision)
    print(commit)
    for path in paths:
        print(path)
