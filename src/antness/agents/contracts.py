"""Normalized, provider-neutral contracts for optional agent adapters.

These contracts describe adapter interfaces only. They do not launch providers,
grant operation authority, or turn an agent response into execution evidence.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from enum import StrEnum
from typing import Any, Protocol

from pydantic import Field, model_validator

from antness.core.models import ContractModel, FrozenDict

_MAX_PROVIDER_PAYLOAD_BYTES = 65_536


class ProviderCapability(StrEnum):
    """Normalized optional behaviors an adapter may explicitly advertise."""

    STREAMING_EVENTS = "streaming_events"
    CANCELLATION = "cancellation"
    PERMISSION_EVENTS = "permission_events"


class ProviderEventKind(StrEnum):
    """Provider-neutral event categories; none represents operation evidence."""

    TEXT_DELTA = "text_delta"
    TOOL_ACTIVITY = "tool_activity"
    PERMISSION_REQUEST = "permission_request"
    NOTICE = "notice"
    TURN_COMPLETED = "turn_completed"


class ProviderCapabilityError(ValueError):
    """An adapter operation or event requires an unadvertised capability."""


class ProviderDescriptor(ContractModel):
    """Provider identity and explicit normalized capabilities.

    Provider names and versions are descriptive metadata only and must not be
    used for security decisions.
    """

    provider_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_.-]*$")
    provider_version: str | None = Field(default=None, min_length=1, max_length=128)
    capabilities: tuple[ProviderCapability, ...] = ()

    @model_validator(mode="after")
    def validate_unique_capabilities(self) -> ProviderDescriptor:
        if len(self.capabilities) != len(set(self.capabilities)):
            raise ValueError("provider capabilities must be unique")
        return self


class ProviderEvent(ContractModel):
    """Bounded untrusted event from one provider session."""

    provider_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_.-]*$")
    session_id: str = Field(min_length=1, max_length=256)
    kind: ProviderEventKind
    text: str | None = Field(default=None, max_length=65_536)
    tool_call_id: str | None = Field(default=None, min_length=1, max_length=256)
    stop_reason: str | None = Field(default=None, min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=FrozenDict)

    @model_validator(mode="after")
    def validate_event_shape(self) -> ProviderEvent:
        if self.kind == ProviderEventKind.TEXT_DELTA and self.text is None:
            raise ValueError("text_delta events require text")
        if (
            self.kind in {ProviderEventKind.TOOL_ACTIVITY, ProviderEventKind.PERMISSION_REQUEST}
            and self.tool_call_id is None
        ):
            raise ValueError(f"{self.kind.value} events require tool_call_id")
        if self.kind == ProviderEventKind.TURN_COMPLETED:
            if self.stop_reason is None:
                raise ValueError("turn_completed events require stop_reason")
        elif self.stop_reason is not None:
            raise ValueError("stop_reason is only valid for turn_completed events")
        try:
            size = len(
                json.dumps(
                    self.payload,
                    ensure_ascii=False,
                    allow_nan=False,
                    separators=(",", ":"),
                ).encode("utf-8")
            )
        except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as error:
            raise ValueError("provider event payload must be finite JSON data") from error
        if size > _MAX_PROVIDER_PAYLOAD_BYTES:
            raise ValueError("provider event payload exceeds the 64 KiB limit")
        return self


class ProviderSession(Protocol):
    """One multi-turn conversation with an agent provider."""

    provider_id: str
    session_id: str

    def prompt(self, text: str) -> AsyncIterator[ProviderEvent]:
        """Stream normalized events for one prompt turn."""
        ...

    async def cancel(self) -> None:
        """Request cancellation; return does not prove underlying work stopped."""
        ...


class AgentProvider(Protocol):
    """Structural interface implemented by optional provider adapters."""

    descriptor: ProviderDescriptor

    async def start_session(self) -> ProviderSession:
        """Create one provider session using adapter-owned configuration."""
        ...


def require_provider_capability(
    descriptor: ProviderDescriptor, capability: ProviderCapability
) -> None:
    """Fail before an adapter action when the provider did not advertise support."""
    if capability not in descriptor.capabilities:
        raise ProviderCapabilityError(
            f"provider {descriptor.provider_id!r} does not advertise {capability.value}"
        )


def validate_provider_event(
    descriptor: ProviderDescriptor, session_id: str, event: ProviderEvent
) -> None:
    """Check normalized event identity and capability claims before dispatch."""
    if event.provider_id != descriptor.provider_id:
        raise ValueError("provider event identity does not match its adapter")
    if event.session_id != session_id:
        raise ValueError("provider event session identity does not match the active session")
    if event.kind != ProviderEventKind.TURN_COMPLETED:
        require_provider_capability(descriptor, ProviderCapability.STREAMING_EVENTS)
    if event.kind == ProviderEventKind.PERMISSION_REQUEST:
        require_provider_capability(descriptor, ProviderCapability.PERMISSION_EVENTS)
