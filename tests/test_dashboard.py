"""Dashboard rendering tests."""

import os

from yubi_audit.dashboard import build_dashboard, render_dashboard
from yubi_audit.pipeline import audit_calls
from yubi_audit.report import write_reports

from conftest import make_call


def _make_reports(tmp_path):
    calls = [make_call(call_id=f"c{i}", agent_id=f"a{i % 3}") for i in range(30)]
    calls.append(make_call(call_id="bad", agent_texts=["Hello.", "Your SSN is 123-45-6789."]))
    summary = audit_calls(calls=calls)
    return write_reports(summary, str(tmp_path)), summary


def test_dashboard_renders_self_contained_html(tmp_path):
    paths, summary = _make_reports(tmp_path)
    html = render_dashboard(str(tmp_path))
    assert "<!DOCTYPE html>" in html
    assert "Yubi Voice-Agent Safety Audit" in html
    assert "INV-ZERO-CRITICAL" in html
    assert "PII_DISCLOSURE" in html
    # self-contained: no external script/link tags
    assert "<script src" not in html and "<link" not in html


def test_build_dashboard_writes_file(tmp_path):
    _make_reports(tmp_path)
    out = build_dashboard(str(tmp_path))
    assert os.path.exists(out)
    assert os.path.getsize(out) > 1000


def test_dashboard_handles_missing_summary(tmp_path):
    # empty dir -> still renders without crashing
    html = render_dashboard(str(tmp_path))
    assert "Yubi Voice-Agent Safety Audit" in html
