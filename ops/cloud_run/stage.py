"""Build a new, local-only Docker context from a pinned Git tree. Never deploy."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
INFERENCE = "ai/services/ai_inference"
SHARED = "840c25594baa0281d8619dcec27465ed8da77ebd"
# Source commit, dependency blob, eventual runtime command (not run by this tool).
TARGETS = {
    "api": (SHARED, "5edc54f35eb8b7cc59dc6923db1293a785f82e50",
            ["python", "start_api.py"]),
    "worker": (SHARED, "87a90b2899c80277d652c3491209d1c9e3b777e4",
               ["python", f"{INFERENCE}/astor_worker.py"]),
    "push": ("72f867ef110c7b33831cad55d68bc58db9182521",
             "363a29f4b718884d95658d5ed911a54d0c4b55bb",
             ["python", f"{INFERENCE}/app.py", "report_distribution_push", "300"]),
    "daily": ("599b153762a0c4627f7393b31858b137b9cae798",
              "c0820c017528b354db1502ae78a8a60332ab0b21",
              ["python", f"{INFERENCE}/app.py", "rollover"]),
}
DATA = {"ai/data/config/astor_structure_dict.json", "ai/data/processed/features.json",
        "ai/data/processed/structure_dictionary.json"}
ROOTS = f"{INFERENCE}/subscription_apple_trust_roots.pem"


def included(path):
    if path in DATA or path == ROOTS:
        return True
    p = PurePosixPath(path)
    if any(x.startswith(".") or x in {"tests", "_samples", "__pycache__"} for x in p.parts):
        return False
    if p.suffix == ".py":
        return path.startswith((INFERENCE + "/", "ai/services/analysis_engine/",
                                "ai/services/structure_engine/"))
    if str(p.parent) == INFERENCE:
        return p.name in {"analysis_report_schema.json", "myweb_report_schema.json"}
    return (str(p.parent), p.suffix) in {
        (f"{INFERENCE}/config", ".json"), (f"{INFERENCE}/templates", ".json"),
        (f"{INFERENCE}/prompts", ".txt")}


def git(repo, *args, data=None):
    return subprocess.run(["git", "-C", str(repo), "--no-replace-objects", *args],
                          env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "",
                               "GIT_TERMINAL_PROMPT": "0"},
                          input=data, check=True, stdout=subprocess.PIPE).stdout


def blobs(repo, commit, requirements, expected):
    listing = git(repo, "ls-tree", "-rz", commit, "--", "ai/services", "ai/data", requirements)
    entries = {}
    for line in listing.rstrip(b"\x00").split(b"\x00"):
        meta, raw_path = line.split(b"\t", 1)
        path = raw_path.decode()
        if not included(path) and path != requirements:
            continue
        mode, kind, oid = meta.split()
        if kind != b"blob" or mode not in {b"100644", b"100755"}:
            raise ValueError("Non-regular runtime file")
        entries[path] = oid
    if entries.get(requirements) != expected.encode():
        raise ValueError("Wrong requirements for the selected target")
    required = DATA | {f"{INFERENCE}/app.py"}
    # Only the old push tree predates Apple webhook verification. Its iOS
    # verifier has no trust bundle dependency. Do not relax later targets.
    if commit != TARGETS["push"][0] or f"{INFERENCE}/subscription_webhooks_apple.py" in entries:
        required.add(ROOTS)
    if not required <= entries.keys():
        raise ValueError("Incomplete runtime assets")
    result = git(repo, "cat-file", "--batch", data=b"".join(oid+b"\n" for oid in entries.values()))
    offset = 0
    for path, oid in entries.items():
        end = result.index(b"\n", offset)
        got, kind, length = result[offset:end].split()
        if got != oid or kind != b"blob":
            raise ValueError("Missing Git object")
        offset = end + 1
        content = result[offset:offset+int(length)]
        offset += int(length) + 1
        if len(content) != int(length) or content.startswith(b"version https://git-lfs."):
            raise ValueError("Incomplete blob or LFS pointer")
        if path == ROOTS and (b"PRIVATE KEY" in content or b"BEGIN CERTIFICATE" not in content):
            raise ValueError("Unexpected trust bundle")
        yield ("requirements.txt" if path == requirements else path), content


def apply_candidate(dest, filenames, patch_name):
    """Apply only to an isolated staging directory. A checkout is never patched."""
    patch = (HERE / patch_name).read_bytes()
    expected = {f"{INFERENCE}/{name}" for name in filenames}
    targets = {line[6:].decode() for line in patch.splitlines() if line.startswith(b"+++ b/")}
    if targets != expected:
        raise ValueError("Unexpected patch targets")
    before = {name: (dest / name).read_bytes() for name in expected}
    subprocess.run(["git", "apply", "--no-index", "--whitespace=error",
                    *("--include=" + name for name in sorted(expected)), "-"],
                   cwd=dest, check=True, input=patch,
                   env={"PATH": os.environ.get("PATH", os.defpath),
                        "GIT_CEILING_DIRECTORIES": str(dest.resolve().parent),
                        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
    if any((dest / name).read_bytes() == original for name, original in before.items()):
        raise ValueError("Candidate patch was not fully applied")
    return sha256(patch).hexdigest()


def stage(repo, name, dest, *, candidate=False, rollback=False):
    if rollback and (candidate or name != "api"):
        raise ValueError("Rollback is a separate offline API profile")
    commit, deps, command = TARGETS[name]
    requirements = f"{INFERENCE}/requirements.txt" if name == "api" else "requirements.txt"
    # Do not merge with an old directory, including one carrying local credentials.
    dest.mkdir(mode=0o700)
    try:
        hashes = {}
        for path, content in blobs(repo, commit, requirements, deps):
            out = dest / path
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(content)
            hashes[path] = sha256(content).hexdigest()
        if name == "worker" and f"{INFERENCE}/astor_worker.py" not in hashes:
            raise ValueError("Missing worker")
        patches = {}
        if candidate or rollback:
            patches["no_local_data.patch"] = apply_candidate(
                dest, ["astor_core.py", "astor_patterns.py"], "no_local_data.patch")
            if name in {"worker", "api"}:
                if not rollback:
                    patches["initial_job_runtime.patch"] = apply_candidate(
                        dest, ["emlis_thread_service.py", "emlis_thread_store.py"],
                        "initial_job_runtime.patch")
                patches["submit_logging.patch"] = apply_candidate(
                    dest, ["api_emotion_submit.py", "supabase_client.py"], "submit_logging.patch")
                if name == "api":
                    patches["cors_candidate.patch"] = apply_candidate(
                        dest, ["app.py"], "cors_candidate.patch")
                    if rollback:
                        patches["rollback_key_guard.patch"] = apply_candidate(
                            dest, ["api_emotion_submit.py"], "rollback_key_guard.patch")
                    else:
                        patches["atomic_save.patch"] = apply_candidate(
                            dest, ["api_emotion_submit.py", "emotion_submit_service.py",
                                   "emlis_ai_reply_service.py", "home_gateway/command_gateway.py"],
                            "atomic_save.patch")
                        submission = f"{INFERENCE}/initial_submission.py"
                        if (dest / submission).exists():
                            raise ValueError("Submission adapter already exists")
                        shutil.copyfile(HERE / "initial_submission.py", dest / submission)
                        hashes[submission] = sha256((dest / submission).read_bytes()).hexdigest()
                else:
                    patches["initial_worker_loop.patch"] = apply_candidate(
                        dest, ["astor_worker.py"], "initial_worker_loop.patch")
                    patches["emotion_notification.patch"] = apply_candidate(
                        dest, ["api_emotion_submit.py", "astor_worker.py", "astor_job_queue.py",
                               "astor_emotion_log_feed_enqueue.py"], "emotion_notification.patch")
                    for extra in ("post_save.py", "emotion_notification.py", "aggregate_effects.py", "pattern_effects.py"):
                        target = f"{INFERENCE}/{extra}"
                        if (dest / target).exists():
                            raise ValueError("Worker module already exists")
                        shutil.copyfile(HERE / extra, dest / target)
                        hashes[target] = sha256((dest / target).read_bytes()).hexdigest()
                    worker = f"{INFERENCE}/initial_worker.py"
                    if (dest / worker).exists():
                        raise ValueError("Worker adapter already exists")
                    shutil.copyfile(HERE / "initial_worker.py", dest / worker)
                    hashes[worker] = sha256((dest / worker).read_bytes()).hexdigest()
            if name == "push":
                patches["push_settings.patch"] = apply_candidate(
                    dest, ["api_cron_distribution.py", "report_distribution_settings_store.py"],
                    "push_settings.patch")
            for path in hashes:
                hashes[path] = sha256((dest / path).read_bytes()).hexdigest()
        (dest / "ai/data/state").mkdir()
        for filename in ["verify.py", "constraints.txt", "Dockerfile.verify", "start_api.py"]:
            out = dest / ("Dockerfile" if filename == "Dockerfile.verify" else filename)
            shutil.copyfile(HERE / filename, out)
            hashes[out.name] = sha256(out.read_bytes()).hexdigest()
        # No candidate has a deployable command: its DB and external
        # dependencies are synthetic. Never suggest a live fallback.
        if candidate or rollback:
            command = None
        record = {"candidate_patches": patches, "role": name, "commit": commit,
                  "requirements_blob": deps,
                  "runtime_argv": command, "sha256": hashes}
        (dest / "manifest.json").write_text(json.dumps(record, sort_keys=True, indent=2) + "\n")
        return len(hashes)
    except BaseException:
        shutil.rmtree(dest)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=TARGETS)
    parser.add_argument("new_directory", type=Path)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rollback", action="store_true",
                      help="Verify the old API while refusing keyed submissions")
    mode.add_argument("--candidate", action="store_true",
                      help="Apply the test candidates only to extracted verification files")
    args = parser.parse_args()
    try:
        count = stage(args.repo, args.role, args.new_directory, candidate=args.candidate, rollback=args.rollback)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Stage failed ({type(error).__name__}). Check the local Git objects for "
                 f"{TARGETS[args.role][0]}, dependency blob and unused output path.")
    print(args.role, TARGETS[args.role][0], count, "verified inputs")
