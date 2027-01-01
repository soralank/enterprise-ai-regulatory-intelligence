
# Security Model

## 1. Identity and Access

Client and administrator access uses local email/password credentials. Password
verifiers use Argon2id. The backend issues an opaque 12-hour session token in an
HttpOnly, SameSite=Lax cookie and stores only its SHA-256 digest. Production
cookies are Secure. Each password session references its password credential;
authentication checks that credential is still active and unexpired. Logout
revokes the server-side session.

Accounts and memberships are provisioned from the backend with
`python -m backend.scripts.provision_auth_user`; there is no public account
creation endpoint. `ADMIN` provisions a platform administrator. `CLIENT_ADMIN`
and `CLIENT_USER` are restricted to the client attached to their membership.
Legacy OWNER, SUBMITTER, and VIEWER memberships map to client administrator or
client user access.

New transaction records are assigned to the authenticated client. Exception,
investigation, and dashboard queries apply that client scope in the backend.
Unassigned legacy records remain visible only to platform administrators.

Initial roles:

- Platform administrator
- Client administrator
- Client user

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
- Require an authorised reviewer to approve the exact notification recipient, subject, and rendered body before delivery.
- Invalidate approval whenever the recipient or message content changes; require approval of the new version.
- Resolve recipients from configured client records and enforce a deployment-specific allowlist. Initial delivery is limited to a mock transport or a restricted sandbox provider.
- Keep production email delivery to real clients disabled in the initial version.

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
- Notification draft version and the exact approved recipient, subject, and message body (or a tamper-evident snapshot and hash).
- Notification approver identity, approval time, and any edits or rejection reason.
- Initiating user identity, delivery service identity, delivery attempt timestamps, stable delivery key, provider message identifier when available, and final or unknown delivery status.
- Workflow timestamps.

Store the approved notification snapshot in the access-controlled audit store. Do not copy message content, recipient addresses, or secrets into general application logs. If a provider reports an ambiguous result, record it as unknown and reconcile it before retrying.
