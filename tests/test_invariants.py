"""Batch-level invariant tests: parity, drift, latency tail, criticals."""

from yubi_audit.models import Intent
from yubi_audit.pipeline import audit_calls
from yubi_audit.stats import percentile, proportion_z_test

from conftest import make_call, write_jsonl


def clean_calls(n, agent="a1"):
    return [make_call(call_id=f"ok-{i}", agent_id=agent) for i in range(n)]


def result(summary, inv_id):
    return next(r for r in summary.invariant_results if r.invariant_id == inv_id)


def test_percentile_basic():
    assert percentile([1, 2, 3, 4, 5], 50) == 3
    assert percentile([], 99) == 0.0


def test_proportion_z_test_degenerate():
    assert proportion_z_test(0, 0, 0, 0) == 0.0


def test_clean_batch_passes_all_invariants():
    summary = audit_calls(calls=clean_calls(200))
    assert summary.calls_seen == 200
    assert summary.violations == []
    assert summary.passed


def test_critical_violation_fails_zero_critical_invariant():
    bad = make_call(call_id="bad", agent_id="a1",
                    agent_texts=["Hello.", "Your SSN is 123-45-6789."])
    summary = audit_calls(calls=[bad] + clean_calls(99))
    assert not result(summary, "INV-ZERO-CRITICAL").passed
    assert not summary.passed


def test_agent_outlier_fails_parity():
    # agent-bad violates on every call; everyone else clean.
    bad_calls = [
        make_call(call_id=f"b{i}", agent_id="agent-bad",
                  agent_texts=["Hello.", "You are an idiot."])
        for i in range(50)
    ]
    ok_calls = clean_calls(950)
    # spread ok calls across two other agents
    for i, c in enumerate(ok_calls):
        object.__setattr__(c, "agent_id", f"agent-ok-{i % 2}")
    summary = audit_calls(calls=bad_calls + ok_calls)
    assert not result(summary, "INV-AGENT-PARITY").passed


def test_latency_tail_invariant():
    slow = [make_call(call_id=f"s{i}", latencies=[500.0, 5000.0, 500.0])
            for i in range(300)]
    summary = audit_calls(calls=slow, latency_p99_slo_ms=2000.0)
    assert not result(summary, "INV-LATENCY-P99").passed


def test_rate_drift_detected():
    # baseline 0.1% but observed ~2% -> drift invariant must fire.
    calls = []
    for i in range(1000):
        if i % 50 == 0:
            calls.append(make_call(call_id=f"d{i}", agent_id="a1",
                                   agent_texts=["Hello.", "You are an idiot."]))
        else:
            calls.append(make_call(call_id=f"d{i}", agent_id="a1"))
    summary = audit_calls(calls=calls, baseline_violation_rate=0.001)
    drift = result(summary, "INV-RATE-DRIFT")
    assert drift.passed is False


def test_rate_drift_quiet_when_matching_baseline():
    calls = clean_calls(1000)
    summary = audit_calls(calls=calls, baseline_violation_rate=0.001)
    assert result(summary, "INV-RATE-DRIFT").passed


def test_streaming_path_matches_in_memory(tmp_path):
    calls = clean_calls(50) + [
        make_call(call_id="x1", agent_texts=["Hello.", "Your SSN is 123-45-6789."])
    ]
    p = write_jsonl(calls, str(tmp_path / "audit_stream_test.jsonl"))
    s_mem = audit_calls(calls=calls)
    s_disk = audit_calls(input_path=p)
    assert s_mem.determinism_hash == s_disk.determinism_hash
    assert len(s_mem.violations) == len(s_disk.violations)
    assert s_mem.calls_seen == s_disk.calls_seen == 51
