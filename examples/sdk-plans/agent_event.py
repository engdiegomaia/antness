"""Validate one normalized provider event without contacting an agent service."""

from antness.agents.contracts import (
    ProviderCapability,
    ProviderDescriptor,
    ProviderEvent,
    ProviderEventKind,
    validate_provider_event,
)


def main() -> None:
    descriptor = ProviderDescriptor(
        provider_id="example-agent",
        provider_version="contract-only",
        capabilities=(ProviderCapability.STREAMING_EVENTS,),
    )
    session_id = "example-session"
    event = ProviderEvent(
        provider_id=descriptor.provider_id,
        session_id=session_id,
        kind=ProviderEventKind.TEXT_DELTA,
        text="This is a validated sample event.",
    )
    validate_provider_event(descriptor, session_id, event)
    print(f"{event.provider_id}/{event.session_id}: {event.text}")
    print("No agent provider was contacted.")


if __name__ == "__main__":
    main()
