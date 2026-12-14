
# Enterprise AI Regulatory Intelligence Platform

## 1. Business Context

XYZ Exchange is a fictional financial organisation that
processes structured regulatory-style transaction reports.

Its operations team receives reports containing transaction records, reporting attributes, and supporting metadata directly from clients and clearing houses. Submitters can submit a new trade or order, then modify or correct it as permitted by the lifecycle. Lifecycle events are N (new), M (modify), C (correct), E (error), R (revive), and T (terminate). A revived record can be modified again.

Some records contain validation failures, missing information, incomplete lifecycle,inconsistent values or unusual patterns.

The purpose of this platform is to assist operations teams in investigating these exceptions and recommending corrective actions.

This project uses entirely synthetic data and fictional business rules. It is an educational portfolio project, not a certified regulatory reporting solution.

## 2. Problem Statement

Manual investigation of reporting exceptions can require an operator to:

- Identify the failed validation.
- Understand the affected transaction.
- Locate the relevant reporting rule.
- Investigate the likely root cause.
- Determine the appropriate corrective action.
- Record the investigation and its outcome.

The platform should reduce investigation effort while retaining human control over consequential decisions.

## 3. Project Objectives

1. Ingest synthetic regulatory-style transaction records.
2. Identify exceptions using deterministic validation rules.
3. Investigate exceptions using an LLM and relevant evidence.
4. Retrieve relevant documentation using RAG.
5. Recommend corrective actions with supporting explanations.
6. Require human approval before accepting a proposed resolution.
7. Require human approval of a client notification after the resolution outcome and reviewer comments have been recorded.
8. Maintain an auditable record of all workflow decisions.
9. Measure agent accuracy, reliability, latency and cost.

## 4. Functional Requirements

### FR-01: Data Ingestion
The system must accept synthetic transaction records through an API or sample file.

### FR-02: Deterministic Validation
The system must execute predefined validation rules and
identify failed records, including mandatory attributes,
identical duplicate submissions, UTI format and
counterparty-pair reuse, supported asset classes,
counterparties, positive notional, currency and date
consistency.

### FR-02.a: UTI Generation
The system must expose an API that generates 20-character
uppercase alphanumeric UTIs and limits each source IP to
five generation requests per rolling hour. The initial
rate limiter is in-memory and process-local.

### FR-03: Exception Creation
The system must create a uniquely identifiable exception for each validation failure.

### FR-04: Investigation
The investigation component must retrieve the validated exception and relevant
evidence from project documentation, ask Claude for a likely root cause, and
return Pydantic-validated findings with evidence references. Persist the
findings, evidence snapshot, and prompt version.

### FR-05: Resolution Recommendation
The resolution component must recommend a corrective action and provide supporting reasoning.

### FR-06: Human Approval
A reviewer must be able to approve, reject or request changes to a proposed resolution.

### FR-06.a: Client Notification Approval
After a resolution outcome has been recorded, the system must prepare a client notification containing that outcome and the relevant reviewer comments. An authorised reviewer must be able to review, edit, approve, or reject the exact recipient, subject, and message body. Any edit after approval invalidates that approval and requires the updated notification to be approved again.

### FR-06.b: Client Notification Delivery
The system must send a client notification only after approval of its exact recipient and content. The initial implementation must use a mock mail transport or a sandbox transport restricted to configured allowlisted addresses; production delivery to real clients is out of scope. The notification must not claim remediation was completed unless that outcome has been recorded.

### FR-07: Auditability
The system must record workflow state transitions, evidence references, recommendations and reviewer decisions. For client notifications, it must also record the approved recipient and message version, the approving and initiating user identities, delivery attempts, and the final or unknown delivery status.

### FR-08: Workflow Recovery
The system must support resuming interrupted workflows
without repeating completed consequential actions.

### FR-09: Observability
The system must capture execution traces, errors, token usage, latency and workflow outcomes.

### FR-10: Evaluation
The system must support repeatable tests against a curated synthetic evaluation dataset.

## 5. Non-Functional Requirements

- Secure handling of API credentials.
- Role-based access to reviewer operations.
- Structured and validated LLM outputs.
- Bounded retries and execution timeouts.
- Idempotent processing where applicable.
- Notification delivery must be duplicate-resistant; ambiguous delivery outcomes must be reconciled before retrying.
- Traceable workflow execution.
- Configurable model selection.
- Docker-based local deployment.
- Separation of business rules from LLM reasoning.

## 6. Agent Responsibilities

### Orchestrator
Coordinates workflow execution, state and routing.

### Investigation Agent
Retrieves evidence and explains potential causes.

### Resolution Agent
Produces a structured corrective-action recommendation.

### Validation Engine
Executes deterministic business rules. It is not an LLM agent.

### Human Reviewer
Authorises or rejects proposed corrective actions.

## 7. Scope Exclusions

The initial version will not:

- Submit reports to real regulators.
- Connect to real financial institutions.
- Automatically modify external transaction systems.
- Send production email to real clients. Notification delivery is limited to a mock or restricted sandbox transport.
- Make autonomous financial or compliance decisions.
- Use confidential company data or proprietary source code.

## 8. Success Metrics

- Validation precision and recall on test data.
- Evidence retrieval relevance.
- Recommendation correctness against labelled examples.
- Percentage of recommendations supported by evidence.
- Workflow completion and failure rates.
- Average investigation latency.
- Average LLM cost per exception.
- Human approval and rejection rates.
