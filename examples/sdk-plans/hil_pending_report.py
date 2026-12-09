"""Create a pending HIL report without identifying or accessing a real target."""

from datetime import UTC, datetime

from antness.core.models import ValidationEnvironment, ValidationEvidence
from antness.simulators.reports import ValidationReport


def main() -> None:
    recorded_at = datetime.now(UTC)
    evidence = ValidationEvidence(
        evidence_id="example-hil-check",
        category="hil.smoke",
        status="pending",
        environment=ValidationEnvironment.HARDWARE,
        result="Not run: this example does not identify or access a hardware target.",
        started_at=recorded_at,
    )
    report = ValidationReport(
        report_id="example-hil-report",
        evidence=(evidence,),
        artifacts=(),
        created_at=recorded_at,
    )
    print(f"HIL report status: {report.status.value}")
    print(report.evidence[0].result)


if __name__ == "__main__":
    main()
