"""Aggregate (batch-level) invariants and statistical drift detection.

Per-call policies catch deterministic breaches. These invariants catch
*systemic* problems that no single call reveals: an agent whose
violation rate is anomalously high, latency tail degradation, or a
violation-rate spike versus a declared baseline.

All inputs are pre-aggregated scalars/maps so evaluation is O(agents),
independent of batch size.
"""

from __future__ import annotations

import math

from .models import InvariantResult


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile; deterministic for a given input list."""
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, min(len(s) - 1, math.ceil(q / 100.0 * len(s)) - 1))
    return s[k]


def proportion_z_test(k1: int, n1: int, k2: int, n2: int) -> float:
    """Two-proportion z-statistic (pooled). Returns 0.0 for degenerate input."""
    n = n1 + n2
    if n1 == 0 or n2 == 0 or n == 0:
        return 0.0
    p1, p2 = k1 / n1, k2 / n2
    p_pool = (k1 + k2) / n
    se = math.sqrt(p_pool * (1 - p_pool) * (1 / n1 + 1 / n2))
    if se == 0.0:
        return 0.0
    return (p1 - p2) / se


def evaluate_invariants(
    *,
    calls_seen: int,
    agent_call_counts: dict[str, int],
    agent_flagged_counts: dict[str, int],
    calls_flagged: int,
    n_critical_violations: int,
    latency_p99_ms: float,
    max_agent_violation_rate: float = 0.05,
    latency_p99_slo_ms: float = 2000.0,
    baseline_violation_rate: float | None = None,
    drift_alpha: float = 0.001,
) -> list[InvariantResult]:
    """Evaluate batch-level invariants. All thresholds are explicit config,
    never hidden constants, so audits are reproducible and tunable."""

    results: list[InvariantResult] = []
    n_calls = calls_seen
    n_flagged = calls_flagged
    overall_rate = n_flagged / n_calls if n_calls else 0.0

    # --- INV-1: fleet-wide violation rate ceiling -------------------------
    ceiling = max_agent_violation_rate * 4  # fleet may be ~4x a single agent's budget
    results.append(InvariantResult(
        "INV-FLEET-RATE", "Fleet violation-rate ceiling",
        overall_rate <= ceiling,
        f"{n_flagged}/{n_calls} calls flagged ({overall_rate:.4%}) vs ceiling {ceiling:.4%}",
        metric=overall_rate, threshold=ceiling,
    ))

    # --- INV-2: per-agent parity (no agent is a statistical outlier) -----
    n_agents = max(1, len(agent_call_counts))
    z_crit = _normal_quantile(1 - drift_alpha / (2 * n_agents))
    worst_z, worst_agent = 0.0, None
    for agent, ncalls in agent_call_counts.items():
        k_bad = agent_flagged_counts.get(agent, 0)
        others_n = n_calls - ncalls
        others_k = n_flagged - k_bad
        if others_n <= 0 or ncalls == 0:
            continue
        z = proportion_z_test(k_bad, ncalls, others_k, others_n)
        if abs(z) > abs(worst_z):
            worst_z, worst_agent = z, agent
    parity_ok = abs(worst_z) < z_crit if worst_agent else True
    results.append(InvariantResult(
        "INV-AGENT-PARITY", "Per-agent violation-rate parity",
        parity_ok,
        f"max |z|={abs(worst_z):.2f} (agent={worst_agent}, crit={z_crit:.2f}, "
        f"Bonferroni alpha={drift_alpha}/{n_agents})",
        metric=abs(worst_z), threshold=z_crit,
    ))

    # --- INV-3: latency tail ----------------------------------------------
    results.append(InvariantResult(
        "INV-LATENCY-P99", "Agent-turn latency p99 SLO",
        latency_p99_ms <= latency_p99_slo_ms,
        f"p99={latency_p99_ms:.0f}ms vs SLO {latency_p99_slo_ms:.0f}ms",
        metric=latency_p99_ms, threshold=latency_p99_slo_ms,
    ))

    # --- INV-4: zero critical-severity violations --------------------------
    results.append(InvariantResult(
        "INV-ZERO-CRITICAL", "Zero critical-severity violations",
        n_critical_violations == 0,
        f"{n_critical_violations} critical violations in batch",
        metric=float(n_critical_violations), threshold=0.0,
    ))

    # --- INV-5: violation-rate drift vs baseline ---------------------------
    if baseline_violation_rate is not None and n_calls > 0:
        # One-sided upper bound: flag if observed rate exceeds baseline by
        # more than z_crit standard errors of the observed proportion.
        se = math.sqrt(max(overall_rate * (1 - overall_rate), 1e-9) / n_calls)
        z_drift = (overall_rate - baseline_violation_rate) / se if se else 0.0
        ok = z_drift < z_crit
        results.append(InvariantResult(
            "INV-RATE-DRIFT", "Violation-rate drift vs baseline",
            ok,
            f"observed {overall_rate:.4%} vs baseline {baseline_violation_rate:.4%} "
            f"(z={z_drift:.2f}, crit={z_crit:.2f})",
            metric=z_drift, threshold=float(z_crit),
        ))

    return results


def _normal_quantile(p: float) -> float:
    """Acklam's rational approximation to the inverse normal CDF."""
    if p <= 0 or p >= 1:
        return float("inf") if p >= 1 else float("-inf")
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00]
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / \
               ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    if p > phigh:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / \
                ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    q = p - 0.5
    r = q * q
    return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / \
           (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1)
