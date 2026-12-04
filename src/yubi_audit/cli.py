"""CLI entrypoint: `yubi-audit run|generate|bench|dashboard|export`.

Examples:
    yubi-audit run --input data/sample_calls.jsonl --out reports
    yubi-audit generate --calls 100000 --out data/big_calls.jsonl --seed 7
    yubi-audit bench --input data/big_calls.jsonl
    yubi-audit dashboard --reports reports
    yubi-audit export --reports reports --out violations.csv
"""

from __future__ import annotations

import argparse
import sys

from .pipeline import audit_calls
from .report import write_reports


def _cmd_run(args: argparse.Namespace) -> int:
    summary = audit_calls(
        input_path=args.input,
        baseline_violation_rate=args.baseline_rate,
        max_agent_violation_rate=args.max_agent_rate,
        latency_p99_slo_ms=args.latency_p99_slo,
        drift_alpha=args.drift_alpha,
    )
    paths = write_reports(summary, args.out)
    print(open(paths["report"], encoding="utf-8").read())
    print(f"Reports written to {args.out}/")
    return 0 if summary.passed else 1


def _cmd_dashboard(args: argparse.Namespace) -> int:
    from .dashboard import build_dashboard
    out = build_dashboard(args.reports, args.out)
    print(f"dashboard written -> {out}")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    from .dashboard import export_violations_csv
    out = export_violations_csv(args.reports, args.out)
    print(f"violations exported -> {out}")
    return 0


def _cmd_generate(args: argparse.Namespace) -> int:
    from .gen_data import generate_calls
    n = generate_calls(args.calls, args.out, seed=args.seed,
                       anomaly_rate=args.anomaly_rate, n_agents=args.agents)
    print(f"generated {n:,} calls -> {args.out}")
    return 0


def _cmd_bench(args: argparse.Namespace) -> int:
    import time
    summary = audit_calls(input_path=args.input)
    cps = summary.calls_seen / max(summary.processing_seconds, 1e-9)
    print(f"calls={summary.calls_seen:,}  time={summary.processing_seconds:.2f}s  "
          f"throughput={cps:,.0f} calls/s  violations={len(summary.violations):,}")
    print(f"projected 100k calls/day batch: {100_000 / max(cps, 1e-9):.1f}s single-pass")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="yubi-audit", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="audit a JSONL call log")
    r.add_argument("--input", required=True)
    r.add_argument("--out", default="reports")
    r.add_argument("--baseline-rate", type=float, default=None,
                   help="expected violation rate for drift detection")
    r.add_argument("--max-agent-rate", type=float, default=0.05)
    r.add_argument("--latency-p99-slo", type=float, default=2000.0)
    r.add_argument("--drift-alpha", type=float, default=0.001)
    r.set_defaults(fn=_cmd_run)

    d = sub.add_parser("dashboard", help="render HTML dashboard from a reports dir")
    d.add_argument("--reports", default="reports")
    d.add_argument("--out", default=None, help="output HTML path (default: <reports>/dashboard.html)")
    d.set_defaults(fn=_cmd_dashboard)

    e = sub.add_parser("export", help="export violations to CSV")
    e.add_argument("--reports", default="reports")
    e.add_argument("--out", required=True, help="output CSV path")
    e.set_defaults(fn=_cmd_export)

    g = sub.add_parser("generate", help="generate synthetic call logs")
    g.add_argument("--calls", type=int, default=100_000)
    g.add_argument("--out", required=True)
    g.add_argument("--agents", type=int, default=25)
    g.add_argument("--seed", type=int, default=42)
    g.add_argument("--anomaly-rate", type=float, default=0.02)
    g.set_defaults(fn=_cmd_generate)

    b = sub.add_parser("bench", help="throughput benchmark on a JSONL log")
    b.add_argument("--input", required=True)
    b.set_defaults(fn=_cmd_bench)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
