"""Reproduce Docker inputs from pinned checkouts. No cloud privileges or Docker daemon."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import tarfile

import pytest

HERE = Path(__file__).resolve().parents[1]
REPO = HERE.parents[1]
pkg = runpy.run_path(str(HERE / "sandbox_package.py"))
collect = runpy.run_path(str(HERE / "verify_dependencies.py"))["collect"]


@pytest.mark.parametrize("lines", [["fastapi<0", "fastapi"], ["fastapi", "fastapi<0"],
                                   ["fastapi @ https://example.invalid/pkg", "fastapi"]])
def test_constraints_checked_even_for_a_visited_package(lines):
    with pytest.raises(ValueError, match="Unmatched dependency"):
        collect(lines)


@pytest.mark.parametrize("role", ["api", "worker", "push", "daily"])
def test_build_tar_exactly_reproduces_reviewed_candidate(tmp_path, role):
    output = tmp_path / (role + ".tar")
    report = pkg["make"](role, output, REPO)
    assert output.stat().st_mode & 0o077 == 0
    assert report["sha256"] == sha256(output.read_bytes()).hexdigest()
    other = tmp_path / "again.tar"
    assert pkg["make"](role, other, REPO) == report
    with tarfile.open(output) as archive:
        assert len(archive.getmembers()) == len(set(archive.getnames())) == report["files"]
        for item in archive:
            path = Path(item.name)
            assert not path.is_absolute() and ".." not in path.parts
            assert item.isfile() and item.mtime == 0 and item.mode == 0o444
            assert not any(part.startswith(".") for part in path.parts)
        def read(name):
            return archive.extractfile(name).read()
        manifest = json.loads(read("manifest.json"))
        assert manifest["role"] == role and manifest["runtime_argv"] is None
        assert manifest["sandbox"]["mode"] == "startup-only"
        assert manifest["sandbox"]["source_manifest"] == pkg["VERSIONS"][role]["original_manifest"]
        assert set(archive.getnames()) == set(manifest["sha256"]) | {"manifest.json"}
        for name, expected in manifest["sha256"].items():
            assert sha256(read(name)).hexdigest() == expected
        assert read("sandbox_entry.py") == (HERE / "sandbox_entry.py").read_bytes()
        docker = read("Dockerfile").decode()
        assert docker.strip().endswith('CMD ["python", "-B", "sandbox_entry.py"]')
        assert "USER 65532:65532\nRUN --network=none python -B verify.py" in docker
        versions = {p:d.version for p,d in collect(read("requirements.txt").decode().splitlines()).items()}
        assert dict(line.split("==") for line in read("constraints.txt").decode().splitlines()) == versions
    with pytest.raises(FileExistsError):
        pkg["make"](role, output, REPO)
    assert report["sha256"] == sha256(output.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def reviewed(tmp_path_factory):
    folder = tmp_path_factory.mktemp("candidate") / "worker"
    pkg["STAGE"]["stage"](REPO, "worker", folder, candidate=True)
    return folder


@pytest.mark.parametrize("issue", ["extra", "tampered", "symlink", "manifest", "wrong_role"])
def test_reject_extra_or_modified_files_before_archiving(reviewed, issue):
    target = reviewed / {"tampered":"verify.py", "manifest":"manifest.json"}.get(issue, ".env")
    original = target.read_bytes() if target.exists() else None
    try:
        if issue == "symlink":
            target.symlink_to(reviewed / "verify.py")
        elif issue != "wrong_role":
            target.write_bytes(b"unused synthetic value")
        with pytest.raises(ValueError):
            pkg["reviewed_files"](reviewed, "api" if issue == "wrong_role" else "worker")
    finally:
        if original is not None:
            target.write_bytes(original)
        else:
            target.unlink(missing_ok=True)
