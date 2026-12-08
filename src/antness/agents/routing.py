"""Deterministic role/provider selection without invoking providers."""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum

from pydantic import Field, model_validator

from antness.agents.contracts import ProviderCapability, ProviderDescriptor
from antness.core.models import ContractModel

_MAX_PROVIDER_CANDIDATES = 64
_MAX_ROLE_CANDIDATES = 16


class AgentRole(StrEnum):
    """Engineering roles available to an Antness agent task."""

    FIRMWARE_ENGINEER = "firmware-engineer"
    BSP_ENGINEER = "bsp-engineer"
    HARDWARE_BRINGUP_ENGINEER = "hardware-bringup-engineer"
    EDGE_AI_ENGINEER = "edge-ai-engineer"
    EMBEDDED_SECURITY_ENGINEER = "embedded-security-engineer"
    EMBEDDED_QA_ENGINEER = "embedded-qa-engineer"
    RELEASE_ENGINEER = "release-engineer"


class AgentRoleCandidate(ContractModel):
    """One explicit role option and its provider protocol requirements."""

    role: AgentRole
    priority: int = Field(ge=0, le=1000)
    required_capabilities: tuple[ProviderCapability, ...] = Field(default=(), max_length=3)

    @model_validator(mode="after")
    def validate_unique_capabilities(self) -> AgentRoleCandidate:
        if len(self.required_capabilities) != len(set(self.required_capabilities)):
            raise ValueError("required capabilities must be unique")
        return self


class AgentRoutingTask(ContractModel):
    """Bounded task identity and explicit, ordered role candidates."""

    task_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
    candidates: tuple[AgentRoleCandidate, ...] = Field(min_length=1, max_length=_MAX_ROLE_CANDIDATES)

    @model_validator(mode="after")
    def validate_unique_roles(self) -> AgentRoutingTask:
        roles = [candidate.role for candidate in self.candidates]
        if len(roles) != len(set(roles)):
            raise ValueError("roles must be unique")
        return self


class AgentRoute(ContractModel):
    """Immutable result of selecting a role and compatible provider."""

    task_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
    role: AgentRole
    provider_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_.-]*$")
    required_capabilities: tuple[ProviderCapability, ...] = Field(max_length=3)
    provider_capabilities: tuple[ProviderCapability, ...] = Field(max_length=3)


class AgentRoutingError(ValueError):
    """Routing inputs are ambiguous, unbounded, or have no compatible route."""


class AgentRouter:
    """Select the first task-prioritized role with a compatible provider.

    Routing is a pure decision over declarations. It does not start sessions,
    contact providers, grant operation authority, or perform agent work.
    """

    @staticmethod
    def select_route(
        task: AgentRoutingTask,
        providers: Sequence[ProviderDescriptor],
    ) -> AgentRoute:
        """Return a deterministic compatible route or raise ``AgentRoutingError``."""
        if len(providers) > _MAX_PROVIDER_CANDIDATES:
            raise AgentRoutingError(
                f"provider candidate list is limited to {_MAX_PROVIDER_CANDIDATES}"
            )
        if any(not isinstance(provider, ProviderDescriptor) for provider in providers):
            raise AgentRoutingError("provider candidates must be ProviderDescriptor values")

        provider_ids = [provider.provider_id for provider in providers]
        if len(provider_ids) != len(set(provider_ids)):
            raise AgentRoutingError("provider IDs must be unique")

        ordered_providers = sorted(providers, key=lambda item: item.provider_id)
        ordered_roles = sorted(task.candidates, key=lambda item: (item.priority, item.role.value))
        for candidate in ordered_roles:
            required = set(candidate.required_capabilities)
            compatible = [
                provider
                for provider in ordered_providers
                if required.issubset(provider.capabilities)
            ]
            if compatible:
                provider = compatible[0]
                return AgentRoute(
                    task_id=task.task_id,
                    role=candidate.role,
                    provider_id=provider.provider_id,
                    required_capabilities=tuple(
                        sorted(candidate.required_capabilities, key=lambda capability: capability.value)
                    ),
                    provider_capabilities=tuple(
                        sorted(provider.capabilities, key=lambda capability: capability.value)
                    ),
                )

        raise AgentRoutingError("no compatible provider is available for the task role candidates")
