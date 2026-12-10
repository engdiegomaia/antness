from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
from pydantic import ValidationError

from antness.agents.contracts import (
    AgentProvider,
    ProviderCapability,
    ProviderCapabilityError,
    ProviderDescriptor,
    ProviderEvent,
    ProviderEventKind,
    ProviderSession,
    require_provider_capability,
    validate_provider_event,
)


def descriptor(*capabilities: ProviderCapability) -> ProviderDescriptor:
    return ProviderDescriptor(provider_id="fixture", capabilities=capabilities)


def event(
    kind: ProviderEventKind,
    *,
    provider_id: str = "fixture",
    session_id: str = "session-1",
    **fields: Any,
) -> ProviderEvent:
    return ProviderEvent(
        provider_id=provider_id,
        session_id=session_id,
        kind=kind,
        **fields,
    )


def test_provider_descriptor_is_strict_and_capability_list_is_unique() -> None:
    streaming = ProviderCapability.STREAMING_EVENTS
    with pytest.raises(ValidationError, match="must be unique"):
        ProviderDescriptor(provider_id="fixture", capabilities=(streaming, streaming))
    with pytest.raises(ValidationError):
        ProviderDescriptor.model_validate({"provider_id": "fixture", "surprise": True})
    with pytest.raises(ValidationError):
        ProviderDescriptor(provider_id="Codex")


def test_provider_events_validate_kind_fields_and_bound_json_payload() -> None:
    with pytest.raises(ValidationError, match="require text"):
        event(ProviderEventKind.TEXT_DELTA)
    with pytest.raises(ValidationError, match="require tool_call_id"):
        event(ProviderEventKind.PERMISSION_REQUEST)
    with pytest.raises(ValidationError, match="require stop_reason"):
        event(ProviderEventKind.TURN_COMPLETED)
    with pytest.raises(ValidationError, match="64 KiB"):
        event(ProviderEventKind.NOTICE, payload={"data": "x" * 65_537})
    with pytest.raises(ValidationError, match="finite JSON"):
        event(ProviderEventKind.NOTICE, payload={"not_json": object()})


def test_provider_event_identity_and_capabilities_are_checked() -> None:
    text_delta = event(ProviderEventKind.TEXT_DELTA, text="hello")
    with pytest.raises(ProviderCapabilityError, match="streaming_events"):
        validate_provider_event(descriptor(), "session-1", text_delta)

    capable = descriptor(ProviderCapability.STREAMING_EVENTS)
    with pytest.raises(ValueError, match="adapter"):
        validate_provider_event(
            capable,
            "session-1",
            event(ProviderEventKind.TEXT_DELTA, provider_id="other", text="hello"),
        )
    with pytest.raises(ValueError, match="active session"):
        validate_provider_event(
            capable,
            "session-2",
            text_delta,
        )

    permission = event(
        ProviderEventKind.PERMISSION_REQUEST,
        tool_call_id="call-1",
        payload={"toolCall": {"kind": "execute"}},
    )
    with pytest.raises(ProviderCapabilityError, match="permission_events"):
        validate_provider_event(capable, "session-1", permission)
    validate_provider_event(
        descriptor(
            ProviderCapability.STREAMING_EVENTS,
            ProviderCapability.PERMISSION_EVENTS,
        ),
        "session-1",
        permission,
    )


def test_completion_event_does_not_require_unadvertised_streaming() -> None:
    completion = event(ProviderEventKind.TURN_COMPLETED, stop_reason="end_turn")
    validate_provider_event(descriptor(), "session-1", completion)
    assert completion.kind == ProviderEventKind.TURN_COMPLETED


def test_provider_protocols_allow_structural_adapters() -> None:
    class FixtureSession:
        provider_id = "fixture"
        session_id = "session-1"

        async def prompt(self, text: str) -> AsyncIterator[ProviderEvent]:
            yield event(ProviderEventKind.TEXT_DELTA, text=text)
            yield event(ProviderEventKind.TURN_COMPLETED, stop_reason="end_turn")

        async def cancel(self) -> None:
            return None

    class FixtureProvider:
        descriptor = descriptor(ProviderCapability.STREAMING_EVENTS)

        async def start_session(self) -> ProviderSession:
            return FixtureSession()

    async def scenario() -> list[ProviderEvent]:
        provider: AgentProvider = FixtureProvider()
        session = await provider.start_session()
        events = [item async for item in session.prompt("hello")]
        await session.cancel()
        return events

    result = asyncio.run(scenario())
    assert [item.kind for item in result] == [
        ProviderEventKind.TEXT_DELTA,
        ProviderEventKind.TURN_COMPLETED,
    ]


def test_missing_provider_capability_fails_before_action() -> None:
    with pytest.raises(ProviderCapabilityError, match="cancellation"):
        require_provider_capability(descriptor(), ProviderCapability.CANCELLATION)
