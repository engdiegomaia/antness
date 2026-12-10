"""Bounded parser for native Zephyr Twister JSON reports."""

from __future__ import annotations

import json
import os
import stat
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, cast

from pydantic import BeforeValidator, Field

from antness.core.models import ContractModel

_MAX_REPORT_BYTES = 16 * 1024 * 1024
_MAX_SUITES = 50_000
_MAX_CASES = 250_000
_MAX_IDENTIFIER_CHARS = 1024

TwisterNativeStatus = (
    Literal[
        "passed",
        "failed",
        "error",
        "skipped",
        "filtered",
        "not run",
        "blocked",
        "started",
    ]
    | None
)


class TwisterOutcome(StrEnum):
    """Antness summary category while retaining the exact native Twister status."""

    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    PENDING = "pending"


def _tuple_from_list(value: object) -> object:
    if isinstance(value, list | tuple):
        return tuple(value)
    return value


def _outcome(status: TwisterNativeStatus) -> TwisterOutcome:
    if status == "passed":
        return TwisterOutcome.PASSED
    if status in {"failed", "error", "blocked"}:
        return TwisterOutcome.FAILED
    if status in {"skipped", "filtered", "not run"}:
        return TwisterOutcome.SKIPPED
    return TwisterOutcome.PENDING


class TwisterCaseResult(ContractModel):
    """One Twister testcase result with its unmodified native status."""

    identifier: str = Field(min_length=1, max_length=_MAX_IDENTIFIER_CHARS)
    native_status: TwisterNativeStatus

    @property
    def outcome(self) -> TwisterOutcome:
        return _outcome(self.native_status)


class TwisterSuiteResult(ContractModel):
    """One scenario/platform/toolchain row from Twister's test matrix."""

    scenario: str = Field(min_length=1, max_length=_MAX_IDENTIFIER_CHARS)
    platform: str = Field(min_length=1, max_length=256)
    architecture: str = Field(min_length=1, max_length=128)
    toolchain: str | None = Field(default=None, max_length=256)
    native_status: TwisterNativeStatus
    testcases: Annotated[tuple[TwisterCaseResult, ...], BeforeValidator(_tuple_from_list)] = Field(
        default=(), max_length=_MAX_CASES
    )

    @property
    def outcome(self) -> TwisterOutcome:
        return _outcome(self.native_status)


class TwisterReport(ContractModel):
    """Selected, bounded data from a native ``twister.json`` report."""

    zephyr_version: str | None = Field(default=None, max_length=128)
    suites: Annotated[tuple[TwisterSuiteResult, ...], BeforeValidator(_tuple_from_list)] = Field(
        max_length=_MAX_SUITES
    )

    def count(self, outcome: TwisterOutcome) -> int:
        """Count suite rows in the matrix without collapsing toolchains or platforms."""
        return sum(suite.outcome is outcome for suite in self.suites)


class TwisterReportError(ValueError):
    """Twister report data is malformed, unsupported, or exceeds parser limits."""


