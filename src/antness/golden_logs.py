"""Versioned, bounded exact comparison for simulator and test reference logs."""

from __future__ import annotations

from hashlib import sha256
from typing import Annotated, Self

from pydantic import ConfigDict, Field, model_validator

from antness.core.models import ContractModel

_IDENTIFIER = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
_VERSION = r"^[A-Za-z0-9][A-Za-z0-9.+_-]{0,63}$"
_SHA256 = r"^[a-f0-9]{64}$"
_MAX_LOG_BYTES = 1_048_576
_MAX_LOG_LINES = 100_000
_MAX_REPORTED_MISMATCH_LINES = 256

LogIdentifier = Annotated[str, Field(min_length=1, max_length=128, pattern=_IDENTIFIER)]
LogVersion = Annotated[str, Field(min_length=1, max_length=64, pattern=_VERSION)]
Sha256Digest = Annotated[str, Field(pattern=_SHA256)]
MismatchLine = Annotated[int, Field(ge=1, le=_MAX_LOG_LINES)]


class GoldenLogReference(ContractModel):
    """Immutable reference output bound to its exact UTF-8 content digest."""

    model_config = ConfigDict(str_strip_whitespace=False, hide_input_in_errors=True)

    reference_id: LogIdentifier
    version: LogVersion
    expected_sha256: Sha256Digest
    expected_output: str = Field(max_length=_MAX_LOG_BYTES, repr=False)

    @model_validator(mode="after")
    def validate_reference_content(self) -> Self:
        try:
            content = self.expected_output.encode("utf-8")
        except UnicodeEncodeError as error:
            raise ValueError("golden log reference must be valid UTF-8") from error
        if len(content) > _MAX_LOG_BYTES:
            raise ValueError("golden log reference exceeds the maximum byte size")
        if content.count(b"\n") + 1 > _MAX_LOG_LINES:
            raise ValueError("golden log reference exceeds the maximum line count")
        if sha256(content).hexdigest() != self.expected_sha256:
            raise ValueError("golden log reference digest does not match its output")
        return self


class GoldenLogComparison(ContractModel):
    """Digest-only result of an exact comparison; no log contents are retained."""

    reference_id: LogIdentifier
    reference_version: LogVersion
    expected_sha256: Sha256Digest
    actual_sha256: Sha256Digest
    matched: bool
    mismatch_count: int = Field(ge=0, le=_MAX_LOG_LINES)
    mismatch_lines: Annotated[
        tuple[MismatchLine, ...],
        Field(max_length=_MAX_REPORTED_MISMATCH_LINES),
    ]
    mismatch_lines_truncated: bool

    @model_validator(mode="after")
    def validate_comparison_result(self) -> Self:
        if self.matched != (self.expected_sha256 == self.actual_sha256):
            raise ValueError("golden log match state must agree with content digests")
        if self.matched and (
            self.mismatch_count or self.mismatch_lines or self.mismatch_lines_truncated
        ):
            raise ValueError("matching golden logs cannot contain line mismatches")
        if not self.matched and not self.mismatch_count:
            raise ValueError("mismatching golden logs must report at least one mismatch")
        if self.mismatch_count < len(self.mismatch_lines):
            raise ValueError("golden log mismatch count is smaller than its reported lines")
        if self.mismatch_lines_truncated != (self.mismatch_count > len(self.mismatch_lines)):
            raise ValueError("golden log mismatch truncation flag is inconsistent")
        if tuple(sorted(set(self.mismatch_lines))) != self.mismatch_lines:
            raise ValueError("golden log mismatch line numbers must be unique and increasing")
        return self


def compare_golden_log(reference: GoldenLogReference, actual_output: bytes) -> GoldenLogComparison:
    """Compare exact UTF-8 bytes without trimming, line-ending, or error normalization."""
    if not isinstance(reference, GoldenLogReference):
        raise TypeError("golden log comparison requires a GoldenLogReference")
    if not isinstance(actual_output, bytes):
        raise TypeError("actual golden log output must be bytes")
    if len(actual_output) > _MAX_LOG_BYTES:
        raise ValueError("actual golden log exceeds the maximum byte size")
    try:
        actual_output.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise ValueError("actual golden log must be valid UTF-8") from error
    if actual_output.count(b"\n") + 1 > _MAX_LOG_LINES:
        raise ValueError("actual golden log exceeds the maximum line count")

    expected_output = reference.expected_output.encode("utf-8")
    actual_digest = sha256(actual_output).hexdigest()
    if expected_output == actual_output:
        return GoldenLogComparison(
            reference_id=reference.reference_id,
            reference_version=reference.version,
            expected_sha256=reference.expected_sha256,
            actual_sha256=actual_digest,
            matched=True,
            mismatch_count=0,
            mismatch_lines=(),
            mismatch_lines_truncated=False,
        )

    expected_lines = expected_output.split(b"\n")
    actual_lines = actual_output.split(b"\n")
    mismatch_lines = tuple(
        index + 1
        for index in range(max(len(expected_lines), len(actual_lines)))
        if index >= len(expected_lines)
        or index >= len(actual_lines)
        or expected_lines[index] != actual_lines[index]
    )
    return GoldenLogComparison(
        reference_id=reference.reference_id,
        reference_version=reference.version,
        expected_sha256=reference.expected_sha256,
        actual_sha256=actual_digest,
        matched=False,
        mismatch_count=len(mismatch_lines),
        mismatch_lines=mismatch_lines[:_MAX_REPORTED_MISMATCH_LINES],
        mismatch_lines_truncated=len(mismatch_lines) > _MAX_REPORTED_MISMATCH_LINES,
    )
