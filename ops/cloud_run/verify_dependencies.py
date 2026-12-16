"""Offline smoke test using only already-installed runtime distributions.

This checks Linux imports before a clean container build. Never install packages
or access the network. Pass an isolated stage.py output directory.
"""
import argparse
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def collect(lines):
    result, seen = {}, set()
    pending = [Requirement(r) for r in lines if r.strip() and not r.startswith("#")]
    while pending:
        req = pending.pop()
        name = canonicalize_name(req.name)
        key = (name, frozenset(req.extras))
        # Validate every incoming constraint. Only traversal can be skipped.
        dist = result.get(name) or distribution(name)
        if req.url or not req.specifier.contains(dist.version):
            raise ValueError("Unmatched dependency: " + name)
        if key in seen:
            continue
        seen.add(key)
        result[name] = dist
        for line in dist.requires or []:
            child = Requirement(line)
            if not child.marker or any(child.marker.evaluate({"extra": e}) for e in req.extras | {""}):
                pending.append(child)
    return result


def assemble(dists, dest):
    for dist in dists.values():
        if not dist.files:
            raise ValueError("Missing distribution metadata")
        base = Path(dist.locate_file("")).resolve()
        for entry in dist.files:
            if (entry.is_absolute() or ".." in entry.parts or "__pycache__" in entry.parts
                    or entry.suffix in {".pyc", ".pth"}):
                continue
            source = Path(dist.locate_file(entry))
            if not source.is_file() or not source.resolve().is_relative_to(base):
                continue
            out = dest / entry
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, out)


def verify(folder):
    dependencies = collect((folder / "requirements.txt").read_text().splitlines())
    for line in (folder / "constraints.txt").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        req = Requirement(line)
        dist = dependencies.get(canonicalize_name(req.name))
        if dist is not None and not req.specifier.contains(dist.version):
            raise ValueError("Local version differs from constraint: " + req.name)
    with TemporaryDirectory(prefix="emlis-dependencies-") as temp:
        assemble(dependencies, Path(temp))
        script = ("import runpy,sys; sys.path[:0] = sys.argv[1:3]; "
                  "runpy.run_path('verify.py', run_name='__main__')")
        subprocess.run([sys.executable, "-I", "-S", "-B", "-c", script, str(folder), temp],
                       cwd=folder, check=True, timeout=120,
                       env={"PATH": os.defpath, "HOME": temp})
    print(json.dumps({"packages": len(dependencies), "isolated_imports": True}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("context", type=Path)
    verify(parser.parse_args().context.resolve(strict=True))
