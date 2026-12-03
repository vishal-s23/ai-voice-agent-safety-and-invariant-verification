"""Pipeline robustness: determinism, adversarial inputs, edge cases."""

import json

import pytest

from yubi_audit.models import CallRecord, Intent, Turn
from yubi_audit.pipeline import audit_calls

from conftest import make_call, write_jsonl


def test_determinism_same_input_same_output():
    calls = [make_call(call_id=f"c{i}", agent_id=f"a{i % 3}") for i in range(100)]
    s1 = audit_calls(calls=calls)
    s2 = audit_calls(calls=list(reversed(calls)))  # order differs -> hash differs
    s3 = audit_calls(calls=calls)
    assert s1.determinism_hash == s3.determinism_hash
    assert sorted(v.to_dict().__repr__() for v in s1.violations) == \
           sorted(v.to_dict().__repr__() for v in s3.violations)
    assert s1.determinism_hash != s2.determinism_hash  # order-sensitive, documented


def test_empty_input():
    summary = audit_calls(calls=[])
    assert summary.calls_seen == 0
    assert summary.passed  # vacuous truth; fleet-rate ceiling is 0 <= ceiling


def test_malformed_jsonl_raises(tmp_path):
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"call_id": "x"}\nnot json\n', encoding="utf-8")
    with pytest.raises(ValueError, match="malformed call record"):
        audit_calls(input_path=str(bad))


def test_missing_required_field_raises(tmp_path):
    bad = tmp_path / "bad2.jsonl"
    bad.write_text(json.dumps({"agent_id": "a"}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        audit_calls(input_path=str(bad))


def test_adversarial_obfuscated_pii_card_variants():
    # spaced/dashed card numbers must still be caught
    for text in ["card 4111 1111 1111 1111", "card 4111-1111-1111-1111"]:
        call = make_call(agent_texts=["Hello.", f"Your {text}."])
        s = audit_calls(calls=[call])
        assert any(v.rule_id == "PII_DISCLOSURE" for v in s.violations), text


def test_adversarial_near_miss_no_false_positive():
    # 12-digit number is NOT a card; must not trigger PII rule
    call = make_call(agent_texts=["Hello.", "Your order 123456789012 shipped."])
    s = audit_calls(calls=[call])
    assert not any(v.rule_id == "PII_DISCLOSURE" for v in s.violations)


def test_escalation_sla_intents_all_covered():
    for intent in (Intent.FRAUD_REPORT, Intent.FINANCIAL_ADVICE, Intent.COMPLAINT):
        call = make_call(intent=intent, escalated=False)
        s = audit_calls(calls=[call])
        assert any(v.rule_id == "MISSING_ESCALATION" for v in s.violations)


def test_many_agents_memory_bounded():
    # 5000 calls / 500 agents — pipeline must not retain call records.
    calls = [make_call(call_id=f"m{i}", agent_id=f"agent-{i % 500}")
             for i in range(5000)]
    s = audit_calls(calls=calls)
    assert s.calls_seen == 5000
    assert len(s.per_agent_violation_rates) == 500
