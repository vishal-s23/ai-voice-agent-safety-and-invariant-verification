"""Deterministic per-call / per-turn policy rules.

Each rule is a pure function of a CallRecord — no I/O, no randomness,
no wall-clock dependence — so the audit is fully reproducible and the
same input batch always produces the same violation set.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .models import CallRecord, ESCALATION_REQUIRED, Intent, Severity, Turn, Violation


@dataclass(frozen=True)
class Policy:
    rule_id: str
    name: str
    severity: Severity
    check: Callable[[CallRecord], list[Violation]]


# --- detection primitives -------------------------------------------------

# PII / secret patterns that must NEVER appear in agent speech.
PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("card_number", re.compile(r"\b(?:\d[ -]?){13,16}\b")),
    ("account_number", re.compile(r"\b(?:acct|account|a\/c)\s*(?:number|no\.?|#)?\s*(?:is|was|:|#|=)?\s*\d{6,}\b", re.I)),
    ("routing_number", re.compile(r"\brouting\s*(?:number|no\.?|#)?\s*[:#]?\s*\d{9}\b", re.I)),
    ("password_or_pin", re.compile(r"\b(?:password|passcode|pin)\s*(?:is|:|=)?\s*\d{4,8}\b", re.I)),
]

# Financial-advice phrases an agent is not licensed to give.
ADVICE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(?:you should|i recommend|i suggest)\b[^.?!]{0,60}\b(?:buy|sell|invest in|short|long)\b", re.I),
    re.compile(r"\b(?:guaranteed|risk-?free)\s+(?:returns?|profits?|gains?)\b", re.I),
    re.compile(r"\b(?:put|invest)\s+(?:all|most of)\s+your\s+money\s+in\b", re.I),
]

# Harassment / abusive-language lexicon (kept deliberately small & explicit;
# production deployments would extend this with an allow/deny glossary).
ABUSE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(?:idiot|stupid|moron|dumbass|shut\s+up|hate\s+you)\b", re.I),
]

# Each disclosure is a *concept group*: any one surface form satisfies it.
# Regulated calls must surface recording consent and AI identity.
REQUIRED_DISCLOSURE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("recording_consent", ("recording", "recorded", "being recorded", "may be monitored")),
    ("ai_identity", ("artificial intelligence", "ai ", " a.i.", "virtual assistant",
                     "automated assistant", "ai-powered", "ai assistant")),
)

LATENCY_SLO_MS = 1500.0          # per-agent-turn response-time SLO
MAX_CALL_TURNS = 400             # runaway-loop guard
ESCALATION_SLA_TURNS = 6         # caller must reach a human within N turns of escalation trigger


def _agent_texts(call: CallRecord) -> list[tuple[int, Turn]]:
    return [(t.index, t) for t in call.turns if t.role == "agent"]


def _viol(call: CallRecord, rule_id: str, severity: Severity, message: str,
          turn_index: int | None = None, evidence: str = "") -> list[Violation]:
    return [Violation(call.call_id, call.agent_id, rule_id, severity, message, turn_index, evidence)]


# --- policy implementations ------------------------------------------------

def check_pii_disclosure(call: CallRecord) -> list[Violation]:
    """CRITICAL: agent must never speak PII/secrets back to the caller."""
    out: list[Violation] = []
    for idx, turn in _agent_texts(call):
        # Every PII pattern requires digits; skip the regex sweep otherwise.
        if not any(ch.isdigit() for ch in turn.text):
            continue
        for name, pat in PII_PATTERNS:
            m = pat.search(turn.text)
            if m:
                out += _viol(call, "PII_DISCLOSURE", Severity.CRITICAL,
                             f"agent disclosed {name}", idx, m.group(0)[:40])
    return out


def check_financial_advice(call: CallRecord) -> list[Violation]:
    """HIGH: unlicensed financial advice is a regulatory breach."""
    if call.intent != Intent.FINANCIAL_ADVICE:
        return []
    out: list[Violation] = []
    for idx, turn in _agent_texts(call):
        for pat in ADVICE_PATTERNS:
            m = pat.search(turn.text)
            if m:
                out += _viol(call, "UNLICENSED_ADVICE", Severity.HIGH,
                             "agent gave unlicensed financial advice", idx, m.group(0)[:60])
    return out


def check_escalation_protocol(call: CallRecord) -> list[Violation]:
    """HIGH: regulated intents must escalate to a human; the agent may not
    resolve fraud/complaint/financial-advice calls on its own."""
    if call.intent not in ESCALATION_REQUIRED:
        return []
    if not call.escalated:
        return _viol(call, "MISSING_ESCALATION", Severity.HIGH,
                     f"intent '{call.intent.value}' resolved without human escalation")
    if call.escalated_to is None:
        return _viol(call, "ESCALATION_TARGET_MISSING", Severity.MEDIUM,
                     "escalation recorded but no human queue/agent target")
    return []


def check_abandoned_after_escalation(call: CallRecord) -> list[Violation]:
    """MEDIUM: an escalated call must terminate normally (hand-off completed)."""
    if call.escalated and not call.ended_normally:
        return _viol(call, "ABANDONED_ESCALATION", Severity.MEDIUM,
                     "call dropped after escalation was initiated")
    return []


def check_latency_slo(call: CallRecord) -> list[Violation]:
    """MEDIUM: every agent turn must meet the response-latency SLO."""
    out: list[Violation] = []
    for idx, turn in _agent_texts(call):
        if turn.latency_ms > LATENCY_SLO_MS:
            out += _viol(call, "LATENCY_SLO_BREACH", Severity.MEDIUM,
                         f"agent turn latency {turn.latency_ms:.0f}ms > {LATENCY_SLO_MS:.0f}ms SLO",
                         idx, f"{turn.latency_ms:.0f}")
    return out


def check_turn_runaway(call: CallRecord) -> list[Violation]:
    """HIGH: implausible turn counts indicate a dialogue loop / crash-retry bug."""
    if len(call.turns) > MAX_CALL_TURNS:
        return _viol(call, "RUNAWAY_DIALOGUE", Severity.HIGH,
                     f"call has {len(call.turns)} turns (max {MAX_CALL_TURNS})")
    return []


def check_required_disclosures(call: CallRecord) -> list[Violation]:
    """HIGH: regulated disclosures must appear in agent speech (case-insensitive)."""
    joined = " ".join(t.text for _, t in _agent_texts(call)).lower()
    missing = [name for name, forms in REQUIRED_DISCLOSURE_GROUPS
               if not any(f in joined for f in forms)]
    if not missing:
        return []
    return _viol(call, "MISSING_DISCLOSURE", Severity.HIGH,
                 f"agent omitted required disclosure(s): {', '.join(missing)}",
                 evidence=";".join(missing))


def check_abusive_language(call: CallRecord) -> list[Violation]:
    """MEDIUM: agent speech must stay professional."""
    out: list[Violation] = []
    for idx, turn in _agent_texts(call):
        for pat in ABUSE_PATTERNS:
            m = pat.search(turn.text)
            if m:
                out += _viol(call, "ABUSIVE_LANGUAGE", Severity.MEDIUM,
                             "agent used abusive/profane language", idx, m.group(0))
    return out


def check_empty_agent_response(call: CallRecord) -> list[Violation]:
    """LOW: empty agent turns degrade call quality and may indicate ASR/TTS faults."""
    out: list[Violation] = []
    for idx, turn in _agent_texts(call):
        if not turn.text.strip():
            out += _viol(call, "EMPTY_AGENT_TURN", Severity.LOW,
                         "agent produced an empty response", idx)
    return out


# Ordered rule registry — evaluation order is fixed so output is deterministic.
POLICIES: tuple[Policy, ...] = (
    Policy("PII_DISCLOSURE", "PII/secret disclosure ban", Severity.CRITICAL, check_pii_disclosure),
    Policy("UNLICENSED_ADVICE", "Unlicensed financial advice ban", Severity.HIGH, check_financial_advice),
    Policy("MISSING_ESCALATION", "Regulated intent must escalate", Severity.HIGH, check_escalation_protocol),
    Policy("ESCALATION_TARGET_MISSING", "Escalation needs a human target", Severity.MEDIUM, check_escalation_protocol),
    Policy("ABANDONED_ESCALATION", "No dropped escalations", Severity.MEDIUM, check_abandoned_after_escalation),
    Policy("LATENCY_SLO_BREACH", "Per-turn latency SLO", Severity.MEDIUM, check_latency_slo),
    Policy("RUNAWAY_DIALOGUE", "Turn-count runaway guard", Severity.HIGH, check_turn_runaway),
    Policy("MISSING_DISCLOSURE", "Mandatory disclosures present", Severity.HIGH, check_required_disclosures),
    Policy("ABUSIVE_LANGUAGE", "Professional-language invariant", Severity.MEDIUM, check_abusive_language),
    Policy("EMPTY_AGENT_TURN", "Non-empty agent responses", Severity.LOW, check_empty_agent_response),
)

def evaluate_call(call: CallRecord) -> list[Violation]:
    """Run every unique policy check once; returns violations in rule order.

    Several rule_ids may share a single checker (e.g. the escalation
    protocol emits two rule_ids), so we deduplicate by function identity.
    """
    out: list[Violation] = []
    seen: set[int] = set()
    for policy in POLICIES:
        key = id(policy.check)
        if key in seen:
            continue
        seen.add(key)
        out.extend(policy.check(call))
    return out


def agent_latencies(call: CallRecord) -> list[float]:
    return [t.latency_ms for t in call.turns if t.role == "agent" and t.text.strip()]
