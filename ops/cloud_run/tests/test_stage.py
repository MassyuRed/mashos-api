"""Packaging boundaries, with no live connections or deployment credentials."""
from pathlib import Path
import runpy
import json

import pytest

code = runpy.run_path(str(Path(__file__).resolve().parents[1] / "stage.py"))
base = code["INFERENCE"]


def test_excludes_non_runtime_inputs():
    allowed = code["included"]
    assert all(allowed(p) for p in code["DATA"] | {code["ROOTS"], f"{base}/app.py",
               f"{base}/prompts/interpret.ja.txt", "ai/services/analysis_engine/models.py"})
    assert not any(allowed(p) for p in ("ai/.env", "ai/data/raw/logs.jsonl",
        "ai/data/state/astor_structure_patterns.json", f"{base}/firebase.json",
        f"{base}/.env.worker.example", f"{base}/tests/demo.py", f"{base}/_samples/run.py",
        f"{base}/.hidden/keys.py", "ai/tools/example.py", "ai/data/train/example.jsonl"))
    assert set(code["TARGETS"]) == {"api", "worker", "daily", "push"}


def test_preexisting_output_is_never_reused(tmp_path):
    marker = tmp_path / "preserve"
    marker.write_text("old")
    with pytest.raises(FileExistsError):
        code["stage"](tmp_path, "api", tmp_path)
    assert marker.read_text() == "old"


@pytest.mark.parametrize("role", ["api", "worker"])
def test_stage_from_pinned_checkout(role, tmp_path):
    root = Path(__file__).resolve().parents[3]
    out = tmp_path / role
    code["stage"](root, role, out)
    info = json.loads((out / "manifest.json").read_text())
    assert info["commit"] == code["SHARED"]
    assert info["requirements_blob"] == code["TARGETS"][role][1]
    assert ("jsonschema" in (out / "requirements.txt").read_text()) == (role == "api")
    assert (out / "ai/data/state").is_dir()
    assert not (out / "ai/data/raw").exists() and not (out / "ai/.env").exists()
    assert code["DATA"] <= info["sha256"].keys()
    assert info["runtime_argv"][1] in info["sha256"]
    assert 'CMD ["python", "-B", "verify.py"]' in (out / "Dockerfile").read_text()


@pytest.mark.parametrize("role", ["api", "worker", "push", "daily"])
def test_isolated_candidate_has_no_live_command(role, tmp_path):
    root = Path(__file__).resolve().parents[3]
    out = tmp_path / role
    code["stage"](root, role, out, candidate=True)
    info = json.loads((out / "manifest.json").read_text())
    assert info["runtime_argv"] is None
    assert info["commit"] == code["TARGETS"][role][0]
    assert (code["ROOTS"] in info["sha256"]) == (role != "push")
    patches = info["candidate_patches"]
    assert "no_local_data.patch" in patches
    assert ("submit_logging.patch" in patches) == (role in {"api", "worker"})
    assert ("cors_candidate.patch" in patches) == (role == "api")
    assert (out / base / "post_save.py").is_file() == (role == "worker")
    assert (out / base / "pattern_effects.py").is_file() == (role == "worker")
    assert ("atomic_save.patch" in patches) == (role == "api")
    assert (out / base / "initial_submission.py").is_file() == (role == "api")
    assert ("initial_worker_loop.patch" in patches) == (role == "worker")
    assert ("initial_job_runtime.patch" in patches) == (role in {"api", "worker"})
    assert ("push_settings.patch" in patches) == (role == "push")
    assert (out / base / "initial_worker.py").is_file() == (role == "worker")
    assert not list(out.rglob("*.sql"))


def test_rollback_profile_is_exclusive_and_offline(tmp_path):
    root = Path(__file__).resolve().parents[3]
    out = tmp_path / "rollback"
    for role in ("worker","daily","push","api"):
        with pytest.raises(ValueError, match="separate offline API"):
            code["stage"](root, role, out, candidate=role == "api", rollback=True)
        assert not out.exists()
    code["stage"](root, "api", out, rollback=True)
    record = json.loads((out / "manifest.json").read_text())
    assert record["runtime_argv"] is None and record["commit"] == code["SHARED"]
    assert set(record["candidate_patches"]) == {
        "no_local_data.patch", "submit_logging.patch", "cors_candidate.patch", "rollback_key_guard.patch"}
    assert not (out / base / "initial_submission.py").exists()
    assert not list(out.rglob("*.sql"))
