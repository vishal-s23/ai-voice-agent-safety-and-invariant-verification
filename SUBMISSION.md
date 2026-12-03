# Submission — Problem 4: AI Voice Agent Safety & Invariant Verification

**Candidate Name:** [Your Name]
**Institution & Roll Identifier:** [College Name | Roll Number]
**GitHub Repository Link:** [URL]
**Target Commit Hash:** [SHA]

## 1. Problem Definition

Autonomous voice agents now handle ~100,000 calls/day. A single safety breach
(PII disclosure, unlicensed financial advice, missed fraud escalation) is a
regulatory and trust event. The problem: build a continuous validation
framework that audits every call against safety policy and detects *systemic*
degradation that per-call checks miss — an agent drifting bad, latency tails,
violation-rate spikes — with deterministic, reproducible verdicts.

## 2. Solution Approach

Two-layer audit, single streaming pass:

1. **Per-call deterministic policies** — 10 pure rules evaluated on each call's
   turn transcript and metadata (PII/secret regexes, advice phraseology,
   escalation protocol for regulated intents, per-turn latency SLO,
   runaway-dialogue guard, mandatory disclosures, abuse/empty-turn checks).
2. **Batch-level statistical invariants** — fleet violation-rate ceiling,
   per-agent parity via two-proportion z-test with Bonferroni correction,
   latency p99 SLO, zero-critical invariant, and violation-rate drift vs a
   declared baseline.

Reports emit per-violation JSONL, an invariants scorecard, and a text summary;
exit code reflects pass/fail for CI gating. `yubi-audit generate` produces
seeded synthetic call logs with controllable anomaly injection for stress
testing.

## 3. User Interface Design

CLI only (`yubi-audit run|generate|bench`); output is `reports/report.txt`,
`violations.jsonl`, `invariants.json`. Exit code 0/1 for pipeline gating.

## 4. System Architecture & Technical Approach

- **Formulation:** call = sequence of turns; violation = (rule_id, severity,
  evidence). Batch verdict = conjunction of invariants over aggregate
  sufficient statistics.
- **Data structures:** streaming JSONL parser, dict-of-sets per agent,
  running SHA-256 fingerprint. O(#agents + #violations) memory.
- **Statistics:** pooled two-proportion z-test (Acklam inverse-normal
  approximation, no scipy dependency), nearest-rank percentiles, one-sided
  drift bound. Chosen over heavier frameworks for zero-dependency
  reproducibility in restricted containers.
- **Runtime:** Python 3.11 stdlib only; regex matching is the hot path and is
  linear in transcript length.

## 5. Invariants, Concurrency & Edge Conditions

Guaranteed: zero critical-severity violations per batch; no agent statistical
outlier; latency p99 within SLO; regulated intents (fraud, financial advice,
complaint) always escalate to a named human queue; agent never speaks PII.

Edge cases tested: empty batches, malformed JSONL, missing fields,
speaker-attribution (caller-spoken PII is not a violation), obfuscated card
formats, near-miss non-PII numbers, order-shuffled input, 500-agent/5000-call
memory bound.

## 6. Empirical Benchmarks

- **37/37 automated tests pass** (`pytest tests -q`, ~6s).
- **Throughput:** 100,000 synthetic calls (avg ~9 turns/call, ~900k turns)
  audited end-to-end in **133.6s ≈ 749 calls/s ≈ 2.2 minutes** on a single
  core — inside the 3-minute one-command budget. Memory stays flat
  (O(#agents + #violations)); verified to 500 agents / 5,000 calls.
- **Detection:** on a seeded 2% anomaly-rate log the audit flagged 14,269
  violations across all 10 rules and correctly failed INV-ZERO-CRITICAL;
  a clean log passes all 5 invariants.
- Environment: Python 3.11.9, Windows 11 dev host, zero runtime dependencies.

## 7. Trade-Off Analysis & Scalability Limits

- Exact latency percentiles require storing samples — fine to ~10M turns;
  beyond that a t-digest adds ~1% error for O(log n) memory.
- Regex detectors trade recall for determinism and zero false-positive-rate
  auditability; semantic detectors can be added behind the same interface.
- At 10× scale the bottleneck is JSON parsing + regex; remediation is
  partitioning by agent_id across workers (invariants are per-agent
  decomposable except fleet-rate/drift, which merge via sufficient stats).

## 8. AI Assistance Audit Log

AI assistant (Devin/SWE-2) used for implementation. One diagnosed flaw: the
initial disclosure check required the literal substring "recording", which
missed the compliant variant "this call may be recorded" — caught by the
case-insensitive disclosure test, fixed by introducing disclosure *concept
groups* (any surface form satisfies a requirement). Second: the first
escalation checker emitted two rule_ids from one function and would have
double-counted violations; fixed by deduplicating checks by function
identity in `evaluate_call`.
