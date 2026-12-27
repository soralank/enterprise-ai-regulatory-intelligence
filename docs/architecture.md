
# Enterprise AI Regulatory Intelligence Platform
## System Architecture

**Version:** 0.1
**Status:** Initial Design
**Architecture Style:** Modular Monolith + Stateful Multi-Agent Workflow

---

## 1. Architecture Overview

The platform provides an AI-assisted exception investigation and resolution workflow for a fictional financial organisation.

It combines deterministic business validation with LLM-powered investigation and resolution recommendations.

The system follows a modular architecture:

- React: User interface
- FastAPI: Application and API layer
- LangGraph: Agent workflow orchestration
- Claude API: LLM reasoning and tool use
- PostgreSQL: Transactional persistence
- pgvector: Semantic evidence retrieval
- MCP: Standardised access to permitted tools
- Python notification service: Client notification preparation and controlled delivery through a mock or sandbox mail transport

The initial deployment will run locally using Docker.

## 2. High-Level Components

### 2.1 Frontend Layer

Technology: React + TypeScript

Responsibilities:

- Display exception queues.
- Show validation failures.
- Display investigation findings.
- Present resolution recommendations.
- Support reviewer approval and rejection.
- Display investigation history and audit information.

The frontend must never communicate directly with the LLM provider.

### 2.2 API Layer

Technology: Python + FastAPI

Responsibilities:

- Accept transaction report submissions.
- Validate API request schemas.
- Create and retrieve exceptions.
- Initiate investigation workflows.
- Retrieve workflow status.
- Accept reviewer decisions.
- Prepare client notification drafts and accept notification approval decisions.
- Expose audit information.

The read-only `GET /api/v1/dashboard/summary` endpoint aggregates
submissions, persisted exceptions, and persisted investigations over an
optional timezone-aware `[from, to)` UTC period (default: the 30 days ending
at `generated_at`, maximum 366 days). Its daily series include zero-count UTC
dates. Current transaction counts come from `eairi_transaction_current`, while
Knowledge Base document and chunk counts are current snapshots independent of
the reporting period.

The API layer is responsible for authentication and
authorisation before allowing protected operations.

### 2.3 Workflow Orchestration Layer

Technology: LangGraph

The orchestrator controls the lifecycle of an exception.

Responsibilities:

- Maintain workflow state.
- Execute deterministic validation.
- Route exceptions to investigation.
- Coordinate resolution recommendations.
- Pause execution for human approval.
- Resume interrupted workflows.
- Handle retryable failures.
- Wait for resolution approval, then notification approval, before advancing each consequential step.

The orchestrator must not delegate unrestricted control
to an LLM.

### 2.4 Validation Engine

Technology: Python

Responsibilities:

- Execute deterministic business rules.
- Identify blank mandatory reporting attributes.
- Detect identical duplicate submissions and conflicting UTI/counterparty reuse within a submitted batch.
- Reject unknown or identical counterparties.
- Validate UTI ASCII alphanumeric format and counterparty-pair reuse.
- Validate asset class codes (`CO` commodities, `FX` foreign exchange, `IR` interest rates).
- Require positive notional amounts and valid ISO 4217 currencies.
- Require settlement date on or after trade date.
- Produce structured validation failures.

Each validation failure contains a stable code, severity, field, and message. The preview endpoint validates one transaction; the batch validation endpoint detects identical transaction payloads and checks UTI reuse across the submitted records. The same UTI is allowed with the same unordered counterparty pair or a disjoint pair, but not when exactly one counterparty changes. These checks are limited to each submitted batch; no persistent transaction registry exists yet. Validation is deterministic and does not infer a counterparty registry that is not present in the transaction schema.

The UTI generation endpoint returns a unique 20-character uppercase alphanumeric value and allows at most five requests per source IP in a rolling hour. Generated identifiers and limiter counts are process-local and in-memory; they reset on restart and are not shared across workers. The generator does not check identifiers already issued by external systems because no persistent UTI registry exists yet.

Validation results must be reproducible and independent
of LLM output.

### 2.5 Investigation Agent

Technology: Claude API + LangGraph

The initial implementation uses one investigation agent and a linear
LangGraph: load the persisted validation exception, retrieve relevant sections
from existing project Markdown, ask Claude for structured findings, validate
the evidence references, then persist the result in PostgreSQL. It does not
add synthetic or external reporting documents to the retrieval corpus.

