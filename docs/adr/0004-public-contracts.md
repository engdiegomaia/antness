# ADR 0004: Version public operation contracts

- Status: Accepted
- Date: 2026-12-04

Operation requests, results, errors, events, capabilities, artifacts, approvals, and
validation evidence use strict Pydantic models and explicit schema versions. The source
of truth is `src/antness/core/models.py`; `scripts/generate_contract_schemas.py` publishes
draft 2020-12 JSON Schemas to `schemas/contracts/` and packaged resources. Contract tests
check generated schema parity and model invariants. Adapters preserve legacy exit codes
and semantics until a versioned migration is documented. Runtime operations fail closed
when a contract or capability is unknown.
