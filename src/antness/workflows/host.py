"""Internal input validation shared by plan-only host engineering workflows."""

from __future__ import annotations

from collections.abc import Mapping
from typing import ClassVar, Self

from pydantic import model_validator

from antness.workflows.contracts import WorkflowContractError, WorkflowDefinition

_MAX_HOST_COMMAND_BYTES = 4096
_MAX_HOST_COMMAND_TIMEOUT_SECONDS = 86_400


class _HostCommandWorkflowDefinition(WorkflowDefinition):
    """Keep track, command, and timeout constraints with a specialized workflow type."""

    expected_track: ClassVar[str] = ""
    track_error: ClassVar[str] = "engineering workflows require a supported track"

    @model_validator(mode="after")
    def validate_host_command_declarations(self) -> Self:
        """Ensure serialized specialized workflows retain their input invariants."""
        declarations = {item.name: item for item in self.inputs}
        required_declarations = {
            "track": ("string", len(self.expected_track.encode("utf-8")), 8),
            "command": ("string", 1, _MAX_HOST_COMMAND_BYTES),
            "timeout": ("integer", 1, 8),
        }
        for name, (value_type, minimum_bytes, maximum_bytes) in required_declarations.items():
            declaration = declarations.get(name)
            if (
                declaration is None
                or not declaration.required
                or declaration.value_type != value_type
                or not minimum_bytes <= declaration.max_bytes <= maximum_bytes
            ):
                raise ValueError(
                    f"host command workflow requires a bounded required {value_type} input {name!r}"
                )
        return self

    def validate_inputs(self, values: Mapping[str, object]) -> dict[str, object]:
        """Validate shared input contracts and the selected platform track."""
        copied = super().validate_inputs(values)
        if copied["track"] != self.expected_track:
            raise WorkflowContractError(self.track_error)
        command = copied["command"]
        if not isinstance(command, str) or not command.strip():
            raise WorkflowContractError("engineering workflow command must not be blank")
        timeout = copied["timeout"]
        if type(timeout) is not int or not 1 <= timeout <= _MAX_HOST_COMMAND_TIMEOUT_SECONDS:
            raise WorkflowContractError(
                "engineering workflow timeout must be between "
                f"1 and {_MAX_HOST_COMMAND_TIMEOUT_SECONDS} seconds"
            )
        return copied
