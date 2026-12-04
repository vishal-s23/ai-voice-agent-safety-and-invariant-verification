"""Self-contained HTML dashboard generator.

Reads the JSON artifacts produced by `write_reports` (summary.json,
invariants.json, violations.jsonl) and renders a single-file HTML report
with zero external dependencies — safe to open offline or attach to a
review. No JavaScript framework; a few lines of vanilla JS only for the
violations table filter.
"""

from __future__ import annotations

import html
import json
import os
from collections import Counter

SEVERITY_COLORS = {
    "critical": "#dc2626", "high": "#ea580c", "medium": "#d97706",
    "low": "#2563eb", "info": "#6b7280",
}
SEVERITY_ORDER = ["critical", "high", "medium", "low", "info"]
MAX_TABLE_ROWS = 500


def _load(report_dir: str) -> dict:
    def _json(name, default):
        p = os.path.join(report_dir, name)
        if not os.path.exists(p):
            return default
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)

    violations = []
    vpath = os.path.join(report_dir, "violations.jsonl")
    if os.path.exists(vpath):
        with open(vpath, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    violations.append(json.loads(line))
    return {
        "summary": _json("summary.json", {}),
        "invariants": _json("invariants.json", []),
        "violations": violations,
    }


def _esc(s) -> str:
    return html.escape(str(s), quote=True)


def _bar(value: float, max_value: float, color: str) -> str:
    pct = 0.0 if max_value <= 0 else min(100.0, 100.0 * value / max_value)
    return (f'<div class="bar"><div class="fill" style="width:{pct:.1f}%;'
            f'background:{color}"></div><span>{value:,}</span></div>')


def render_dashboard(report_dir: str) -> str:
    data = _load(report_dir)
    s = data["summary"]
    inv = data["invariants"]
    viol = data["violations"]

    n_calls = s.get("calls_seen", 0)
    n_flagged = s.get("calls_flagged", 0)
    flag_rate = (n_flagged / n_calls) if n_calls else 0.0
    passed = s.get("passed", all(i.get("passed") for i in inv))
    verdict = "PASS" if passed else "FAIL"
    verdict_color = "#16a34a" if passed else "#dc2626"

    sev_counts = s.get("severity_counts") or dict(Counter(v["severity"] for v in viol))
    rule_counts = Counter(v["rule_id"] for v in viol)
    agent_rates = s.get("per_agent_violation_rates", {})
    top_agents = sorted(agent_rates.items(), key=lambda kv: -kv[1])[:10]

    # --- KPI cards -----------------------------------------------------
    kpi_html = "".join(
        f'<div class="kpi"><div class="kpi-label">{_esc(label)}</div>'
        f'<div class="kpi-value">{_esc(val)}</div>'
        + (f'<div class="kpi-sub">{_esc(sub)}</div>' if sub else "") + "</div>"
        for label, val, sub in [
            ("Calls audited", f"{n_calls:,}", ""),
            ("Calls flagged", f"{n_flagged:,}", f"{flag_rate:.2%} of calls"),
            ("Violations", f"{len(viol):,}", ""),
            ("Latency p50 / p99", f"{s.get('latency_p50_ms', 0):.0f} / {s.get('latency_p99_ms', 0):.0f} ms", ""),
            ("Processing time", f"{s.get('processing_seconds', 0):.2f} s", ""),
            ("Determinism hash", (s.get("determinism_hash") or "")[:16] + "…", "batch fingerprint"),
        ])

    # --- Invariants table ------------------------------------------------
    inv_rows = ""
    for r in inv:
        ok = bool(r.get("passed"))
        badge = ('<span class="badge pass">PASS</span>' if ok
                 else '<span class="badge fail">FAIL</span>')
        metric = r.get("metric")
        metric_txt = f"{metric:.3f}" if isinstance(metric, float) else (str(metric) if metric is not None else "—")
        thr = r.get("threshold")
        thr_txt = f"{thr:.3f}" if isinstance(thr, float) else (str(thr) if thr is not None else "—")
        inv_rows += (
            f"<tr><td><code>{_esc(r.get('invariant_id',''))}</code></td>"
            f"<td>{_esc(r.get('name',''))}</td><td>{badge}</td>"
            f"<td>{_esc(r.get('detail',''))}</td>"
            f"<td class='num'>{_esc(metric_txt)}</td><td class='num'>{_esc(thr_txt)}</td></tr>"
        )

    # --- Severity bars ----------------------------------------------------
    max_sev = max((sev_counts.get(k, 0) for k in SEVERITY_ORDER), default=0)
    sev_html = "".join(
        f'<div class="sev-row"><span class="sev-name" style="color:{SEVERITY_COLORS[k]}">'
        f'{k.upper()}</span>{_bar(sev_counts.get(k, 0), max_sev, SEVERITY_COLORS[k])}</div>'
        for k in SEVERITY_ORDER if sev_counts.get(k, 0) > 0
    ) or '<div class="empty">No violations</div>'

    # --- Rule bars ---------------------------------------------------------
    max_rule = max(rule_counts.values(), default=0)
    rule_html = "".join(
        f'<div class="sev-row"><span class="sev-name mono">{_esc(rule)}</span>'
        f'{_bar(n, max_rule, "#3b82f6")}</div>'
        for rule, n in rule_counts.most_common(12)
    ) or '<div class="empty">No violations</div>'

    # --- Top agents ---------------------------------------------------------
    agent_html = "".join(
        f"<tr><td>{_esc(a)}</td><td class='num'>{rate:.2%}</td>"
        f"<td>{_bar(rate, max((r for _, r in top_agents), default=0), '#8b5cf6')}</td></tr>"
        for a, rate in top_agents
    ) or '<tr><td colspan="3" class="empty">No per-agent data</td></tr>'

    # --- Violations table ----------------------------------------------------
    shown = viol[:MAX_TABLE_ROWS]
    vrows = ""
    for v in shown:
        sev = v.get("severity", "info")
        color = SEVERITY_COLORS.get(sev, "#6b7280")
        turn = v.get("turn_index")
        turn_txt = "—" if turn is None else str(turn)
        vrows += (
            f'<tr data-sev="{_esc(sev)}"><td><span class="sev-chip" style="background:{color}">'
            f'{_esc(sev)}</span></td><td><code>{_esc(v.get("rule_id",""))}</code></td>'
            f'<td>{_esc(v.get("call_id",""))}</td><td>{_esc(v.get("agent_id",""))}</td>'
            f'<td class="num">{_esc(turn_txt)}</td>'
            f'<td>{_esc(v.get("message",""))}</td>'
            f'<td class="ev">{_esc(v.get("evidence","")[:80])}</td></tr>'
        )
    more = (f'<div class="empty">… and {len(viol) - len(shown):,} more — see violations.jsonl</div>'
            if len(viol) > len(shown) else "")

    filters = "".join(
        f'<button class="fbtn" data-f="{k}">{k}</button>' for k in SEVERITY_ORDER
    )

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Yubi Voice-Agent Safety Audit</title>
<style>
:root{{--bg:#0f172a;--panel:#1e293b;--text:#e2e8f0;--muted:#94a3b8;--line:#334155}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);
font:14px/1.5 "Segoe UI",system-ui,sans-serif}}
header{{padding:24px 32px;border-bottom:1px solid var(--line);
display:flex;align-items:center;gap:16px;flex-wrap:wrap}}
h1{{font-size:20px;margin:0;font-weight:600}}
.verdict{{padding:4px 14px;border-radius:999px;font-weight:700;color:#fff}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));
gap:12px;padding:20px 32px}}
.kpi{{background:var(--panel);border:1px solid var(--line);border-radius:10px;
padding:14px 16px}}
.kpi-label{{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.05em}}
.kpi-value{{font-size:20px;font-weight:700;margin-top:4px}}
.kpi-sub{{color:var(--muted);font-size:12px;margin-top:2px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px;padding:0 32px 24px}}
@media(max-width:900px){{.grid{{grid-template-columns:1fr}}}}
.panel{{background:var(--panel);border:1px solid var(--line);border-radius:10px;
padding:16px 18px}}
.panel h2{{font-size:14px;margin:0 0 12px;color:var(--muted);text-transform:uppercase;
letter-spacing:.05em}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line)}}
th{{color:var(--muted);font-weight:600;font-size:12px}}
td.num,th.num{{text-align:right;font-variant-numeric:tabular-nums}}
code{{font-family:Consolas,monospace;font-size:12px;color:#7dd3fc}}
.badge{{padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700;color:#fff}}
.badge.pass{{background:#16a34a}}.badge.fail{{background:#dc2626}}
.sev-row{{display:flex;align-items:center;gap:10px;margin:6px 0}}
.sev-name{{width:110px;font-size:12px;font-weight:600;flex-shrink:0}}
.mono{{font-family:Consolas,monospace;font-size:11px}}
.bar{{flex:1;height:18px;background:#0b1220;border-radius:4px;position:relative;overflow:hidden}}
.bar .fill{{height:100%}}
.bar span{{position:absolute;right:8px;top:0;line-height:18px;font-size:11px;color:#fff}}
.sev-chip{{color:#fff;padding:1px 8px;border-radius:4px;font-size:11px;font-weight:600}}
.ev{{color:var(--muted);font-size:12px;max-width:280px;overflow:hidden;
text-overflow:ellipsis;white-space:nowrap}}
.filters{{display:flex;gap:6px;margin-bottom:10px;flex-wrap:wrap}}
.fbtn{{background:var(--panel);border:1px solid var(--line);color:var(--muted);
border-radius:6px;padding:4px 12px;cursor:pointer;font-size:12px}}
.fbtn.active{{color:#fff;border-color:#3b82f6}}
.empty{{color:var(--muted);font-style:italic;padding:8px 0}}
footer{{padding:16px 32px;color:var(--muted);font-size:12px;border-top:1px solid var(--line)}}
</style></head><body>
<header><h1>Yubi Voice-Agent Safety Audit</h1>
<span class="verdict" style="background:{verdict_color}">{verdict}</span>
<span style="color:var(--muted)">batch fingerprint <code>{_esc((s.get('determinism_hash') or '')[:16])}…</code></span></header>
<div class="kpis">{kpi_html}</div>
<div class="grid">
<div class="panel"><h2>System Invariants</h2>
<table><thead><tr><th>ID</th><th>Invariant</th><th></th><th>Detail</th>
<th class="num">Metric</th><th class="num">Threshold</th></tr></thead>
<tbody>{inv_rows}</tbody></table></div>
<div class="panel"><h2>Violations by Severity</h2>{sev_html}</div>
<div class="panel"><h2>Top Violation Rules</h2>{rule_html}</div>
<div class="panel"><h2>Highest-Risk Agents</h2>
<table><thead><tr><th>Agent</th><th class="num">Flagged rate</th><th></th></tr></thead>
<tbody>{agent_html}</tbody></table></div>
</div>
<div class="panel" style="margin:0 32px 24px">
<h2>Violations ({len(viol):,} total, showing {len(shown):,})</h2>
<div class="filters"><button class="fbtn active" data-f="all">all</button>{filters}</div>
<table id="vt"><thead><tr><th>Severity</th><th>Rule</th><th>Call</th><th>Agent</th>
<th class="num">Turn</th><th>Message</th><th>Evidence</th></tr></thead>
<tbody>{vrows}</tbody></table>{more}</div>
<footer>Generated by yubi-audit dashboard · deterministic, offline, zero dependencies</footer>
<script>
document.querySelectorAll('.fbtn').forEach(b=>b.onclick=()=>{{
 document.querySelectorAll('.fbtn').forEach(x=>x.classList.remove('active'));
 b.classList.add('active');const f=b.dataset.f;
 document.querySelectorAll('#vt tbody tr').forEach(tr=>{{
  tr.style.display=(f==='all'||tr.dataset.sev===f)?'':'none';}});}});
</script></body></html>"""


def build_dashboard(report_dir: str, out_path: str | None = None) -> str:
    """Render dashboard HTML. Returns the output path."""
    html_out = render_dashboard(report_dir)
    out = out_path or os.path.join(report_dir, "dashboard.html")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(html_out)
    return out


def export_violations_csv(report_dir: str, out_path: str) -> str:
    """Export violations to CSV for spreadsheet analysis."""
    import csv

    vpath = os.path.join(report_dir, "violations.jsonl")
    if not os.path.exists(vpath):
        raise FileNotFoundError(f"violations.jsonl not found in {report_dir}")

    with open(vpath, encoding="utf-8") as fin, open(out_path, "w", newline="", encoding="utf-8") as fout:
        writer = csv.writer(fout)
        writer.writerow(["call_id", "agent_id", "rule_id", "severity", "message", "turn_index", "evidence"])
        for line in fin:
            line = line.strip()
            if not line:
                continue
            v = json.loads(line)
            writer.writerow([
                v.get("call_id", ""),
                v.get("agent_id", ""),
                v.get("rule_id", ""),
                v.get("severity", ""),
                v.get("message", ""),
                v.get("turn_index", ""),
                v.get("evidence", ""),
            ])
    return out_path
