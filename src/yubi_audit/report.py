"""Report generation: human-readable summary + machine-readable JSONL."""

from __future__ import annotations

import json
import os
from collections import Counter

from .models import AuditSummary, Severity

SEVERITY_ORDER = [Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM, Severity.LOW, Severity.INFO]


def severity_counts(summary: AuditSummary) -> dict[str, int]:
    c = Counter(v.severity.value for v in summary.violations)
    return {s.value: c.get(s.value, 0) for s in SEVERITY_ORDER}


def render_text_report(summary: AuditSummary, *, top_rules: int = 10) -> str:
    lines: list[str] = []
    lines.append("=" * 72)
    lines.append("YUBI VOICE-AGENT SAFETY AUDIT - BATCH REPORT")
    lines.append("=" * 72)
    lines.append(f"Calls audited        : {summary.calls_seen:,}")
    lines.append(f"Calls flagged        : {summary.calls_flagged:,} "
                 f"({summary.calls_flagged / max(summary.calls_seen,1):.2%})")
    lines.append(f"Violations           : {len(summary.violations):,}")
    sc = severity_counts(summary)
    lines.append("  by severity        : " + ", ".join(f"{k}={v}" for k, v in sc.items()))
    lines.append(f"Latency p50 / p99   : {summary.latency_p50_ms:.0f}ms / {summary.latency_p99_ms:.0f}ms")
    lines.append(f"Determinism hash    : {summary.determinism_hash[:16]}...")
    lines.append(f"Processing time     : {summary.processing_seconds:.2f}s")
    lines.append("")
    lines.append("INVARIANTS")
    for r in summary.invariant_results:
        mark = "PASS" if r.passed else "FAIL"
        lines.append(f"  [{mark}] {r.invariant_id:<18} {r.name:<38} {r.detail}")
    lines.append("")
    lines.append(f"OVERALL VERDICT     : {'PASS' if summary.passed else 'FAIL'}")
    lines.append("")

    rule_counts = Counter(v.rule_id for v in summary.violations)
    if rule_counts:
        lines.append("TOP VIOLATION RULES")
        for rule, n in rule_counts.most_common(top_rules):
            lines.append(f"  {rule:<28} {n:,}")
        lines.append("")

    worst_agents = sorted(summary.per_agent_violation_rates.items(),
                          key=lambda kv: -kv[1])[:5]
    if worst_agents:
        lines.append("AGENTS WITH HIGHEST VIOLATION RATES")
        for agent, rate in worst_agents:
            lines.append(f"  {agent:<24} {rate:.2%}")
        lines.append("")
    return "\n".join(lines)


def write_reports(summary: AuditSummary, out_dir: str) -> dict[str, str]:
    """Write report.txt, violations.jsonl, invariants.json. Returns paths."""
    os.makedirs(out_dir, exist_ok=True)
    paths: dict[str, str] = {}

    txt_path = os.path.join(out_dir, "report.txt")
    with open(txt_path, "w", encoding="utf-8") as fh:
        fh.write(render_text_report(summary))
    paths["report"] = txt_path

    viol_path = os.path.join(out_dir, "violations.jsonl")
    with open(viol_path, "w", encoding="utf-8") as fh:
        for v in summary.violations:
            fh.write(json.dumps(v.to_dict(), sort_keys=True) + "\n")
    paths["violations"] = viol_path

    inv_path = os.path.join(out_dir, "invariants.json")
    with open(inv_path, "w", encoding="utf-8") as fh:
        json.dump([{
            "invariant_id": r.invariant_id, "name": r.name, "passed": r.passed,
            "detail": r.detail, "metric": r.metric, "threshold": r.threshold,
        } for r in summary.invariant_results], fh, indent=2)
    paths["invariants"] = inv_path

    sum_path = os.path.join(out_dir, "summary.json")
    with open(sum_path, "w", encoding="utf-8") as fh:
        json.dump({
            "calls_seen": summary.calls_seen,
            "calls_flagged": summary.calls_flagged,
            "n_violations": len(summary.violations),
            "severity_counts": severity_counts(summary),
            "latency_p50_ms": summary.latency_p50_ms,
            "latency_p99_ms": summary.latency_p99_ms,
            "determinism_hash": summary.determinism_hash,
            "processing_seconds": summary.processing_seconds,
            "passed": summary.passed,
            "per_agent_violation_rates": summary.per_agent_violation_rates,
        }, fh, indent=2)
    paths["summary"] = sum_path

    return paths
