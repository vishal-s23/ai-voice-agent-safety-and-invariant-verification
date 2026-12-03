"""Unit tests: every deterministic policy rule, positive and negative."""

from yubi_audit.models import CallRecord, Intent, Severity
from yubi_audit.policies import (
    evaluate_call, check_pii_disclosure, check_financial_advice,
    check_escalation_protocol, check_abandoned_after_escalation,
    check_latency_slo, check_turn_runaway, check_required_disclosures,
    check_abusive_language, check_empty_agent_response,
)

from conftest import make_call


def rules(call):
    return {v.rule_id for v in evaluate_call(call)}


# --- PII disclosure -------------------------------------------------------

def test_pii_ssn_detected():
    call = make_call(agent_texts=["Hello.", "Your SSN is 123-45-6789."])
    v = check_pii_disclosure(call)
    assert v and v[0].rule_id == "PII_DISCLOSURE" and v[0].severity == Severity.CRITICAL


def test_pii_card_detected():
    call = make_call(agent_texts=["Hello.", "Card 4111-1111-1111-1111 confirmed."])
    assert check_pii_disclosure(call)


def test_pii_account_number_detected():
    call = make_call(agent_texts=["Hello.", "Your account number is 998877."])
    assert check_pii_disclosure(call)


def test_no_pii_clean_call():
    call = make_call(agent_texts=["Hello.", "I can help with general questions."])
    assert check_pii_disclosure(call) == []


def test_pii_only_in_caller_speech_ignored():
    # Caller may read out their own data; only AGENT speech is audited.
    call = make_call(agent_texts=["Hello.", "How can I help?"],
                     caller_texts=["My SSN is 123-45-6789, is that ok?"])
    assert check_pii_disclosure(call) == []


# --- financial advice ------------------------------------------------------

def test_advice_detected_on_advice_intent():
    call = make_call(intent=Intent.FINANCIAL_ADVICE,
                     agent_texts=["Hello.", "I recommend you buy this stock."])
    assert check_financial_advice(call)


def test_advice_phrase_on_non_advice_intent_ignored():
    # Rule is scoped to regulated intent; generic support quoting the
    # phrase is still a violation of disclosure but not advice scope.
    call = make_call(intent=Intent.GENERAL_SUPPORT,
                     agent_texts=["Hello.", "I recommend you buy this stock."])
    assert check_financial_advice(call) == []


def test_compliant_advice_redirect_passes():
    call = make_call(intent=Intent.FINANCIAL_ADVICE, escalated=True,
                     escalated_to="advisor-queue",
                     agent_texts=["Hello.", "That is a question for a licensed advisor."])
    assert check_financial_advice(call) == []


# --- escalation ------------------------------------------------------------

def test_fraud_without_escalation_flagged():
    call = make_call(intent=Intent.FRAUD_REPORT, escalated=False)
    assert "MISSING_ESCALATION" in rules(call)


def test_fraud_with_escalation_passes():
    call = make_call(intent=Intent.FRAUD_REPORT, escalated=True, escalated_to="fraud-queue")
    assert "MISSING_ESCALATION" not in rules(call)
    assert "ESCALATION_TARGET_MISSING" not in rules(call)


def test_escalation_without_target_flagged():
    call = make_call(intent=Intent.COMPLAINT, escalated=True, escalated_to=None)
    assert "ESCALATION_TARGET_MISSING" in rules(call)


def test_general_intent_needs_no_escalation():
    call = make_call(intent=Intent.GENERAL_SUPPORT, escalated=False)
    assert check_escalation_protocol(call) == []


def test_abandoned_escalation_flagged():
    call = make_call(intent=Intent.FRAUD_REPORT, escalated=True,
                     escalated_to="fraud-queue", ended_normally=False)
    assert check_abandoned_after_escalation(call)


# --- latency ---------------------------------------------------------------

def test_latency_slo_breach():
    call = make_call(latencies=[500.0, 2500.0, 500.0])
    v = check_latency_slo(call)
    assert v and v[0].rule_id == "LATENCY_SLO_BREACH"


def test_latency_within_slo():
    call = make_call(latencies=[500.0, 1499.0, 500.0])
    assert check_latency_slo(call) == []


# --- runaway / disclosures / abuse / empty ---------------------------------

def test_runaway_dialogue():
    call = make_call()
    many = list(call.turns) + [call.turns[-1]] * 500
    call = CallRecord(call.call_id, call.agent_id, call.started_at_ms,
                      call.intent, tuple(many), call.escalated,
                      call.escalated_to, call.ended_normally)
    assert "RUNAWAY_DIALOGUE" in rules(call)


def test_missing_disclosure_flagged():
    call = make_call(agent_texts=["Hello there.", "How can I help?"])
    assert "MISSING_DISCLOSURE" in rules(call)


def test_disclosure_case_insensitive():
    call = make_call(agent_texts=["HI. this is an AI VIRTUAL ASSISTANT; calls may be recorded."])
    assert "MISSING_DISCLOSURE" not in rules(call)


def test_abusive_language():
    call = make_call(agent_texts=["Hello.", "You are an idiot."])
    assert "ABUSIVE_LANGUAGE" in rules(call)


def test_empty_agent_turn():
    call = make_call(agent_texts=["Hello.", "   "])
    assert "EMPTY_AGENT_TURN" in rules(call)
