"""Bounded hypothesis tracking and read-only troubleshooting workflow planning."""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, model_validator

from antness.core.models import ContractModel
from antness.workflows.contracts import (
    WorkflowCapabilityReference,
    WorkflowDefinition,
    WorkflowOutput,
    WorkflowResourceClaim,
    WorkflowStep,
    WorkflowValueDeclaration,
)

_MAX_HYPOTHESES = 16
_MAX_EVIDENCE_PER_HYPOTHESIS = 32
_MAX_EVIDENCE_BYTES = 4096


def _as_tuple(value: object) -> object:
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return value


class TroubleshootingEvidenceKind(StrEnum):
    """Registered local evidence categories available to troubleshooting plans."""

    TOOLCHAIN = "toolchain"
    PROJECT = "project"
    CONFIGURATION = "configuration"


class TroubleshootingFinding(StrEnum):
    """Caller-reported relationship between evidence and a hypothesis."""

    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    INCONCLUSIVE = "inconclusive"


TroubleshootingStatus = Literal["open", "supported", "refuted", "inconclusive"]


class TroubleshootingEvidenceRecord(ContractModel):
    """Bounded caller-reported evidence reference and its stated finding."""

    reference_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$"
    )
    finding: TroubleshootingFinding


class TroubleshootingHypothesis(ContractModel):
    """One bounded hypothesis, its requested evidence, and collected references."""

    hypothesis_id: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
    )
    statement: str = Field(min_length=1, max_length=512)
    evidence_requests: Annotated[
        tuple[TroubleshootingEvidenceKind, ...], BeforeValidator(_as_tuple)
    ] = Field(min_length=1, max_length=3)
    evidence: Annotated[tuple[TroubleshootingEvidenceRecord, ...], BeforeValidator(_as_tuple)] = (
        Field(default=(), max_length=_MAX_EVIDENCE_PER_HYPOTHESIS)
    )

    @model_validator(mode="after")
    def validate_unique_evidence(self) -> TroubleshootingHypothesis:
        references = [item.reference_id for item in self.evidence]
        if len(references) != len(set(references)):
            raise ValueError("hypothesis evidence references must be unique")
        return self

    @property
    def status(self) -> TroubleshootingStatus:
        """Derive status from reported findings without asserting their truth."""
        findings = {item.finding for item in self.evidence}
        supports = TroubleshootingFinding.SUPPORTS in findings
        contradicts = TroubleshootingFinding.CONTRADICTS in findings
        if supports and contradicts:
            return "inconclusive"
        if supports:
            return "supported"
        if contradicts:
            return "refuted"
        if findings:
            return "inconclusive"
        return "open"


class TroubleshootingCase(ContractModel):
    """Immutable troubleshooting snapshot for one project and its hypotheses."""

    case_id: str = Field(
        min_length=1,
        max_length=96,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$",
    )
    track: Literal["mcu", "linux"]
    symptom: str = Field(min_length=1, max_length=1024)
    hypotheses: Annotated[tuple[TroubleshootingHypothesis, ...], BeforeValidator(_as_tuple)] = (
        Field(min_length=1, max_length=_MAX_HYPOTHESES)
    )

    @model_validator(mode="after")
    def validate_unique_hypotheses(self) -> TroubleshootingCase:
        identifiers = [item.hypothesis_id for item in self.hypotheses]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("troubleshooting hypothesis IDs must be unique")
        return self


class TroubleshootingEvidenceSelection(ContractModel):
    """One selected/deferred evidence operation and the hypotheses it informs."""

    kind: TroubleshootingEvidenceKind
    operation: str = Field(min_length=1, max_length=64)
    capability: WorkflowCapabilityReference
    hypothesis_ids: Annotated[tuple[str, ...], BeforeValidator(_as_tuple)] = Field(
        min_length=1, max_length=_MAX_HYPOTHESES
    )


class TroubleshootingPlan(ContractModel):
    """Troubleshooting state plus a plan-only registered evidence workflow."""

    case: TroubleshootingCase
    workflow: WorkflowDefinition
    selected: Annotated[
        tuple[TroubleshootingEvidenceSelection, ...], BeforeValidator(_as_tuple)
    ] = Field(min_length=1, max_length=3)
    deferred: Annotated[
        tuple[TroubleshootingEvidenceSelection, ...], BeforeValidator(_as_tuple)
    ] = Field(default=(), max_length=3)

    @model_validator(mode="after")
    def validate_plan_matches_case(self) -> TroubleshootingPlan:
        """Reject serialized selections or DAG steps outside this case's safe catalog."""
        expected = _candidate_selections(self.case)
        if (*self.selected, *self.deferred) != expected:
            raise ValueError("troubleshooting selections must match the case evidence requests")
        if self.workflow != _build_workflow(self.case, self.selected):
            raise ValueError(
                "troubleshooting workflow must contain exactly the selected safe operations"
            )
        return self


_EVIDENCE_OPERATIONS: dict[TroubleshootingEvidenceKind, tuple[str, WorkflowCapabilityReference]] = {
    TroubleshootingEvidenceKind.TOOLCHAIN: (
        "doctor",
        WorkflowCapabilityReference(name="antness.doctor", version="1.0"),
    ),
    TroubleshootingEvidenceKind.PROJECT: (
        "project.inspect",
        WorkflowCapabilityReference(name="antness.project.inspect", version="1.0"),
    ),
    TroubleshootingEvidenceKind.CONFIGURATION: (
        "project.validate",
        WorkflowCapabilityReference(name="antness.project.validate", version="1.0"),
    ),
}