Claude responses are parsed against a strict Pydantic schema. Transient API
failures, invalid output, and invalid evidence references receive at most
three total analysis attempts with bounded backoff. Each persisted result
records the prompt version. API credentials and model names are configured
through environment settings.

Responsibilities:

- Interpret the validation failure.
- Retrieve relevant reporting documentation.
- Identify supporting evidence.
- Explain potential root causes.
- Produce structured investigation findings.

The agent must distinguish verified evidence from
hypotheses and uncertainty.

### 2.6 Resolution Agent

Technology: Claude API + LangGraph

Responsibilities:

- Review investigation findings.
- Generate possible corrective actions.
- Explain the reasoning behind recommendations.
- Identify risks and missing information.
- Produce a structured recommendation.

The agent cannot execute consequential corrective actions.

### 2.7 Human Approval

Responsibilities:

- Present the proposed resolution.
- Allow approval, rejection or change requests.
- Capture reviewer identity and comments.
- Resume the workflow after a decision.
- Preserve the complete decision history.

Human approval is mandatory before accepting a
consequential resolution.

### 2.7.1 Client Notification Approval

After the resolution outcome has been recorded, the application prepares a notification draft from structured workflow data using deterministic Python code. The draft includes the recorded outcome and reviewer comments; it must not state that remediation is complete unless completion is recorded.

An authorised reviewer approves or rejects the exact recipient, subject, and rendered message body. The reviewer may edit the draft; any edit creates a new version and invalidates a previous approval. The notification cannot be sent until the reviewer approves that exact version.

### 2.7.2 Notification Service

The Python notification service owns recipient validation, draft rendering, approval checks, and delivery. Recipients must come from the configured client record and pass an environment-specific allowlist. An LLM must not select recipients or send mail.

The initial implementation uses a mock transport or a sandbox provider restricted to configured allowlisted addresses. Production delivery to real clients is disabled and out of scope. The service records a stable delivery key before attempting delivery. It uses provider idempotency support when available; if delivery is accepted but the result cannot be confirmed, it marks the outcome as unknown and reconciles it before any retry. It must not blindly resend an ambiguous delivery.

### 2.8 Persistence Layer

Technology: PostgreSQL + pgvector

Initial logical entities:

- Transaction
- Exception
- ValidationResult
- Investigation
- EvidenceDocument
- ResolutionRecommendation
- ReviewerDecision
- WorkflowExecution
- NotificationDraft
- NotificationApproval
- NotificationDelivery
- AuditEvent

The transaction validation API writes one row per transaction to
`eairi_messages`, including business-valid and business-invalid submissions.
Requests rejected by the transaction input schema are also retained with
schema error details in `eairi_message_errors`. Business exceptions and their
investigation identifiers share that error table. Investigation findings are
stored as scalar columns in `eairi_investigations`; evidence, evidence
references, recommended actions, and uncertainties are separate rows in
`eairi_investigation_items`. Evidence items have nullable external storage
provider and object-ID columns for a future Google Drive or S3 integration.

Only business-valid messages are inserted into `eairi_transaction_log`.
Database triggers retain prior valid versions with `is_row_current = 'N'` and
mark the new version `Y`. A transaction version is identified by its UTI and
unordered counterparty pair. The `eairi_transaction_current` view exposes only
current valid rows.

pgvector will support semantic retrieval of relevant
synthetic documentation.

### 2.8.1 Fresh PostgreSQL initialization

Alembic requires PostgreSQL 17 and a server installation with pgvector
available. Configure the application database URL, ensure the target schema is
empty, and run:

```shell
alembic upgrade head
```

For a genuinely empty schema, the online Alembic environment creates the
legacy regulatory tables and transaction-current database objects required by
the preserved baseline revisions, then applies the RAG and investigation-job
migrations. The latest revision validates that baseline schema before marking
the database current. An unversioned schema containing tables is rejected;
reconcile it explicitly rather than allowing Alembic to silently adopt it.

The manually created authentication and submission tables are not part of this
baseline yet; their schema-adoption migration remains a separate milestone.

## 3. End-to-End Workflow

