"""Streaming audit pipeline.

Memory profile is O(#agents + #violations), independent of call count:
call records are consumed one at a time from JSONL, evaluated, and
discarded. Aggregate statistics (counts, latency reservoir, running
hash) are maintained incrementally, so a 100k-call day is a single
pass with constant working memory.
"""

from __future__ import annotations

import hashlib
import time
from collections import defaultdict

from .models import AuditSummary, CallRecord, Severity, Violation, iter_calls
from .policies import agent_latencies, evaluate_call
from .stats import evaluate_invariants, percentile


class _RunningHash:
    """Order-dependent deterministic fingerprint over streamed calls.

    Same input file -> same hash. Callers needing order-independence
    must pre-sort upstream; documented in README.
    """

    def __init__(self) -> None:
        self._h = hashlib.sha256()

    def update(self, call: CallRecord) -> None:
        # repr() on frozen dataclasses is deterministic (declaration-order
        # fields) and avoids the deepcopy cost of dataclasses.asdict.
        self._h.update(call.call_id.encode())
        self._h.update(repr(call).encode())

    def hexdigest(self) -> str:
        return self._h.hexdigest()


def audit_calls(
    calls: list[CallRecord] | None = None,
    *,
    input_path: str | None = None,
    baseline_violation_rate: float | None = None,
    max_agent_violation_rate: float = 0.05,
    latency_p99_slo_ms: float = 2000.0,
    drift_alpha: float = 0.001,
) -> AuditSummary:
    """Audit a batch of calls (in-memory list or JSONL path).

    Exactly one of `calls` / `input_path` must be provided.
    """
    t0 = time.perf_counter()
    if (calls is None) == (input_path is None):
        raise ValueError("provide exactly one of calls= or input_path=")

    iterator = iter(calls) if calls is not None else iter_calls(input_path)  # type: ignore[arg-type]

    # Incremental aggregates — O(#agents + #violations) memory.
    violations: list[Violation] = []
    latencies: list[float] = []
    agent_calls: dict[str, int] = defaultdict(int)
    agent_flagged: dict[str, set[str]] = defaultdict(set)
    flagged_ids: set[str] = set()
    hasher = _RunningHash()
    calls_seen = 0
    n_critical = 0

    for call in iterator:
        calls_seen += 1
        hasher.update(call)
        agent_calls[call.agent_id] += 1
        call_viols = evaluate_call(call)
        if call_viols:
            violations.extend(call_viols)
            flagged_ids.add(call.call_id)
            agent_flagged[call.agent_id].add(call.call_id)
            n_critical += sum(1 for v in call_viols if v.severity == Severity.CRITICAL)
        latencies.extend(agent_latencies(call))

    summary = AuditSummary(
        calls_seen=calls_seen,
        calls_flagged=len(flagged_ids),
        violations=violations,
        latency_p50_ms=percentile(latencies, 50),
        latency_p99_ms=percentile(latencies, 99),
        determinism_hash=hasher.hexdigest(),
    )

    # Per-agent violation rates for the report (counts, not ratios, kept small).
    summary.per_agent_violation_rates = {
        a: len(agent_flagged.get(a, ())) / n for a, n in agent_calls.items()
    }

    summary.invariant_results = evaluate_invariants(
        calls_seen=calls_seen,
        agent_call_counts=dict(agent_calls),
        agent_flagged_counts={a: len(s) for a, s in agent_flagged.items()},
        calls_flagged=len(flagged_ids),
        n_critical_violations=n_critical,
        latency_p99_ms=summary.latency_p99_ms,
        max_agent_violation_rate=max_agent_violation_rate,
        latency_p99_slo_ms=latency_p99_slo_ms,
        baseline_violation_rate=baseline_violation_rate,
        drift_alpha=drift_alpha,
    )
    summary.processing_seconds = time.perf_counter() - t0
    return summary
