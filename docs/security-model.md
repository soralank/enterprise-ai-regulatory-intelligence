
# Security Model

## 1. Identity and Access

Initial roles:

- Administrator
- Investigator
- Reviewer
- Read-only Auditor

## 2. LLM Security

- Never expose API keys to the frontend.
- Store credentials in environment variables.
- Treat retrieved documents as untrusted input.
- Validate all LLM-generated structured outputs.
- Restrict tools to explicitly permitted operations.
- Never allow the model to execute arbitrary shell commands.
- Do not expose unrestricted database access to agents.

## 3. Human Oversight

- Require reviewer approval before accepting a resolution.
- Record reviewer identity and decision.
- Preserve the original recommendation.
- Record changes and rejection reasons.

## 4. Data Protection

- Use synthetic transaction data only.
- Do not use proprietary company information.
- Avoid including unnecessary personal information in prompts.
- Do not log secrets or sensitive payloads.

## 5. Auditability

Record:

- Exception identifier.
- Workflow execution identifier.
- Validation result.
- Evidence references.
- Model and prompt version.
- Recommendation.
- Reviewer decision.
- Workflow timestamps.
