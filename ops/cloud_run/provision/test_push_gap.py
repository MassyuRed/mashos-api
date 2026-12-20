"""Five-minute notification handoff. No scheduler, credentials or messaging."""
from datetime import timedelta
from pathlib import Path
import runpy
import unittest

T = runpy.run_path(str(Path(__file__).with_name("test_schedules.py")))
M, NOW = T["M"], T["NOW"]


def review():
    return {"missed_slots": 3, "render_unconfirmed": 0, "carry_bundles": 2,
            "snapshot": {"checked_at": (NOW-timedelta(minutes=1)).isoformat(),
                         "pending_bundles": 2, "prior_delivery": 0, "invalid_bundles": 0,
                         "tokyo_slots": 0, "tokyo_permits": 0, "rls_filtered": False}}


class Gap(unittest.TestCase):
    def setUp(self):
        self.cloud = T["Fake"]()
        self.ack = T["approval"]("push")
        self.ack.update(last_render_slot=NOW.replace(hour=17, minute=45).isoformat(),
                        pause_review=review())

    def run_at(self, clock=lambda: NOW):
        return M["activate"](T["REFS"], T["IMAGES"], self.ack["role"], self.ack, self.cloud.query, clock)

    def test_real_last_render_slot_and_next_scan(self):
        self.assertEqual(self.run_at(), NOW.replace(minute=5))
        self.assertEqual(len(self.cloud.schedules), 1)
        self.assertFalse(any(url.endswith(":run") for url in self.cloud.writes))

    def test_empty_queue_one_missed_slot(self):
        self.ack.update(last_render_slot=NOW.replace(hour=17, minute=55).isoformat())
        item = self.ack["pause_review"]
        item.update(missed_slots=1, carry_bundles=0)
        item["snapshot"]["pending_bundles"] = 0
        self.assertEqual(self.run_at(), NOW.replace(minute=5))

    def test_reject_partial_ambiguous_or_stale_review(self):
        variants = [{"missed_slots": x} for x in (False, -1, 2, 4)] + [
            {"render_unconfirmed": 1}, {"carry_bundles": 1}, {"snapshot": {}}, {"unknown": True}]
        for key in ("prior_delivery", "invalid_bundles", "tokyo_slots", "tokyo_permits",
                    "checked_at", "pending_bundles"):
            for value in ([NOW.replace(hour=17, minute=59).isoformat(), NOW.replace(minute=3).isoformat()]
                          if key == "checked_at" else [1, False, -1]):
                variants.append({"snapshot": {**review()["snapshot"], key: value}})
        for changes in variants:
            self.ack["pause_review"] = {**review(), **changes}
            with self.subTest(changes=changes), self.assertRaises(SystemExit):
                self.run_at()
        self.assertFalse(self.cloud.writes)

    def test_direct_approval_rejects_hidden_rows_and_old_format_before_writes(self):
        snap = self.ack["pause_review"]["snapshot"]
        for value in (True, None, 0, "false"):
            snap["rls_filtered"] = value
            with self.subTest(value=value), self.assertRaisesRegex(SystemExit, "push-visibility"):
                self.run_at()
        del snap["rls_filtered"]
        with self.assertRaisesRegex(SystemExit, "push-visibility"):
            self.run_at()
        self.assertFalse(self.cloud.writes)

    def test_cannot_schedule_for_later_or_skip_daily(self):
        self.ack["first_google_slot"] = NOW.replace(minute=10).isoformat()
        self.ack["pause_review"]["missed_slots"] += 1
        with self.assertRaises(SystemExit):
            self.run_at()
        self.ack = {**T["approval"]("daily"), "pause_review":review()}
        with self.assertRaises(SystemExit):
            self.run_at()
        self.assertFalse(self.cloud.writes)

    def test_no_registration_if_setup_overruns(self):
        moments = iter([NOW, NOW, NOW + timedelta(seconds=121)])
        with self.assertRaises(SystemExit):
            self.run_at(lambda: next(moments))
        self.assertFalse(self.cloud.schedules)
