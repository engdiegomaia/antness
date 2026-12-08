# LangGraph assessment

Assessment date: 2026-12-08  
Scope: optional adapter value for the Antness workflow engine; no dependency selection
or runtime integration.

## Decision

Do not add LangGraph as a dependency or introduce distributed orchestration now. Keep
the current provider-neutral Antness workflow contracts, checkpoint store, recovery
planner, and budget guard as the source of truth. Revisit an optional adapter when a
concrete consumer needs LangGraph graph authoring, graph-native streaming, or its
interrupt/resume experience and can demonstrate that the adapter preserves Antness
policy and recovery guarantees.

This meets WF-09: assess optional adapter value and defer distributed orchestration in
the absence of a demonstrated need. This is an implementation-selection assessment,
not a claim that LangGraph is installed, integrated, or validated in Antness.

## Capability comparison

| Concern | LangGraph capability | Existing Antness capability | Assessment |
|---|---|---|---|
| Graph structure | Stateful graph runtime with nodes, edges, deterministic and agentic steps. | `WorkflowDefinition` validates versioned DAGs, operations, dependencies, cycles, capabilities, resources, timeouts, approval declarations, and acceptance criteria. `WorkflowScheduler` produces deterministic bounded batches. | Strong overlap. LangGraph would add graph authoring/runtime ergonomics, not a missing safety contract. |
| Checkpointing | Checkpointers persist per-thread graph state; stores persist application data across threads. | `EvidenceStore` persists bounded workflow snapshots bound to project, run, workflow identity/digest, sequence, step states, evidence references, and side-effect certainty. | Different storage model. An adapter would need stable identity mapping and must not weaken Antness checkpoint validation or provenance. |
| Human interruption | `interrupt()` pauses with JSON-serializable input, requires a checkpointer and `thread_id`, and resumes with `Command(resume=...)`. | Antness workflow declarations already represent policy-bound approval requirements; the shared runtime owns trusted approvals and operation evidence. | Useful ergonomic primitive, but it is not an authorization boundary. Interrupt/resume must call Antness approval services and cannot itself approve hardware operations. |
| Recovery | LangGraph can resume persisted graph execution and offers per-node retries/error handlers. | `WorkflowRecoveryPlanner` preserves completed work and blocks unfinished steps when an uncertain side effect needs reconciliation. | Antness's explicit uncertainty handling is required for physical side effects. Graph resume is not proof that a target operation did or did not occur. |
| Budgets and retries | LangGraph exposes node/run timeouts, retry policies, and error handlers. | `WorkflowBudgetGuard` reserves bounded invocation and measured usage before work, counts each attempt, requires explicit final measurements, and never retries or dispatches. | An adapter must disable framework retries by default or permit only operations declared safe/idempotent by Antness. Every attempt must consume Antness budget. |
| Deployment | LangGraph works standalone; LangSmith Agent Server provides a managed deployment path with persistence infrastructure. | Antness remains local-first with local evidence and policy enforcement. | No distributed orchestration need is recorded. Managed server infrastructure would add operational and data-handling scope without satisfying a current Antness acceptance gap. |

## Safety and integration constraints

LangGraph documents that resuming an interrupt restarts the node from its beginning,
so code before the interrupt runs again. It also documents node retry policies and
timeouts. For hardware-facing work, these semantics can repeat an external operation
unless the action is separated from the interrupt and protected by Antness's operation
identity, approval, evidence, and reconciliation rules. A missing acknowledgement must
remain uncertain and must not be converted into an automatic retry.

If a future adapter is justified, it must:

1. Treat LangGraph as an optional authoring/execution adapter, never the policy or
   approval authority.
2. Route each operation through the exact Antness registered capability and shared
   runtime. Do not expose target tools directly as graph nodes.
3. Bind graph thread/checkpoint identity to Antness project/run/workflow identity and
   preserve checkpoint sequence, digest, evidence references, and side-effect certainty.
4. Disable automatic retries for target operations unless Antness classifies the exact
   operation as idempotent or target reconciliation has established a safe retry.
5. Map every retry/invocation and measured usage to `WorkflowBudgetGuard`; respect its
   remaining-time permit and explicit final measurements.
6. Require Antness approval services for human gates. A graph resume value is input,
   not a signed or trusted approval.
7. Keep any persistence backend local and bounded by default. A server or distributed
   deployment requires a separate task covering data residency, credentials, retention,
   access control, and operational recovery.

## Reconsideration triggers

Reassess an adapter only when one or more concrete requirements appear:

- An Antness consumer needs conditional graph routing or parallel graph composition
  that the current declarative DAG cannot express cleanly.
- A product requires graph-native event streaming or long-lived human interruption and
  resume beyond the current checkpoint/recovery API.
- A supported use case needs a supervised, durable execution service and accepts the
  associated persistence, availability, privacy, and operational requirements.

Before selecting a version or package extra, re-check the upstream API, supported Python
versions, license, dependency tree, persistence backends, retry semantics, and migration
behavior. WF-09 does not pin a version because it introduces no dependency.

## Sources

- [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview) — graph
  runtime scope, stateful workflows, streaming, persistence, and human-in-the-loop.
- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence) —
  thread-scoped checkpointers, cross-thread stores, in-memory limits, and retention.
- [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) —
  interrupt prerequisites, resume identity, and node restart behavior.
- [LangGraph fault tolerance](https://docs.langchain.com/oss/python/langgraph/fault-tolerance) —
  retry, timeout, error-handler, and graceful-shutdown behavior.
- [LangSmith data plane](https://docs.langchain.com/langsmith/data-plane) — managed
  deployment infrastructure and persistence components.

## Validation scope

Documentation-only assessment. No LangGraph package was installed or executed, no
workflow runtime behavior changed, and no provider, simulator, target, or physical
hardware was used. Repository unit and contract suites are regression checks for the
unchanged SDK, not LangGraph compatibility tests.
