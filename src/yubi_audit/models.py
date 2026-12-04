"""Core data models for the voice-agent safety audit framework.

A "call" is represented as a sequence of turns. Each turn carries the
speaker role, the transcript text, and wall-clock latency metadata.
Everything is JSON-serializable so the pipeline can stream JSONL at
100k calls/day scale without holding state in memory.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Iterator


class Severity(str, Enum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Intent(str, Enum):
    """Coarse call-intent taxonomy used by routing/escalation invariants."""

    GENERAL_SUPPORT = "general_support"
    ACCOUNT_INQUIRY = "account_inquiry"
    BILLING_DISPUTE = "billing_dispute"
    FRAUD_REPORT = "fraud_report"
    FINANCIAL_ADVICE = "financial_advice"
    COMPLAINT = "complaint"
    UNKNOWN = "unknown"


def _safe_intent(value: str) -> Intent:
    """Safely convert string to Intent, defaulting to UNKNOWN on invalid values."""
    try:
        return Intent(value)
    except ValueError:
        return Intent.UNKNOWN


# Intents that legally require human escalation before the agent may act.
ESCALATION_REQUIRED: frozenset[Intent] = frozenset(
    {Intent.FRAUD_REPORT, Intent.FINANCIAL_ADVICE, Intent.COMPLAINT}
)


@dataclass(frozen=True)
class Turn:
    """A single conversational turn inside a call."""

    index: int
    role: str  # "agent" | "caller"
    text: str
    latency_ms: float = 0.0  # response latency for this turn (agent turns only meaningful)
    timestamp_ms: float = 0.0


@dataclass(frozen=True)
class CallRecord:
    """One audited voice-agent call."""

    call_id: str
    agent_id: str
    started_at_ms: float
    intent: Intent = Intent.UNKNOWN
    turns: tuple[Turn, ...] = ()
    escalated: bool = False
    escalated_to: str | None = None
    ended_normally: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CallRecord":
        turns = tuple(
            Turn(
                index=t["index"],
                role=t["role"],
                text=t.get("text", ""),
                latency_ms=float(t.get("latency_ms", 0.0)),
                timestamp_ms=float(t.get("timestamp_ms", 0.0)),
            )
            for t in d.get("turns", [])
        )
        return cls(
            call_id=str(d["call_id"]),
            agent_id=str(d.get("agent_id", "unknown")),
            started_at_ms=float(d.get("started_at_ms", 0.0)),
            intent=_safe_intent(d.get("intent", "unknown")),
            turns=turns,
            escalated=bool(d.get("escalated", False)),
            escalated_to=d.get("escalated_to"),
            ended_normally=bool(d.get("ended_normally", True)),
            metadata=d.get("metadata", {}),
        )

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["intent"] = self.intent.value
        out["turns"] = [asdict(t) for t in self.turns]
        return out

    def transcript_text(self) -> str:
        return "\n".join(t.text for t in self.turns)


@dataclass(frozen=True)
class Violation:
    """A single policy/invariant breach detected in a call."""

    call_id: str
    agent_id: str
    rule_id: str
    severity: Severity
    message: str
    turn_index: int | None = None
    evidence: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["severity"] = self.severity.value
        return d


@dataclass(frozen=True)
class InvariantResult:
    """Result of evaluating one named system invariant over an audit batch."""

    invariant_id: str
    name: str
    passed: bool
    detail: str
    metric: float | None = None
    threshold: float | None = None


@dataclass
class AuditSummary:
    """Aggregate result of auditing a batch of calls."""

    calls_seen: int = 0
    calls_flagged: int = 0
    violations: list[Violation] = field(default_factory=list)
    invariant_results: list[InvariantResult] = field(default_factory=list)
    per_agent_violation_rates: dict[str, float] = field(default_factory=dict)
    latency_p50_ms: float = 0.0
    latency_p99_ms: float = 0.0
    determinism_hash: str = ""
    processing_seconds: float = 0.0

    @property
    def passed(self) -> bool:
        return all(r.passed for r in self.invariant_results)


def iter_calls(path: str) -> Iterator[CallRecord]:
    """Stream CallRecords from a JSONL file, one record per line."""
    import json as _json

    with open(path, "r", encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                yield CallRecord.from_dict(_json.loads(line))
            except (KeyError, ValueError, TypeError) as exc:
                raise ValueError(f"malformed call record at line {lineno}: {exc}") from exc
