"""The check result type."""

import pytest

from sluice.checks import CheckResult, Severity

pytestmark = pytest.mark.unit


# @spec CORE-CHECKS-RESULT-001
def test_result_carries_passed_severity_and_metadata():
    r = CheckResult(passed=False, severity=Severity.WARN, metadata={"rows": 3, "note": "x"})
    assert r.passed is False and r.severity is Severity.WARN
    assert r.metadata == {"rows": 3, "note": "x"}


# @spec CORE-CHECKS-RESULT-001
def test_metadata_defaults_to_empty_and_severities_are_error_and_warn():
    assert CheckResult(passed=True, severity=Severity.ERROR).metadata == {}
    assert {s.value for s in Severity} == {"ERROR", "WARN"}
