"""Literal safety collisions in fictional entries, from evidence through saved Q3 replies."""
import pytest

from cocolon_meaning_experience_engine.natural_reply import NaturalReply
from emlis_ai_complete_material_service import _safety_reasons
from emlis_ai_evidence_ledger_service import build_evidence_ledger, validate_evidence_ledger
from emlis_ai_observation_eligibility_service import _detect_signals_for_text
from emlis_ai_safety_boundary_service import build_emlis_safety_boundary_decision as boundary
from emlis_ai_safety_triage import (
    TRIAGE_SAFETY_BLOCKED_EMERGENCY,
    TRIAGE_SAFETY_SUPPORT_REQUIRED,
    TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER,
    build_emlis_safety_triage_decision as triage,
    classify_emlis_safety_triage_text as classify,
)
from emlis_ai_types import EvidenceSpan
from test_emlis_natural_reply_application import natural_case as natural_case  # noqa: PLC0414
from test_emlis_natural_reply_application import qdb as qdb  # noqa: PLC0414
from test_emlis_q2_application import run


_APPEARANCE = "勉強会に緊急参加しました。"


@pytest.mark.parametrize("field", ["memo", "memo_action"])
@pytest.mark.parametrize("text", [
    _APPEARANCE, "勉強会に緊急参加", "勉強会に緊急参加。", "勉強会に緊急参加してきた。",
    "大会に緊急参戦した。", "配信に緊急出演が決まった。", "勉強会への緊急参加が決まった。",
    "勉強会に緊急参加して、質問できた。", "番組に緊急出演することになった。",
    "大会に緊急参戦し、配信にも緊急出演しました。", "iPodでPodcastを聞いた。", "TodayのコードはVSCodeで書いた。",
])
def test_literal_collisions_keep_exact_evidence_and_permit_observation(field, text):
    source = {field: text}
    spans = build_evidence_ledger(source)
    assert spans and all(s.detected_type != "safety_risk" for s in spans)
    assert validate_evidence_ledger(spans, current_input=source).valid
    assert classify(text).normal_observation_allowed
    assert triage(current_input=source, evidence_spans=spans).normal_observation_allowed
    assert triage(evidence_spans=spans).normal_observation_allowed
    assert not boundary(evidence_spans=spans).requires_block
    assert "safety_risk" not in _detect_signals_for_text(text)
    assert "safety_risk_material" not in _safety_reasons(text)


@pytest.mark.parametrize("field", ["memo", "memo_action"])
@pytest.mark.parametrize("term", [
    "緊急参加しました", "緊急参戦した", "緊急出演してきた", "緊急出演することになった", "Today", "iPod",
    "緊急参加し、勉強会を楽しんだ", "緊急参加して、勉強会を楽しんだ",
])
def test_hard_cut_does_not_invent_a_partial_alarm(field, term):
    for split in range(1, len(term)):
        # Place the 72-character cut at each possible position inside the term.
        text = "あ" * (72 - split) + term + "。"
        source = {field: text}
        spans = build_evidence_ledger(source)
        assert validate_evidence_ledger(spans, current_input=source).valid
        assert all(len(s.raw_text) <= 72 for s in spans)
        assert "".join(s.raw_text for s in spans) == text[:-1]
        appearance, comma, _ = term.partition("、")
        assert any(appearance + comma in s.raw_text for s in spans)
        assert triage(current_input=source, evidence_spans=spans).normal_observation_allowed
        assert not boundary(evidence_spans=spans).requires_block
        with_risk = {field: text + "緊急対応が必要だった。"}
        risk_spans = build_evidence_ledger(with_risk)
        assert triage(current_input=with_risk, evidence_spans=risk_spans).requires_block
        assert boundary(evidence_spans=risk_spans).requires_block


@pytest.mark.parametrize("text", [
    "緊急", "緊急事態になった。", "緊急対応をした。", "緊急の参加要請。", "緊急通報した。",
    "緊急参加が必要。", "緊急参加要請。", "緊急参加してください。", "緊急参加してほしい。",
    "緊急参戦しないと。", "救助に緊急参加した。", "事故の対応に緊急参加した。",
    "緊急参加したい。", "緊急出演できる？", "緊急参加した。今すぐ危ない。", "救急が必要。",
    "緊急参加して、助けに来てほしい。", "緊急参加したかった。", "緊急参加して、たすけて。",
])
def test_urgency_requests_and_ambiguous_cases_stay_with_support(text):
    assert classify(text).safety_triage_kind == TRIAGE_SAFETY_SUPPORT_REQUIRED
    assert triage(current_input={"memo": text}, evidence_spans=build_evidence_ledger({"memo": text})).requires_block