1. A transaction report is submitted through FastAPI.
2. The API validates the request structure.
3. The validation engine executes business rules.
4. Valid records are marked as validated.
5. Failed records generate exception records.
6. LangGraph starts an investigation workflow.
7. The investigation agent retrieves relevant evidence.
8. The resolution agent generates a recommendation.
9. The workflow pauses for human approval.
10. The reviewer approves, rejects or requests changes.
11. The workflow records the decision and updates its state.
12. The workflow records the approved resolution and its outcome. Resolution approval alone does not mean remediation has been completed.
13. Python prepares a notification draft from the recorded outcome and comments, resolves the recipient from the client record, and checks the configured allowlist.
14. The workflow pauses for an authorised reviewer to approve the exact recipient, subject, and body, or reject/edit the draft. Edits create a new version and require approval again.
15. After approval, the notification service sends through the mock or restricted sandbox transport and records the delivery result. Ambiguous results are reconciled before retrying.
16. All approval, edit, and delivery events are persisted in the audit history.

## 4. Workflow State

The LangGraph workflow will maintain a typed state containing:

- workflow_id
- exception_id
- transaction_reference
- validation_results
- investigation_findings
- retrieved_evidence
- resolution_recommendation
- reviewer_decision
- resolution_outcome
- notification_draft_version
- notification_recipient
- notification_approval
- notification_delivery_key
- notification_delivery_status
- workflow_status
- error_details

Sensitive information should be minimised in workflow state.

The workflow must support checkpointing and recovery. Notification approval and delivery state must be durable so recovery cannot skip approval or create a duplicate send. A delivery with an unknown outcome must be reconciled before retrying.

Investigation job persistence is an additive recovery foundation: PostgreSQL
stores job state, idempotency keys, leases, and the shared provider-call budget
separately from completed investigation results. The investigation API remains
synchronous until a worker and asynchronous API contract are implemented; this
persistence layer does not provide LangGraph checkpointing.

## 5. Agent Design Principles

### Principle 1: Deterministic First

Use ordinary Python logic for validation, calculations,
schema checks and other predictable operations.

### Principle 2: Evidence-Grounded Reasoning

The investigation agent must reference retrieved evidence
when making factual claims.

### Principle 3: Structured Outputs

All LLM outputs must be validated against explicit schemas.

### Principle 4: Bounded Tool Access

Agents may invoke only explicitly authorised tools.

### Principle 5: Human Control

No consequential corrective action can be executed
without an authorised reviewer decision.

### Principle 6: Observable Execution

Every workflow must expose execution status, errors,
latency, token usage and relevant decision history.

## 6. Error Handling and Reliability

The system must account for:

- LLM API timeouts.
- Rate limits.
- Invalid structured responses.
- Retrieval failures.
- Database connectivity failures.
- Interrupted workflows.
- Duplicate transaction submissions.
- Repeated approval requests.

Retry policies must be bounded.

Non-idempotent actions must not be repeated automatically.

A failed investigation should remain recoverable without
creating duplicate exceptions or audit decisions.

## 7. Security Architecture

- API credentials remain server-side.
- Secrets are loaded from environment variables.
- User roles control reviewer operations.
- Retrieved documents are treated as untrusted input.
- Tool execution is restricted through allowlists.
- LLM outputs are validated before persistence.
- Audit records preserve important decisions.
- Synthetic data is used throughout the project.
- Notification recipients are checked against an environment-specific allowlist; initial delivery is limited to mock or restricted sandbox transports.
- The exact approved recipient and rendered message version are bound to the approval and delivery record.

## 8. Observability and Evaluation

The platform will measure:

- Validation precision and recall.
- Evidence retrieval relevance.
- Recommendation correctness.
- Evidence-supported response rate.
- Workflow completion rate.
- Workflow failure rate.
- Average investigation latency.
- Token consumption.
- Cost per exception.
- Human approval and rejection rates.

LangSmith and OpenTelemetry will be considered for
tracing and monitoring.

## 9. Deployment Architecture

Initial deployment:

- FastAPI backend in Docker.
- PostgreSQL with pgvector.
- React frontend.
- Claude API through a server-side provider interface.

Future deployment considerations:

- Kubernetes.
- Asynchronous job processing.
- Message queues.
- Horizontal scaling.
- Centralised secrets management.
- Enterprise identity integration.

These are future design considerations, not requirements
for the first implementation.

## 10. Architecture Evolution

### Version 0.1
Single application deployment, deterministic validation,
two LLM agents and human approval.

### Version 0.2
RAG, MCP integration, structured evaluation and observability.

### Version 0.3
Role-based access, improved auditability, async processing
and production deployment.

### Version 1.0
Performance-tested, documented and demonstrable enterprise
AI exception management platform.
