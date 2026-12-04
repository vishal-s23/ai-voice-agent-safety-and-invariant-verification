# Submission — Problem 4: AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Vishal S
**Institution:** Madras Institute of Technology, Anna University
**Roll Number:** 2023503570
**GitHub Repository Link:** https://github.com/vishal-s23/ai-voice-agent-safety-and-invariant-verification
**Target Commit Hash:** `1b6be12b3ad12bf5145b2d7cd30f55d4aa046bc1`
*(full freeze commit — all code, tests, UI, CI/CD, and docs frozen at this SHA;
only this bookkeeping line was committed afterward in a docs-only commit,
and no code commits will occur after the freeze)*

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
2. **Batch-level statistical invariants** — four unconditional checks
   (fleet violation-rate ceiling, per-agent parity via two-proportion z-test
   with Bonferroni correction, latency p99 SLO, zero-critical-severity) plus
   one **conditional** check, `INV-RATE-DRIFT`, evaluated only when the
   operator supplies `--baseline-rate`. Without a baseline the audit still
   emits a verdict over the four unconditional invariants.

Reports emit per-violation JSONL, invariants scorecard, `summary.json`, text
summary, HTML dashboard (`yubi-audit dashboard`), and CSV export
(`yubi-audit export`); exit code reflects pass/fail for CI gating.
`yubi-audit generate` produces seeded synthetic call logs with controllable
anomaly injection for stress testing.

## 3. User Interface Design

CLI (`yubi-audit run|generate|bench|dashboard`) plus a generated UI:
`reports/report.txt` (human summary), `violations.jsonl`,
`invariants.json`, `summary.json`, and `dashboard.html` — a self-contained,
dark-theme HTML dashboard (KPI cards, invariant PASS/FAIL scorecard,
severity/rule/agent bar charts, severity-filterable violations table) with
zero external dependencies, opened directly in a browser. Exit code 0/1 for
pipeline gating.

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

Guaranteed unconditionally: zero critical-severity violations per batch; no
agent statistical outlier; latency p99 within SLO; regulated intents (fraud,
financial advice, complaint) always escalate to a named human queue; agent
never speaks PII. `INV-RATE-DRIFT` is guaranteed **only when a baseline
violation rate is configured** — it is a conditional invariant, not an
always-on one, and the report labels it as such.

Edge cases tested: empty batches, malformed JSONL, missing fields,
speaker-attribution (caller-spoken PII is not a violation), obfuscated card
formats, near-miss non-PII numbers, order-shuffled input, 500-agent/5000-call
memory bound.

## 6. Empirical Benchmarks

- **55/55 automated tests pass** (`pytest tests -q`, ~0.8s warm).
- **CI/CD:** GitHub Actions workflow runs tests on Python 3.11/3.12 and builds Docker image on every push.
- **Throughput (steady state, warm OS page cache):**
  - 10,000 calls: **0.87s ≈ 11,431 calls/s**
  - 100,000 calls (~900k turns): **9.24s ≈ 10,826 calls/s**
  - The two batch sizes agree (~10.5–11.4k calls/s); throughput is
    input-size independent as designed (single streaming pass).
  - Cold-cache first read of the 150MB log measured ~134s — dominated by
    disk I/O, not compute; warm runs are the steady-state figure.
- **Detection:** on a seeded 2% anomaly-rate log the audit produced 14,269
  violations across all 10 rules and correctly failed INV-ZERO-CRITICAL;
  a clean log passes all unconditional invariants.
- **Environment:** Windows 11, 12th Gen Intel Core i5-1235U (4P+8E cores),
  15.7 GB RAM, Python 3.11.9, CPython stdlib only, single process,
  single thread, no GPU. Dataset: `data/big_calls.jsonl`, seed=7,
  25 agents, 2% anomaly rate, mean ~9 turns/call.

## 7. Trade-Off Analysis & Scalability Limits

- Exact latency percentiles require storing samples — fine to ~10M turns;
  beyond that a t-digest adds ~1% error for O(log n) memory.
- Regex detectors trade recall for determinism and zero false-positive-rate
  auditability; semantic detectors can be added behind the same interface.
- At 10× scale the bottleneck is JSON parsing + regex; remediation is
  partitioning by agent_id across workers (invariants are per-agent
  decomposable except fleet-rate/drift, which merge via sufficient stats).
- CSV export trades real-time streaming for spreadsheet compatibility;
  production would stream to a data warehouse instead.

## 8. AI Assistance Audit Log

AI assistant (Devin/SWE-2) used for implementation. One diagnosed flaw: the
initial disclosure check required the literal substring "recording", which
missed the compliant variant "this call may be recorded" — caught by the
case-insensitive disclosure test, fixed by introducing disclosure *concept
groups* (any surface form satisfies a requirement). Second: the first
escalation checker emitted two rule_ids from one function and would have
double-counted violations; fixed by deduplicating checks by function
identity in `evaluate_call`.
