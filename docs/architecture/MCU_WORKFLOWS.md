# MCU workflow plans

The workflow catalog exposes two provider-neutral plans:

- `firmware_build_workflow()` runs toolchain preflight, project inspection, and
  configuration validation before a policy-controlled host build operation.
- `firmware_test_workflow()` performs the same read-only checks before a
  policy-controlled host test operation.

Each plan returns an immutable `MCUFirmwareWorkflowDefinition`, a `WorkflowDefinition`
subtype using the existing serialized workflow schema. It additionally requires the
`mcu` track, rejects blank commands, and limits timeouts to 1–86,400 seconds. Its final
output is a bounded evidence reference, and its host action claims the workspace
exclusively. The templates use exact capability names and versions already registered
by the SDK. The scheduler produces a plan only; it does not execute a command, save
evidence, grant approval, reserve a device, or access hardware.

When reloading a serialized MCU plan, validate it as `MCUFirmwareWorkflowDefinition`;
the generic base type intentionally enforces only the shared workflow schema.

```python
from antness.policy.defaults import DEFAULT_RISK_ENGINE
from antness.workflows import (
    WorkflowScheduler,
    WorkflowSchemaValidator,
    firmware_build_workflow,
)

workflow = firmware_build_workflow()
WorkflowSchemaValidator(DEFAULT_RISK_ENGINE.registry).validate(workflow)
schedule = WorkflowScheduler().plan(workflow)
```

The caller supplies `track`, `command`, optional `working_directory`, and `timeout` to
the bounded input contract. Use the clean build or test command documented by the
selected MCU project's own `AGENTS.md`; this template does not infer a board, toolchain,
build flags, or test command. Before any future execution, the runtime must convert
these values into the registered operation request and revalidate its parameter values,
workspace confinement, risk, approval, and timeout. A workflow resume or evidence
reference is not approval and is not proof that an operation ran.

Build/test host capabilities are the only action steps in these plans. They are not a
flash, reset, deploy, or target-write workflow. Simulator and HIL evidence remain
separate validation layers and must identify the simulator or physical target used.
No MCU toolchain or hardware command is run by creating or planning these templates.
