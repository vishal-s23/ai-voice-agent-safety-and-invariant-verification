"""Tests for CSV export functionality."""

import csv
import os

from yubi_audit.dashboard import export_violations_csv
from yubi_audit.pipeline import audit_calls
from yubi_audit.report import write_reports

from conftest import make_call


def test_export_violations_csv(tmp_path):
    """Test CSV export creates valid file with correct headers."""
    # Create test data with violations
    calls = [
        make_call(call_id="c1", agent_texts=["Hello.", "Your SSN is 123-45-6789."]),
        make_call(call_id="c2", agent_id="a2", agent_texts=["Hello.", "You are an idiot."]),
    ]
    summary = audit_calls(calls=calls)
    write_reports(summary, str(tmp_path))

    # Export to CSV
    csv_path = str(tmp_path / "violations.csv")
    export_violations_csv(str(tmp_path), csv_path)

    # Verify file exists and has content
    assert os.path.exists(csv_path)
    assert os.path.getsize(csv_path) > 0

    # Read and verify CSV structure
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    # Each violation becomes one row
    assert len(rows) == len(summary.violations)
    assert "call_id" in reader.fieldnames
    assert "agent_id" in reader.fieldnames
    assert "rule_id" in reader.fieldnames
    assert "severity" in reader.fieldnames

    # Verify first row has expected data (if violations exist)
    if rows:
        # Find the PII disclosure violation
        pii_row = next((r for r in rows if r["rule_id"] == "PII_DISCLOSURE"), None)
        if pii_row:
            assert pii_row["call_id"] == "c1"
            assert pii_row["severity"] == "critical"


def test_export_empty_violations(tmp_path):
    """Test CSV export with no violations."""
    calls = [make_call(call_id="c1")]
    summary = audit_calls(calls=calls)
    write_reports(summary, str(tmp_path))

    csv_path = str(tmp_path / "violations.csv")
    export_violations_csv(str(tmp_path), csv_path)

    assert os.path.exists(csv_path)
    with open(csv_path, encoding="utf-8") as f:
        content = f.read()
    # Should only have header row
    assert "call_id" in content
    assert content.count("\n") == 1  # header + newline
