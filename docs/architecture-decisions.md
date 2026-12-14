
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
