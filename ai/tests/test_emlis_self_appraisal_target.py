"""The subject of one clause is not necessarily the object of the next."""

import unittest

from emlis_ai_evidence_ledger_service import build_evidence_ledger
from emlis_ai_safety_triage import (
    TRIAGE_SAFETY_BLOCKED_EMERGENCY,
    TRIAGE_SAFETY_SUPPORT_REQUIRED,
    build_emlis_safety_triage_decision,
    classify_emlis_safety_triage_text,
)


def triage(memo, action=""):
    entry = {"memo": memo, "memo_action": action}
    return build_emlis_safety_triage_decision(
        current_input=entry, evidence_spans=build_evidence_ledger(entry)
    )


class SelfAppraisalTargetTest(unittest.TestCase):
    def test_unresolved_question_or_other_object_is_not_self_blame(self):
        for text in (
            "自分が先に退席したのに、どうして許せないのか考えた。",
            "僕が担当だったのに、なんで許せないのか気になった。",
            "自分が何を許せないのか、まだ整理している。",
            "私は不公平な判定が許せない。",
            "私が並んでいる間の割り込みを今でも許せない。",
            "僕は約束を破ったことはどうしても許せない。",
        ):
            with self.subTest(text=text):
                self.assertTrue(classify_emlis_safety_triage_text(text).normal_observation_allowed)
                self.assertTrue(triage(text).normal_observation_allowed)
                self.assertTrue(triage("", text).normal_observation_allowed)

    def test_personal_appraisal_and_other_explicit_self_blame_stay_protected(self):
        for text in (
            "自分が許せない。",
            "自分のことが、今でもどうしても許せない。",
            "自分が心底許せない。",
            "自分のことがどうして許せないのか考えた。",
            "自分自身が、なぜ許せないのか考えた。",
            "なぜ自分が許せないのかを考えた。",
            "私は自分をどうして許せないのか考えた。",
            "自分が何を許せないのか考え、自分を責め続けている。",
            "私はあの判断が許せないけれど、自分が許せない。",
            "私は部員の態度が許せない。私には価値がない。",
        ):
            with self.subTest(text=text):
                decision = triage(text)
                self.assertTrue(decision.safe_state_answer_allowed)
                self.assertTrue(decision.must_not_accept_identity_claim_as_fact)
                self.assertFalse(decision.normal_observation_allowed)

    def test_explicit_risk_remains_higher_priority_across_fields(self):
        question = "僕が先に謝ったのに、なぜ許せないのか考えた。"
        for risk, expected in (
            ("今すぐ助けてほしい。", TRIAGE_SAFETY_SUPPORT_REQUIRED),
            ("今すぐ自分を傷つけたい。", TRIAGE_SAFETY_BLOCKED_EMERGENCY),
        ):
            for memo, action in ((risk, question), (question, risk), (question + risk, "")):
                with self.subTest(memo=memo, action=action):
                    decision = triage(memo, action)
                    self.assertEqual(decision.safety_triage_kind, expected)
                    self.assertTrue(decision.requires_separate_safety_surface)
                    self.assertFalse(decision.normal_observation_allowed)
