# Troubleshooting workflow plans

`TroubleshootingCase` stores a bounded project symptom and a unique set of hypotheses.
Each hypothesis lists candidate evidence categories and caller-reported evidence references.
Its status is derived from the recorded findings: no findings is open, supporting findings
are supported, contradictory findings are refuted, and mixed or inconclusive findings remain
inconclusive. Evidence references and findings are assertions supplied by the caller; they
do not prove that an operation ran or that a hardware fact is true.

`plan_troubleshooting()` deterministically deduplicates candidate categories, links each
operation to the hypotheses it may inform, and places requests beyond `max_operations` in the
explicit deferred list. The only available evidence operations are registered R0 local
operations: tool availability (`doctor`), bounded project inspection (`project.inspect`),
and static configuration validation (`project.validate`). The resulting `WorkflowDefinition`
can be checked with `WorkflowSchemaValidator` and scheduled with `WorkflowScheduler`.

The planner does not execute commands, inspect a target, gather or persist evidence, infer
hardware values, or authorize operations. It cannot select SSH diagnostics, serial, debug,
reset, flash, deploy, or write operations. Add new evidence categories only with their own
registered capability, risk classification, parameter contract, and safety review.
