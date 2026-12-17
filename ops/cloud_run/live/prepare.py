"""Prepare an isolated API or worker source copy. Does not migrate, start or deploy."""
from pathlib import Path
import runpy
import shutil

HERE = Path(__file__).resolve().parent
OPS = HERE.parent
STAGE = runpy.run_path(str(OPS / "stage.py"))
INFERENCE = Path(STAGE["INFERENCE"])


def _replace(path, old, new):
    data = path.read_text(encoding="utf-8")
    if data.count(old) != 1:
        raise ValueError(f"Review changed source in {path.name}")
    path.write_text(data.replace(old, new), encoding="utf-8")


def prepare(root: Path, role: str):
    """Apply only to a fresh copy of the running revision. Discard copy on failure."""
    root = root.resolve()
    if role not in {"api", "worker"} or root == OPS.parents[1] or (root / ".git").exists():
        raise ValueError("Expected a detached API or worker staging directory")
    dest = root / INFERENCE
    if dest.resolve() != dest or not dest.is_dir():
        raise ValueError("Invalid inference tree")
    api = ["api_emotion_submit.py", "emotion_submit_service.py", "emlis_ai_reply_service.py",
           "home_gateway/command_gateway.py"]
    runtime = ["emlis_thread_service.py", "emlis_thread_store.py"]
    logging = ["api_emotion_submit.py", "supabase_client.py"]
    notify = ["api_emotion_submit.py", "astor_worker.py", "astor_job_queue.py",
              "astor_emotion_log_feed_enqueue.py"]
    patterns = ["astor_core.py", "astor_patterns.py"]
    for name in (api if role == "api" else runtime + notify) + logging + patterns:
        p = dest / name
        if p.resolve() != p or p.stat().st_nlink != 1:
            raise ValueError("Linked sources cannot be patched in place")
    transport = dest / "emlis_cloud_transport.py"
    helper = dest / ("initial_submission.py" if role == "api" else "initial_worker.py")
    if any(p.exists() or p.is_symlink() for p in (transport, helper)):
        raise ValueError("Staging directory already prepared")
    shutil.copyfile(HERE / "transport.py", transport)
    apply = STAGE["apply_candidate"]
    apply(root, logging, "submit_logging.patch")
    apply(root, patterns, "no_local_data.patch")
    if role == "api":
        apply(root, api, "atomic_save.patch")
        # Reuse the same normalization and proof as the browser rehearsal. Do
        # not include its mock-database write RPCs in the assembled application.
        src = (OPS / "initial_submission.py").read_text(encoding="utf-8")
        header, marker, _ = src.partition("async def save_with_initial(")
        if not marker:
            raise ValueError("Missing submission API boundary")
        helper.write_text(header + "from emlis_cloud_transport import save_with_initial\n", encoding="utf-8")
        return

    apply(root, runtime, "initial_job_runtime.patch")
    apply(root, ["astor_worker.py"], "initial_worker_loop.patch")
    apply(root, notify, "emotion_notification.patch")
    for name in ("aggregate_effects.py", "pattern_effects.py", "emotion_notification.py"):
        module = dest / name
        if module.is_symlink() or module.exists():
            raise ValueError("Post-save handler already exists")
        shutil.copyfile(OPS / name, module)
    _replace(dest / "aggregate_effects.py", '"emlis_queue_aggregate"', '"emlis_cloud_queue_aggregate"')
    _replace(dest / "emotion_notification.py", '"emlis_notification_current"', '"emlis_cloud_dispatch"')
    # Only the one-shot settlement adapter is used. Keep both old notification
    # reservation paths out of the assembled worker.
    module = dest / "emotion_notification.py"
    prefix, sep, tail = module.read_text(encoding="utf-8").partition("async def _current(")
    if not sep:
        raise ValueError("Notification worker boundary changed")
    module.write_text("from uuid import UUID\n\n" +
                      prefix[prefix.index("def _canonical_id"):prefix.index("async def _read_page")] +
                      sep + tail, encoding="utf-8")
    shutil.copyfile(OPS / "initial_worker.py", helper)
    _replace(helper, 'assignment = await owner.store._rpc("emlis_initial_take", {})',
             'from emlis_cloud_transport import take\n    assignment = await take(owner.store)')
    _replace(dest / "emlis_thread_store.py",
             'rpc = "emlis_initial_job_commit"', 'rpc = "emlis_cloud_commit"')
    _replace(dest / "emlis_thread_store.py",
             '        elif old.get("issued_count") and old.get("data", {}).get("question_first") is True:\n'
             '            rpc = "emlis_interactive_job_commit"\n', '')
    _replace(dest / "astor_worker.py",
             "    # Verification only. This staging tree has no live worker entry point.\n    raise SystemExit(64)",
             "    from emlis_cloud_transport import start_worker\n    start_worker(_worker_loop)")
