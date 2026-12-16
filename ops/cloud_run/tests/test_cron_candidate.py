"""Hash-pinned legacy job functions + candidate settings + sanitized process exit."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "cron_candidate.py"


@pytest.fixture(scope="module")
def sources():
    location = os.getenv("EMLIS_CRON_CONTEXTS")
    if not location:
        pytest.skip("Supply staged push/ and daily/ directories under EMLIS_CRON_CONTEXTS")
    return {role: Path(location).resolve() / role for role in ("daily", "push")}


def invoke(code, *args):
    child = subprocess.run([sys.executable, "-B", str(SCRIPT), *map(str, args)],
                           capture_output=True, text=True, env={"HOME": str(Path.home()), "PATH": os.defpath}, timeout=90)
    assert child.returncode == code
    assert child.stderr == "" and "SYNTHETIC_PRIVATE" not in child.stdout
    assert len(child.stdout.splitlines()) == 1
    return json.loads(child.stdout)


def test_only_explicit_offline_invocation_accepts_known_jobs_and_cases():
    for args in ((), ("push",), ("daily",), ("--verify-offline", "other", ".", "ok"),
                 ("--verify-offline", "daily", ".", "unexpected")):
        assert invoke(64, *args) == {"outcome": "disabled"}


@pytest.mark.parametrize("case,code", [("ok", 0), ("delivery_error", 1), ("receipt_error", 1),
                                        ("settings_error", 2)])
def test_push_with_real_grouping_and_patched_settings(sources, case, code):
    result = invoke(code, "--verify-offline", "push", sources["push"], case)
    if code == 2:
        assert result == {"outcome": "unknown_review"}
    else:
        assert result == dict(outcome="partial_review" if code else "complete",
                              processed=2, sent=1-code, skipped=1, errors=code)


@pytest.mark.parametrize("case,code", [("ordinary", 0), ("ok", 0), ("queue_error", 1),
                                        ("map_error", 1), ("unknown", 2)])
def test_daily_real_rollover_with_mock_external_io(sources, case, code):
    result = invoke(code, "--verify-offline", "daily", sources["daily"], case)
    if code == 2:
        assert result == {"outcome": "unknown_review"}
    else:
        weekly_error = int(case == "queue_error")
        special = int(case != "ordinary")
        expected = dict(outcome="partial_review" if code else "complete", active_users=1,
                        daily=1, weekly=special-weekly_error, monthly=special,
                        enqueue_errors=weekly_error, map_failure=int(case == "map_error"))
        if special and case != "map_error":
            expected["maps_captured"] = 1
        assert result == expected


def test_reject_wrong_stage_or_replaced_source(sources, tmp_path):
    source = tmp_path / "ai/services/ai_inference"
    source.mkdir(parents=True)
    (source / "app.py").write_text("raise SystemExit(100)")
    for role, directory in (("push", sources["daily"]), ("daily", tmp_path)):
        assert invoke(2, "--verify-offline", role, directory, "ok") == {"outcome": "unknown_review"}
