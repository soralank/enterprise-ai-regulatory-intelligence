
# Architecture Decision Records

## ADR-001: Python for AI Application Development

Status: Accepted

Decision:
Use Python for the AI orchestration and application backend.

Reason:
Python has a mature ecosystem for LLM integration, LangGraph, retrieval, evaluation and machine-learning infrastructure.

## ADR-002: LangGraph for Workflow Orchestration

Status: Accepted

Decision:
Use LangGraph to manage stateful agent workflows.

Reason:
The system requires conditional execution, checkpointing, human approval, retries and recoverable workflow state.

## ADR-003: Claude as Initial LLM Provider

Status: Accepted

Decision:
Use the Claude API for investigation and resolution.

Reason:
It provides tool-use and structured reasoning capabilities suitable for the initial implementation.

Implementation constraint:
Keep the LLM integration behind an application-level
provider interface to avoid tight coupling to one vendor.

## ADR-004: Deterministic Validation

Status: Accepted

Decision:
Implement validation rules using Python rather than an LLM.

Reason:
Business validation must be predictable, testable and repeatable.

## ADR-005: Human Approval for Consequential Actions

Status: Accepted

Decision:
All corrective actions require explicit human approval.

Reason:
The platform must not autonomously execute consequential
reporting or transaction changes.

## ADR-006: PostgreSQL as Primary Database

Status: Accepted

Decision:
Use PostgreSQL for transactional records, workflow metadata
and audit history. Add pgvector for evidence retrieval.

Reason:
A relational database provides consistency and queryability, while pgvector supports semantic retrieval.

## ADR-007: Controlled Client Notification Delivery

Status: Accepted

Decision:
Prepare client notifications in deterministic Python code from a recorded resolution outcome. Require an authorised reviewer to approve the exact recipient and rendered message before delivery. Bind approval to a version of the notification; edits require new approval. Use a mock transport or a sandbox provider restricted to configured allowlisted addresses in the initial implementation. Keep production delivery to real clients disabled.

Use a stable delivery key and provider idempotency support where available. If delivery outcome is ambiguous, reconcile it before retrying rather than sending again blindly. Persist the approved notification snapshot or a tamper-evident equivalent and audit the approving user, initiating user, delivery service, and provider result.

Reason:
The platform uses synthetic data and must preserve human control over outbound communication. Explicit recipient and content approval, restricted delivery, and durable delivery state reduce accidental disclosure, unapproved changes, and duplicate notifications.
