from __future__ import annotations

from hashlib import sha256

import pytest
from pydantic import ValidationError

from antness.golden_logs import GoldenLogReference, compare_golden_log


def reference(output: str = "boot\nready\n") -> GoldenLogReference:
    return GoldenLogReference(
        reference_id="boot-sequence",
        version="1.2.0",
        expected_sha256=sha256(output.encode("utf-8")).hexdigest(),
        expected_output=output,
    )


def test_exact_comparison_matches_versioned_reference_and_returns_only_digests() -> None:
    expected = reference()

    result = compare_golden_log(expected, b"boot\nready\n")

    assert result.matched is True
    assert result.reference_id == "boot-sequence"
    assert result.reference_version == "1.2.0"
    assert result.expected_sha256 == result.actual_sha256 == expected.expected_sha256
    assert result.mismatch_lines == ()
    assert "ready" not in repr(result)


def test_meaningful_error_change_is_reported_without_normalization_or_output_retention() -> None:
    result = compare_golden_log(
        reference("boot\nERROR: flash verify failed\n"), b"boot\nERROR: timeout\n"
    )

    assert result.matched is False
    assert result.expected_sha256 != result.actual_sha256
    assert result.mismatch_count == 1
    assert result.mismatch_lines == (2,)
    assert "ERROR: timeout" not in repr(result)
    assert "ERROR: timeout" not in str(result.model_dump())


def test_line_endings_are_compared_exactly() -> None:
    result = compare_golden_log(reference("boot\r\nready\r\n"), b"boot\nready\n")

    assert result.matched is False
    assert result.mismatch_lines == (1, 2)


def test_leading_and_trailing_whitespace_are_part_of_the_reference() -> None:
    result = compare_golden_log(reference("  boot  \n"), b"boot\n")

    assert result.matched is False
    assert result.mismatch_lines == (1,)


def test_reference_rejects_a_digest_that_does_not_bind_its_output() -> None:
    secret_marker = "private-log-marker"
    with pytest.raises(ValidationError, match="digest does not match") as error:
        GoldenLogReference(
            reference_id="boot-sequence",
            version="1",
            expected_sha256="0" * 64,
            expected_output=secret_marker,
        )
    assert secret_marker not in str(error.value)


def test_reference_repr_does_not_include_log_contents() -> None:
    expected = reference("private-log-marker\n")

    assert "private-log-marker" not in repr(expected)


def test_reference_rejects_noncanonical_version_whitespace() -> None:
    output = "boot\n"
    with pytest.raises(ValidationError):
        GoldenLogReference(
            reference_id="boot-sequence",
            version=" v1 ",
            expected_sha256=sha256(output.encode("utf-8")).hexdigest(),
            expected_output=output,
        )


def test_actual_output_must_be_bounded_utf8_bytes() -> None:
    with pytest.raises(TypeError, match="must be bytes"):
        compare_golden_log(reference(), "boot\nready\n")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="maximum byte size"):
        compare_golden_log(reference(), b"x" * (1_048_576 + 1))
    with pytest.raises(ValueError, match="valid UTF-8"):
        compare_golden_log(reference(), b"\xff")


def test_actual_and_reference_line_counts_are_bounded() -> None:
    with pytest.raises(ValueError, match="maximum line count"):
        compare_golden_log(reference(), b"\n" * 100_000)
    with pytest.raises(ValidationError, match="maximum line count"):
        reference("\n" * 100_000)


def test_mismatch_line_report_is_bounded_and_marks_truncation() -> None:
    expected = "\n".join("expected" for _ in range(300))
    actual = "\n".join("actual" for _ in range(300)).encode("utf-8")

    result = compare_golden_log(reference(expected), actual)

    assert result.matched is False
    assert result.mismatch_count == 300
    assert len(result.mismatch_lines) == 256
    assert result.mismatch_lines_truncated is True
