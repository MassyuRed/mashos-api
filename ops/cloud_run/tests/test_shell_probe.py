"""Check the Cloud Shell ZIP, Docker boundaries and failure paths without a Docker daemon."""
from hashlib import sha256
import io
import json
from pathlib import Path
import runpy
import subprocess
import tarfile
from unittest.mock import Mock
import zipfile

import pytest

HERE = Path(__file__).resolve().parents[1]
SHELL = runpy.run_path(str(HERE / "shell_probe.py"))
PACK = runpy.run_path(str(HERE / "shell_package.py"))


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    file = tmp_path_factory.mktemp("shell") / "check.zip"
    check = PACK["package"](file)
    assert sha256(file.read_bytes()).hexdigest() == check
    assert file.stat().st_mode & 0o077 == 0
    return file


def test_shell_inputs(bundle):
    with zipfile.ZipFile(bundle) as archive:
        assert archive.namelist() == ["__main__.py","db.tar","api.tar","worker.tar","push.tar","daily.tar",
                                       "inputs.json"]
        assert archive.read("__main__.py") == (HERE / "shell_probe.py").read_bytes()
        compile(SHELL["HTTP_TEST"], "<health>", "exec")
        pins = json.loads(archive.read("inputs.json"))
        for role in SHELL["ROLES"]:
            assert sha256(archive.read(role + ".tar")).hexdigest() == pins[role]
        with tarfile.open(fileobj=io.BytesIO(archive.read("db.tar"))) as tar:
            assert set(tar.getnames()) == {"test_claim_race.py","test_queue_pressure.py","recovery_model.sql","Dockerfile"}
            for name in ("test_claim_race.py","test_queue_pressure.py","recovery_model.sql"):
                assert tar.extractfile(name).read() == (HERE / "tests" / name).read_bytes()
            assert tar.extractfile("Dockerfile").read() == (HERE / "Dockerfile.race").read_bytes()


@pytest.mark.parametrize("fault", ["none", "skip", "metrics", "build", "http", "wrong_id", "interrupt"])
def test_isolation_and_verdict(bundle, monkeypatch, fault, capsys):
    calls = []
    tag = "sha256:" + "a"*64

    def run(argv, **kw):
        calls.append(argv[:2])
        assert argv[0] == "docker" and kw.get("shell") is None
        if argv[1] == "rm":
            assert fault == "interrupt" and argv[2:] == ["-f", "a"*64]
            return subprocess.CompletedProcess(argv, 0)
        if argv[1] == "build":
            assert "--load" in argv and argv[-1] == "-" and "--push" not in argv
            assert "--platform=linux/amd64" in argv and kw["input"]
            Path(argv[argv.index("--iidfile")+1]).write_text(tag if fault != "wrong_id" else "invalid")
            return subprocess.CompletedProcess(argv, int(fault == "build"), stdout=b"private diagnostics")
        assert argv[1] == "run" and tag in argv and not kw["input"]
        assert {"--rm", "--pull=never", "--network=none", "--read-only", "--cap-drop=ALL",
                "--security-opt=no-new-privileges"} <= set(argv)
        assert not {"-v","--volume","--mount","--env-file","--publish","--privileged"} & set(argv)
        if fault == "interrupt":
            Path(argv[argv.index("--cidfile")+1]).write_text("a"*64)
            raise subprocess.TimeoutExpired("private diagnostics", 15)
        if "--env=PORT=8080" in argv:
            out = b"" if fault == "http" else b"HTTP CHECK PASSED\n"
        else:
            lines = [f"QUEUE count={i} first_ms=0.234 median_ms=0.337 p95_ms=0.425 "
                     "last_ms=0.430 max_queue_ms=0.419" for i in (1, 10, 100)]
            if fault == "metrics":
                lines.pop()
            out = b"1 skipped" if fault == "skip" else ("\n".join(lines)+"\n4 passed in 1.2s").encode()
        return subprocess.CompletedProcess(argv, 0, stdout=out)

    monkeypatch.setattr(subprocess, "run", run)
    selected = [] if fault == "none" else ["api"] if fault == "http" else ["db", "db"]
    assert SHELL["main"](bundle, selected) == int(fault != "none")
    output = capsys.readouterr().out
    assert "private diagnostics" not in output
    assert output.count("PASS ") == (5 if fault == "none" else 0)
    assert calls.count(["docker","build"]) == (5 if fault == "none" else 1)


def test_no_build_after_corruption(tmp_path, monkeypatch):
    fake = Mock()
    monkeypatch.setattr(subprocess, "run", fake)
    file = tmp_path / "bad.zip"
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr("inputs.json", json.dumps({r:"0"*64 for r in SHELL["ROLES"]}))
        archive.writestr("db.tar", b"corrupt")
    with pytest.raises(SystemExit, match="Input checksum"):
        SHELL["main"](file, [])
    with pytest.raises(SystemExit, match="Select"):
        SHELL["main"](file, ["production"])
    fake.assert_not_called()
