# Client transaction submissions

Authenticated client accounts upload one CSV, XML, or ZIP file using the
`file` field in `POST /api/v1/submissions`. A ZIP may contain up to ten CSV or
XML files. CSV and XML content must be UTF-8. XML uses `<transaction>` elements
whose child element names match the transaction fields (for example,
`<uti>` and `<notional_amount>`). Files are limited by
`SUBMISSION_MAX_BYTES` (25 MiB by default); ZIP expansion is capped by the
processor.

The backend stores the original bytes in a private server-side directory
(`SUBMISSION_STORAGE_DIR`, `data/submissions` by default) using server-generated
names and restrictive directory/file permissions. PostgreSQL stores a tracking
ID, client ownership, SHA-256 digest, source channel, processing state, row
counts, and per-row validation errors. The API never returns the internal
storage key.

The processor parses all records, applies the existing Pydantic transaction
schema and deterministic business validation, then atomically persists the
transaction messages, regulatory exceptions, submission row links, and final
counts. Structurally invalid rows remain available in the submission detail
response even when they cannot become transaction messages.

- `GET /api/v1/submissions` lists the authenticated client’s submissions.
- `GET /api/v1/submissions/{submission_id}` returns status and paginated row
  errors. A client cannot retrieve another client’s submission.
- Platform administrators can inspect submissions across clients.

SFTP adapters should pass the received filename, bytes, and resolved client ID
to `SubmissionProcessingService.submit_from_sftp`. That method uses the same
storage, parser, deterministic validation, and PostgreSQL persistence path as
the web upload endpoint.

Apply the Alembic head before enabling the endpoints. Configure the submission
storage directory on a private persistent volume in deployments so originals
remain available across application restarts.

For the existing database’s legacy submission tables, follow
[`migration-upgrade.md`](migration-upgrade.md) before applying the Alembic head.
