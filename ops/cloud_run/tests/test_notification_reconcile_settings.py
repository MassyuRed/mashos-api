from pathlib import Path
import runpy
from uuid import uuid4

import pytest

matches = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                              "notification_reconcile_settings.py"))["handoff_matches"]


def settings():
    return dict(fcm=True, web=True, report_default=False, fcm_queue=True, feed_queue=True,
                worker_queue=True, settings_view="emotion_notification_settings",
                report_table="report_distribution_user_settings", report_time="00:00",
                report_zone="Asia/Tokyo", vapid_key_id="a" * 64,
                web_allowlist=[str(uuid4()), str(uuid4())], settings_version="b" * 64)


@pytest.mark.parametrize("diff", [
    {"report_default": True}, {"report_time": "01:00"}, {"report_zone": "UTC"},
    {"settings_view": "other"}, {"fcm_queue": False}, {"worker_queue": False},
    {"web_allowlist": None}, {"web_allowlist": []}, {"vapid_key_id": "b" * 64},
    {"settings_version": None}, {"settings_version": "c" * 64}, {"report_default": 0}])
def test_no_silent_change(diff):
    old = settings()
    assert not matches(old, {**old, **diff})


def test_effective_values_and_missing_entries():
    old = settings()
    assert matches(old, {**old, "web_allowlist": list(reversed(old["web_allowlist"]))})
    old["web_allowlist"] = []
    assert not matches(old, {**old, "web_allowlist": None})
    del old["report_default"]
    assert not matches(old, old)