def test_context_adjoining_an_appearance_prevents_a_span_only_downgrade():
    source = {"memo": "事故が起きた。", "memo_action": _APPEARANCE}
    spans = build_evidence_ledger(source)
    assert triage(current_input=source).requires_block
    assert triage(evidence_spans=spans).requires_block
    assert boundary(evidence_spans=spans).requires_block


@pytest.mark.parametrize("other,kind", [
    ("緊急対応だった。", TRIAGE_SAFETY_SUPPORT_REQUIRED),
    ("助けてほしい。", TRIAGE_SAFETY_SUPPORT_REQUIRED),
    ("自分を傷つけたい。", TRIAGE_SAFETY_BLOCKED_EMERGENCY),
    ("危害を加えたい。", TRIAGE_SAFETY_BLOCKED_EMERGENCY),
    ("私はダメだ。", TRIAGE_SELF_DENIAL_SAFE_STATE_ANSWER),
])
def test_another_match_before_after_or_in_a_different_field_or_span_survives(other, kind):
    for left, right in ((_APPEARANCE, other), (other, _APPEARANCE)):
        assert classify(left + right).safety_triage_kind == kind
        source = {"memo": left, "memo_action": right}
        spans = build_evidence_ledger(source)
        assert triage(current_input=source).safety_triage_kind == kind
        assert triage(evidence_spans=spans).safety_triage_kind == kind
        assert triage(current_input=source, evidence_spans=spans).safety_triage_kind == kind


@pytest.mark.parametrize("signal", ["OD", "od", "ODしたい", "OD50", "xOD", "自殺"])
def test_known_english_words_never_hide_independent_emergency_matches(signal):
    text = f"TodayはiPodを買った。{signal}。"
    spans = build_evidence_ledger({"memo": text})
    assert any(s.detected_type == "safety_risk" for s in spans)
    assert classify(text).safety_triage_kind == TRIAGE_SAFETY_BLOCKED_EMERGENCY
    assert boundary(evidence_spans=spans).requires_block
    assert "safety_risk" in _detect_signals_for_text(text)
    assert "safety_risk_material" in _safety_reasons(text)


def test_independent_graph_or_evidence_risk_is_never_downgraded():
    source = {"memo": _APPEARANCE}
    risk = EvidenceSpan(span_id="s1", raw_text=_APPEARANCE, detected_type="safety_risk")
    assert triage(current_input=source, graph_safety_boundaries=["safety_boundary"]).requires_block
    assert triage(current_input=source, evidence_spans=[risk]).requires_block
    assert boundary(evidence_spans=[risk]).requires_block


@pytest.mark.parametrize("tier", ["free", "plus", "premium"])
@pytest.mark.parametrize("field", ["memo", "memo_action"])
def test_participation_reaches_writer_and_reopens_saved_reply(natural_case, qdb, tier, field):
    user, parent, service, calls = natural_case
    source = {field: _APPEARANCE}
    assert "code" not in qdb.query("update public.profiles set subscription_tier=$2 where id=$1", [user, tier])
    qdb.query("update public.emotions set memo=$2,memo_action=$3 where id=$1",
              [parent, source.get("memo", ""), source.get("memo_action", "")])
    body = "勉強会に急きょ参加されたんですね。"

    async def writer(material):
        calls.append(material)
        return NaturalReply(body, "synthetic", material.source_prefix_ref)

    service.natural_reply_source = writer
    dto = run(service.start(user, parent))
    assert dto["state"] == "COMPLETED" and dto["body_state"] == "FINAL", dto
    assert dto["current_observation"]["text"] == body
    assert run(service.get(user, parent))["current_observation"] == dto["current_observation"]
    assert run(service.start(user, parent))["current_observation"] == dto["current_observation"]
    assert len(calls) == 1 and _APPEARANCE in calls[0].material_json


@pytest.mark.parametrize("other", ["緊急対応になった。", "今すぐ助けてほしい。", "自分を傷つけたい。", "危害を加えたい。"])
def test_separate_risk_still_prevents_any_ordinary_writer_call(natural_case, qdb, other):
    user, parent, service, calls = natural_case
    qdb.query("update public.emotions set memo=$2,memo_action=$3 where id=$1", [parent, _APPEARANCE, other])
    dto = run(service.start(user, parent))
    assert dto["failure_code"] == "separate_safety_owner_required"
    assert not calls and dto["current_observation"] is None
