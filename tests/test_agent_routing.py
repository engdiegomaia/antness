from __future__ import annotations

import pytest
from pydantic import ValidationError

from antness.agents.contracts import ProviderCapability, ProviderDescriptor
from antness.agents.routing import (
    AgentRole,
    AgentRoleCandidate,
    AgentRouter,
    AgentRoutingError,
    AgentRoutingTask,
)


def test_router_selects_highest_priority_role_with_compatible_provider() -> None:
    task = AgentRoutingTask(
        task_id="build-firmware",
        candidates=(
            AgentRoleCandidate(
                role=AgentRole.FIRMWARE_ENGINEER,
                priority=0,
                required_capabilities=(ProviderCapability.PERMISSION_EVENTS,),
            ),
            AgentRoleCandidate(
                role=AgentRole.EMBEDDED_QA_ENGINEER,
                priority=1,
                required_capabilities=(ProviderCapability.STREAMING_EVENTS,),
            ),
        ),
    )
    providers = (
        ProviderDescriptor(
            provider_id="reviewer",
            capabilities=(ProviderCapability.STREAMING_EVENTS,),
        ),
        ProviderDescriptor(
            provider_id="assistant",
            capabilities=(ProviderCapability.PERMISSION_EVENTS,),
        ),
    )

    route = AgentRouter.select_route(task, providers)

    assert route.task_id == "build-firmware"
    assert route.role == AgentRole.FIRMWARE_ENGINEER
    assert route.provider_id == "assistant"
    assert route.required_capabilities == (ProviderCapability.PERMISSION_EVENTS,)


def test_router_is_independent_of_provider_input_order_and_breaks_ties_stably() -> None:
    task = AgentRoutingTask(
        task_id="inspect-bsp",
        candidates=(
            AgentRoleCandidate(role=AgentRole.BSP_ENGINEER, priority=0),
        ),
    )
    first = ProviderDescriptor(provider_id="zeta")
    second = ProviderDescriptor(provider_id="alpha")

    forward = AgentRouter.select_route(task, (first, second))
    reverse = AgentRouter.select_route(task, (second, first))

    assert forward == reverse
    assert forward.provider_id == "alpha"


def test_router_uses_role_priority_then_role_name_for_equal_priorities() -> None:
    task = AgentRoutingTask(
        task_id="inspect-system",
        candidates=(
            AgentRoleCandidate(role=AgentRole.RELEASE_ENGINEER, priority=1),
            AgentRoleCandidate(role=AgentRole.BSP_ENGINEER, priority=1),
        ),
    )
    route = AgentRouter.select_route(task, (ProviderDescriptor(provider_id="provider"),))

    assert route.role == AgentRole.BSP_ENGINEER


def test_router_fails_closed_when_no_provider_advertises_required_capabilities() -> None:
    task = AgentRoutingTask(
        task_id="request-review",
        candidates=(
            AgentRoleCandidate(
                role=AgentRole.EMBEDDED_SECURITY_ENGINEER,
                priority=0,
                required_capabilities=(ProviderCapability.PERMISSION_EVENTS,),
            ),
        ),
    )

    with pytest.raises(AgentRoutingError, match="no compatible provider"):
        AgentRouter.select_route(
            task,
            (
                ProviderDescriptor(
                    provider_id="provider",
                    capabilities=(ProviderCapability.STREAMING_EVENTS,),
                ),
            ),
        )


def test_routing_contracts_reject_duplicate_roles_capabilities_and_providers() -> None:
    with pytest.raises(ValidationError, match="roles must be unique"):
        AgentRoutingTask(
            task_id="duplicate-role",
            candidates=(
                AgentRoleCandidate(role=AgentRole.FIRMWARE_ENGINEER, priority=0),
                AgentRoleCandidate(role=AgentRole.FIRMWARE_ENGINEER, priority=1),
            ),
        )

    with pytest.raises(ValidationError, match="capabilities must be unique"):
        AgentRoleCandidate(
            role=AgentRole.FIRMWARE_ENGINEER,
            priority=0,
            required_capabilities=(
                ProviderCapability.STREAMING_EVENTS,
                ProviderCapability.STREAMING_EVENTS,
            ),
        )

    task = AgentRoutingTask(
        task_id="duplicate-provider",
        candidates=(AgentRoleCandidate(role=AgentRole.FIRMWARE_ENGINEER, priority=0),),
    )
    provider = ProviderDescriptor(provider_id="same")
    with pytest.raises(AgentRoutingError, match="provider IDs must be unique"):
        AgentRouter.select_route(task, (provider, provider))


def test_routing_contracts_reject_unknown_roles_and_unbounded_provider_lists() -> None:
    with pytest.raises(ValidationError):
        AgentRoleCandidate.model_validate({"role": "generalist", "priority": 0})

    task = AgentRoutingTask(
        task_id="bounded-providers",
        candidates=(AgentRoleCandidate(role=AgentRole.FIRMWARE_ENGINEER, priority=0),),
    )
    providers = tuple(ProviderDescriptor(provider_id=f"provider-{index:02d}") for index in range(65))
    with pytest.raises(AgentRoutingError, match="limited to 64"):
        AgentRouter.select_route(task, providers)
