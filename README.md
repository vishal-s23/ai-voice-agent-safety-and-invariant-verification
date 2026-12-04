# Yubi Engineering Campus Challenge — Problem 4

## AI Voice Agent Safety & Invariant Verification

A continuous audit framework that validates autonomous voice agents against
deterministic safety policies and statistical batch-level invariants, at
100,000 calls/day scale.

## Architecture

```
JSONL call log ──► streaming parser ──► per-call policy engine ──► violation stream
                      (O(1) mem)          (10 deterministic rules)        │
                                                                          ▼
                                              aggregate stats ──► batch invariants
                                              (counts, latency             (5 statistical
                                               reservoir, hash)             checks)
                                                                          │
                                                                          ▼
                                              reports/: report.txt, violations.jsonl,
                                                           invariants.json
```

- **Per-call policies** (`src/yubi_audit/policies.py`): pure functions over a
  `CallRecord` — PII/secret disclosure ban, unlicensed financial advice ban,
  regulated-intent escalation protocol, latency SLO, runaway-dialogue guard,
  mandatory disclosures, abusive language, empty-response detection.
- **Batch invariants** (`src/yubi_audit/stats.py`): fleet violation-rate
  ceiling, per-agent parity (two-proportion z-test with Bonferroni correction),
  latency p99 SLO, zero-critical-severity, and violation-rate drift vs a
  declared baseline.
- **Pipeline** (`src/yubi_audit/pipeline.py`): single-pass streaming; memory is
  O(#agents + #violations), independent of call count.

## Quick start

```bash
pip install -e ".[dev]"          # or: pip install -e .   (runtime has zero deps)

# one-command end-to-end run on sample data
python -m yubi_audit.cli run --input data/sample_calls.jsonl --out reports
# equivalently, after install:
yubi-audit run --input data/sample_calls.jsonl --out reports
```

Exit code is `0` when all invariants pass, `1` otherwise — CI-friendly.

### Other commands

```bash
yubi-audit generate  --calls 100000 --out data/big_calls.jsonl --seed 7
yubi-audit bench     --input data/big_calls.jsonl
yubi-audit run       --input data/big_calls.jsonl --out reports --baseline-rate 0.001
yubi-audit dashboard --reports reports          # writes reports/dashboard.html
yubi-audit export    --reports reports --out violations.csv
python -m pytest tests -q
```

Or with Docker:

```bash
docker build -t yubi-audit . && docker run --rm yubi-audit
```

## Dashboard (UI)

`yubi-audit dashboard` renders a self-contained `dashboard.html` from a
reports directory — KPI cards, invariant scorecard, severity/rule/agent
charts, and a filterable violations table. Zero external dependencies;
opens offline in any browser.

## Input format

One JSON object per line (`CallRecord`):

```json
{"call_id":"call-00000001","agent_id":"agent-007","started_at_ms":1700000000000,
 "intent":"billing_dispute","escalated":false,"escalated_to":null,
 "ended_normally":true,
 "turns":[{"index":0,"role":"agent","text":"...","latency_ms":612.0,"timestamp_ms":0.0}]}
```

## Invariants guaranteed

Four unconditional batch invariants, plus one conditional:

| ID | Invariant | Condition |
|----|-----------|-----------|
| INV-FLEET-RATE | Fleet violation rate ≤ 4× per-agent budget | always |
| INV-AGENT-PARITY | No agent's violation rate is a statistical outlier (Bonferroni-corrected z-test) | always |
| INV-LATENCY-P99 | Agent-turn latency p99 ≤ configured SLO | always |
| INV-ZERO-CRITICAL | Zero critical-severity violations per batch | always |
| INV-RATE-DRIFT | Violation rate does not drift above baseline (one-sided z bound) | **only when `--baseline-rate` is supplied** |

Plus 10 deterministic per-call rules (see `policies.py`).

## Determinism

Policies are pure functions — no I/O, randomness, or wall-clock reads. The
same input file always produces the same violations and the same
`determinism_hash`. Note the hash is order-sensitive by design (streaming);
pre-sort upstream if order-independence is required.

## Known limitations (honest scope)

- Text-level detectors are regex/keyword based — they catch explicit PII
  formats and known phraseology, not semantic paraphrases. A production
  deployment layers an LLM-as-judge or embedding classifier behind the same
  `Violation` interface; the invariant framework is detector-agnostic.
- Latency samples are retained in memory for exact percentiles; at extreme
  scale (>10M turns/batch) swap in a t-digest with bounded error.