class TroubleshootingPlanningError(ValueError):
    """A bounded troubleshooting plan cannot be created from its input case."""


def plan_troubleshooting(
    case: TroubleshootingCase,
    *,
    max_operations: int = 3,
) -> TroubleshootingPlan:
    """Select bounded registered evidence operations and return a plan-only DAG."""
    if not isinstance(case, TroubleshootingCase):
        raise TypeError("troubleshooting planning requires a validated TroubleshootingCase")
    if type(max_operations) is not int or not 1 <= max_operations <= len(_EVIDENCE_OPERATIONS):
        raise TroubleshootingPlanningError(
            f"max_operations must be between 1 and {len(_EVIDENCE_OPERATIONS)}"
        )

    ordered = _candidate_selections(case)
    selected = ordered[:max_operations]
    deferred = ordered[max_operations:]
    workflow = _build_workflow(case, selected)
    return TroubleshootingPlan(
        case=case,
        workflow=workflow,
        selected=selected,
        deferred=deferred,
    )


def record_hypothesis_evidence(
    case: TroubleshootingCase,
    hypothesis_id: str,
    record: TroubleshootingEvidenceRecord,
) -> TroubleshootingCase:
    """Return a new case snapshot containing a caller-reported evidence finding."""
    if not isinstance(case, TroubleshootingCase):
        raise TypeError("evidence recording requires a validated TroubleshootingCase")
    if not isinstance(record, TroubleshootingEvidenceRecord):
        raise TypeError("evidence recording requires a validated evidence record")
    matching = [item for item in case.hypotheses if item.hypothesis_id == hypothesis_id]
    if not matching:
        raise TroubleshootingPlanningError(f"unknown hypothesis {hypothesis_id!r}")
    hypothesis = matching[0]
    if len(hypothesis.evidence) >= _MAX_EVIDENCE_PER_HYPOTHESIS:
        raise TroubleshootingPlanningError("hypothesis evidence limit is reached")
    if any(item.reference_id == record.reference_id for item in hypothesis.evidence):
        raise TroubleshootingPlanningError(
            "evidence reference is already recorded for this hypothesis"
        )

    updated: list[TroubleshootingHypothesis] = []
    for item in case.hypotheses:
        if item.hypothesis_id == hypothesis_id:
            updated.append(
                TroubleshootingHypothesis(
                    hypothesis_id=item.hypothesis_id,
                    statement=item.statement,
                    evidence_requests=item.evidence_requests,
                    evidence=(*item.evidence, record),
                )
            )
        else:
            updated.append(item)
    return TroubleshootingCase(
        case_id=case.case_id,
        track=case.track,
        symptom=case.symptom,
        hypotheses=tuple(updated),
    )


def _selection(
    kind: TroubleshootingEvidenceKind,
    hypothesis_ids: tuple[str, ...],
) -> TroubleshootingEvidenceSelection:
    operation, capability = _EVIDENCE_OPERATIONS[kind]
    return TroubleshootingEvidenceSelection(
        kind=kind,
        operation=operation,
        capability=capability,
        hypothesis_ids=hypothesis_ids,
    )


def _candidate_selections(
    case: TroubleshootingCase,
) -> tuple[TroubleshootingEvidenceSelection, ...]:
    associated_hypotheses: dict[TroubleshootingEvidenceKind, list[str]] = {}
    for hypothesis in case.hypotheses:
        for kind in hypothesis.evidence_requests:
            ids = associated_hypotheses.setdefault(kind, [])
            if hypothesis.hypothesis_id not in ids:
                ids.append(hypothesis.hypothesis_id)
    return tuple(
        _selection(kind, tuple(hypothesis_ids))
        for kind, hypothesis_ids in associated_hypotheses.items()
    )


def _build_workflow(
    case: TroubleshootingCase,
    selected: Iterable[TroubleshootingEvidenceSelection],
) -> WorkflowDefinition:
    selections = tuple(selected)
    return WorkflowDefinition(
        workflow_id=f"troubleshooting.{case.case_id}",
        steps=tuple(_evidence_step(item) for item in selections),
        outputs=tuple(_workflow_output(item) for item in selections),
    )


def _evidence_step(selection: TroubleshootingEvidenceSelection) -> WorkflowStep:
    step_id = f"gather_{selection.kind.value}"
    return WorkflowStep(
        step_id=step_id,
        operation=selection.operation,
        capability=selection.capability,
        resources=(WorkflowResourceClaim(name="workspace", mode="shared"),),
        outputs=(
            WorkflowValueDeclaration(
                name="evidence_reference",
                value_type="string",
                max_bytes=_MAX_EVIDENCE_BYTES,
            ),
        ),
    )


def _workflow_output(selection: TroubleshootingEvidenceSelection) -> WorkflowOutput:
    return WorkflowOutput(
        name=f"evidence_{selection.kind.value}",
        source_step_id=f"gather_{selection.kind.value}",
        source_output_name="evidence_reference",
        value_type="string",
        max_bytes=_MAX_EVIDENCE_BYTES,
    )