class TwisterReportAdapter:
    """Parse Twister's report without invoking Twister, builds, or device operations."""

    @classmethod
    def parse_file(cls, path: Path) -> TwisterReport:
        """Read one explicitly selected report within the fixed byte limit."""
        if not isinstance(path, Path):
            raise TypeError("Twister report path must be an explicit pathlib.Path")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(path, flags)
            try:
                if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                    raise TwisterReportError("Twister report must be a regular file")
                with os.fdopen(descriptor, "rb") as source:
                    descriptor = -1
                    payload = source.read(_MAX_REPORT_BYTES + 1)
            finally:
                if descriptor >= 0:
                    os.close(descriptor)
        except TwisterReportError:
            raise
        except OSError as error:
            raise TwisterReportError("could not read the selected Twister report") from error
        if len(payload) > _MAX_REPORT_BYTES:
            raise TwisterReportError("Twister report exceeds the 16 MiB limit")
        return cls.parse_bytes(payload)

    @classmethod
    def parse_bytes(cls, payload: bytes) -> TwisterReport:
        """Parse Twister's native JSON, preserving matrix rows and native statuses."""
        if not isinstance(payload, bytes):
            raise TypeError("Twister report payload must be bytes")
        if len(payload) > _MAX_REPORT_BYTES:
            raise TwisterReportError("Twister report exceeds the 16 MiB limit")
        try:
            document = json.loads(
                payload.decode("utf-8"),
                object_pairs_hook=_unique_object,
                parse_constant=_reject_constant,
            )
            return _parse_document(document)
        except TwisterReportError:
            raise
        except (
            UnicodeDecodeError,
            json.JSONDecodeError,
            RecursionError,
            TypeError,
            ValueError,
        ) as error:
            raise TwisterReportError(
                "Twister report is invalid or contains unsupported data"
            ) from error


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise TwisterReportError("Twister report contains a duplicate JSON object key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise TwisterReportError(f"Twister report contains invalid JSON constant {value!r}")


def _status(value: object, *, location: str) -> TwisterNativeStatus:
    allowed = {"passed", "failed", "error", "skipped", "filtered", "not run", "blocked", "started"}
    if value is None or (isinstance(value, str) and value in allowed):
        return cast(TwisterNativeStatus, value)
    raise TwisterReportError(f"Twister report has an unsupported native status at {location}")


def _parse_document(document: object) -> TwisterReport:
    if not isinstance(document, dict):
        raise TwisterReportError("Twister report root must be a JSON object")
    suites_raw = document.get("testsuites")
    if not isinstance(suites_raw, list) or len(suites_raw) > _MAX_SUITES:
        raise TwisterReportError("Twister report testsuites must be a bounded JSON array")
    environment = document.get("environment", {})
    if not isinstance(environment, dict):
        raise TwisterReportError("Twister report environment must be a JSON object")
    version = environment.get("zephyr_version")
    if version is not None and not isinstance(version, str):
        raise TwisterReportError("Twister report Zephyr version must be a string or null")

    suites: list[TwisterSuiteResult] = []
    matrix_keys: set[tuple[str, str, str | None]] = set()
    total_cases = 0
    for index, raw_suite in enumerate(suites_raw):
        if not isinstance(raw_suite, dict):
            raise TwisterReportError(f"Twister suite {index} must be a JSON object")
        scenario = raw_suite.get("name")
        platform = raw_suite.get("platform")
        architecture = raw_suite.get("arch")
        toolchain = raw_suite.get("toolchain")
        if not isinstance(scenario, str) or not isinstance(platform, str):
            raise TwisterReportError(
                f"Twister suite {index} lacks its scenario or platform identity"
            )
        if not isinstance(architecture, str):
            raise TwisterReportError(f"Twister suite {index} lacks its architecture")
        if toolchain is not None and not isinstance(toolchain, str):
            raise TwisterReportError(f"Twister suite {index} has an invalid toolchain identity")
        matrix_key = (scenario, platform, toolchain)
        if matrix_key in matrix_keys:
            raise TwisterReportError(
                "Twister report contains a duplicate scenario/platform/toolchain row"
            )
        matrix_keys.add(matrix_key)

        cases_raw = raw_suite.get("testcases", [])
        if not isinstance(cases_raw, list):
            raise TwisterReportError(f"Twister suite {index} testcases must be a JSON array")
        total_cases += len(cases_raw)
        if total_cases > _MAX_CASES:
            raise TwisterReportError("Twister report exceeds the testcase count limit")
        cases: list[TwisterCaseResult] = []
        case_ids: set[str] = set()
        for case_index, raw_case in enumerate(cases_raw):
            if not isinstance(raw_case, dict):
                raise TwisterReportError(
                    f"Twister testcase {index}:{case_index} must be a JSON object"
                )
            identifier = raw_case.get("identifier")
            if not isinstance(identifier, str) or identifier in case_ids:
                raise TwisterReportError(
                    f"Twister suite {index} has a missing or duplicate testcase identifier"
                )
            case_ids.add(identifier)
            cases.append(
                TwisterCaseResult(
                    identifier=identifier,
                    native_status=_status(raw_case.get("status"), location=f"{index}:{case_index}"),
                )
            )
        suites.append(
            TwisterSuiteResult(
                scenario=scenario,
                platform=platform,
                architecture=architecture,
                toolchain=toolchain,
                native_status=_status(raw_suite.get("status"), location=str(index)),
                testcases=tuple(cases),
            )
        )
    try:
        return TwisterReport(zephyr_version=version, suites=tuple(suites))
    except ValueError as error:
        raise TwisterReportError("Twister report exceeds a contract field limit") from error
