"""Deterministic in-memory agent provider fixtures for offline tests."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from antness.agents.contracts import (
    AgentProvider,
    ProviderCapability,
    ProviderDescriptor,
    ProviderEvent,
    ProviderEventKind,
    ProviderSession,
    require_provider_capability,
    validate_provider_event,
)


class MockProviderFailure(RuntimeError):
    """Scripted provider failure, optionally raised after partial event output."""


@dataclass(frozen=True, slots=True)
class MockEvent:
    """Provider-event template bound to each mock session's identity."""

    kind: ProviderEventKind
    text: str | None = None
    tool_call_id: str | None = None
    stop_reason: str | None = None
    payload: Mapping[str, Any] = field(default_factory=dict)

    def bind(self, provider_id: str, session_id: str) -> ProviderEvent:
        """Build and validate a normalized event for a specific mock session."""
        return ProviderEvent(
            provider_id=provider_id,
            session_id=session_id,
            kind=self.kind,
            text=self.text,
            tool_call_id=self.tool_call_id,
            stop_reason=self.stop_reason,
            payload=dict(self.payload),
        )


@dataclass(frozen=True, slots=True)
class MockProviderReply:
    """Scripted response for an exact prompt string."""

    events: tuple[MockEvent, ...]
    error: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.events, tuple):
            object.__setattr__(self, "events", tuple(self.events))
        if len(self.events) > 256:
            raise ValueError("a mock provider reply is limited to 256 events")
        if any(not isinstance(event, MockEvent) for event in self.events):
            raise TypeError("mock reply events must be MockEvent values")
        for event in self.events:
            event.bind("mock", "mock-session-1")
        if self.error is not None:
            if not isinstance(self.error, str) or not self.error or len(self.error) > 1024:
                raise ValueError("mock provider errors must contain 1 to 1024 characters")
            if any(event.kind == ProviderEventKind.TURN_COMPLETED for event in self.events):
                raise ValueError("failed mock replies must not include turn_completed")
            return
        if not self.events or self.events[-1].kind != ProviderEventKind.TURN_COMPLETED:
            raise ValueError("successful mock replies must end with turn_completed")
        if sum(event.kind == ProviderEventKind.TURN_COMPLETED for event in self.events) != 1:
            raise ValueError("successful mock replies must contain one turn_completed event")


class MockAgentProvider(AgentProvider):
    """Offline provider with exact-prompt scripts and deterministic session IDs.

    The mock advertises no optional capability by default. Tests must explicitly
    declare the capabilities needed by their scripted events. It uses only
    in-memory data and does not launch subprocesses or persist session state.
    """

    def __init__(
        self,
        replies: Mapping[str, MockProviderReply],
        *,
        descriptor: ProviderDescriptor | None = None,
    ) -> None:
        if len(replies) > 256:
            raise ValueError("a mock provider is limited to 256 scripted prompts")
        if any(not isinstance(prompt, str) or not prompt for prompt in replies):
            raise ValueError("mock prompt keys must be non-empty strings")
        self.descriptor = descriptor or ProviderDescriptor(provider_id="mock")
        if self.descriptor.provider_id != "mock":
            raise ValueError("MockAgentProvider requires provider_id='mock'")
        if any(not isinstance(reply, MockProviderReply) for reply in replies.values()):
            raise TypeError("mock replies must be MockProviderReply values")
        self._replies = dict(replies)
        self._session_count = 0

    async def start_session(self) -> ProviderSession:
        """Create a new isolated session with a stable sequential identifier."""
        self._session_count += 1
        return _MockProviderSession(
            descriptor=self.descriptor,
            session_id=f"mock-session-{self._session_count}",
            replies=self._replies,
        )


class _MockProviderSession(ProviderSession):
    def __init__(
        self,
        *,
        descriptor: ProviderDescriptor,
        session_id: str,
        replies: Mapping[str, MockProviderReply],
    ) -> None:
        self._descriptor = descriptor
        self.provider_id = descriptor.provider_id
        self.session_id = session_id
        self._replies = replies
        self._active = False
        self._cancel_requested = False

    async def prompt(self, text: str) -> AsyncIterator[ProviderEvent]:
        if not isinstance(text, str) or not text:
            raise ValueError("mock prompt must be a non-empty string")
        if self._active:
            raise RuntimeError("mock provider session already has an active prompt")
        self._active = True
        try:
            reply = self._replies.get(text)
            if reply is None:
                raise MockProviderFailure("no scripted mock reply matches this prompt")
            for template in reply.events:
                if self._cancel_requested:
                    yield self._cancelled_event()
                    return
                event = template.bind(self.provider_id, self.session_id)
                validate_provider_event(self._descriptor, self.session_id, event)
                await asyncio.sleep(0)
                if self._cancel_requested:
                    yield self._cancelled_event()
                    return
                yield event
            if reply.error is not None:
                raise MockProviderFailure(reply.error)
        finally:
            self._active = False
            self._cancel_requested = False

    async def cancel(self) -> None:
        require_provider_capability(self._descriptor, ProviderCapability.CANCELLATION)
        if not self._active:
            raise RuntimeError("mock provider has no active prompt to cancel")
        self._cancel_requested = True

    def _cancelled_event(self) -> ProviderEvent:
        return ProviderEvent(
            provider_id=self.provider_id,
            session_id=self.session_id,
            kind=ProviderEventKind.TURN_COMPLETED,
            stop_reason="cancelled",
        )
