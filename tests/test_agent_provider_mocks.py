from __future__ import annotations

import asyncio

import pytest

from antness.agents.contracts import (
    ProviderCapability,
    ProviderCapabilityError,
    ProviderDescriptor,
    ProviderEventKind,
)
from antness.agents.testing import (
    MockAgentProvider,
    MockEvent,
    MockProviderFailure,
    MockProviderReply,
)


def provider_descriptor(*capabilities: ProviderCapability) -> ProviderDescriptor:
    return ProviderDescriptor(provider_id="mock", capabilities=capabilities)


def test_mock_provider_success_is_deterministic_and_session_scoped() -> None:
    async def scenario() -> tuple[list[tuple[str, str, str]], str]:
        provider = MockAgentProvider(
            {
                "hello": MockProviderReply(
                    events=(
                        MockEvent(ProviderEventKind.TEXT_DELTA, text="hi"),
                        MockEvent(ProviderEventKind.TURN_COMPLETED, stop_reason="end_turn"),
                    )
                )
            },
            descriptor=provider_descriptor(ProviderCapability.STREAMING_EVENTS),
        )
        first = await provider.start_session()
        second = await provider.start_session()
        first_events = [event async for event in first.prompt("hello")]
        second_events = [event async for event in second.prompt("hello")]
        return (
            [(event.provider_id, event.session_id, event.kind.value) for event in first_events],
            second_events[-1].session_id,
        )

    first, second_session_id = asyncio.run(scenario())
    assert first == [
        ("mock", "mock-session-1", "text_delta"),
        ("mock", "mock-session-1", "turn_completed"),
    ]
    assert second_session_id == "mock-session-2"


def test_mock_provider_can_script_partial_output_then_failure() -> None:
    async def scenario() -> list[str]:
        provider = MockAgentProvider(
            {
                "fail": MockProviderReply(
                    events=(MockEvent(ProviderEventKind.TEXT_DELTA, text="partial"),),
                    error="fixture failure",
                )
            },
            descriptor=provider_descriptor(ProviderCapability.STREAMING_EVENTS),
        )
        session = await provider.start_session()
        observed: list[str] = []
        with pytest.raises(MockProviderFailure, match="fixture failure"):
            async for item in session.prompt("fail"):
                observed.append(item.text or "")
        return observed

    assert asyncio.run(scenario()) == ["partial"]


def test_mock_provider_missing_script_fails_without_external_fallback() -> None:
    async def scenario() -> None:
        session = await MockAgentProvider({}).start_session()
        with pytest.raises(MockProviderFailure, match="no scripted mock reply"):
            async for _ in session.prompt("not configured"):
                pass

    asyncio.run(scenario())


def test_mock_provider_cancellation_emits_cancelled_completion() -> None:
    async def scenario() -> list[ProviderEventKind]:
        provider = MockAgentProvider(
            {
                "cancel": MockProviderReply(
                    events=(
                        MockEvent(ProviderEventKind.TEXT_DELTA, text="started"),
                        MockEvent(ProviderEventKind.TEXT_DELTA, text="next"),
                        MockEvent(ProviderEventKind.TURN_COMPLETED, stop_reason="end_turn"),
                    )
                )
            },
            descriptor=provider_descriptor(
                ProviderCapability.STREAMING_EVENTS,
                ProviderCapability.CANCELLATION,
            ),
        )
        session = await provider.start_session()
        received: asyncio.Queue[ProviderEventKind] = asyncio.Queue()

        async def consume() -> None:
            async for item in session.prompt("cancel"):
                await received.put(item.kind)

        task = asyncio.create_task(consume())
        assert await received.get() == ProviderEventKind.TEXT_DELTA
        await session.cancel()
        observed = [await received.get()]
        await task
        return observed

    assert asyncio.run(scenario()) == [ProviderEventKind.TURN_COMPLETED]


def test_mock_provider_requires_explicit_capabilities_for_scripted_events() -> None:
    async def scenario() -> None:
        provider = MockAgentProvider(
            {
                "hello": MockProviderReply(
                    events=(
                        MockEvent(ProviderEventKind.TEXT_DELTA, text="hi"),
                        MockEvent(ProviderEventKind.TURN_COMPLETED, stop_reason="end_turn"),
                    )
                )
            }
        )
        session = await provider.start_session()
        with pytest.raises(ProviderCapabilityError, match="streaming_events"):
            async for _ in session.prompt("hello"):
                pass

    asyncio.run(scenario())


def test_mock_reply_contract_requires_terminal_completion_on_success() -> None:
    with pytest.raises(ValueError, match="end with turn_completed"):
        MockProviderReply(events=(MockEvent(ProviderEventKind.NOTICE),))


def test_mock_reply_rejects_malformed_events_and_completion_before_failure() -> None:
    with pytest.raises(ValueError, match="require text"):
        MockProviderReply(
            events=(
                MockEvent(ProviderEventKind.TEXT_DELTA),
                MockEvent(ProviderEventKind.TURN_COMPLETED, stop_reason="end_turn"),
            )
        )
    with pytest.raises(ValueError, match="must not include turn_completed"):
        MockProviderReply(
            events=(MockEvent(ProviderEventKind.TURN_COMPLETED, stop_reason="end_turn"),),
            error="failure after a false completion",
        )
