# Database migration upgrade

The authentication and initial transaction-submission revisions
(`31a7c4e8d2f1` and `47c1d9a28e63`) are published and remain unchanged.
Revision `58b6a2d9f410` finishes the additive schema:

- New application tables are `eairi_transaction_submissions` and
  `eairi_transaction_submission_items`.
- The earlier five-table submission architecture is retained in the
  `eairi_legacy` schema under its original table names:
  `eairi_submissions`, `eairi_submission_files`, `eairi_submission_jobs`,
  `eairi_submission_records`, and `eairi_submission_events`.

## Existing database at revision `8fc14a74b203`

After verifying a current backup, first run the compatibility procedure in
dry-run mode:

    python -m backend.scripts.prepare_legacy_submission_schema

Review that it identifies all five legacy tables and reports their row counts.
The procedure requires exactly revision `8fc14a74b203`; it refuses partial or
unexpected table families. It compares the existing table definitions against
revision 58's canonical definitions, including column types, nullability,
defaults, keys, checks, indexes, and foreign keys. Its validation DDL is rolled
back before the procedure returns. To move the tables transactionally:

    python -m backend.scripts.prepare_legacy_submission_schema --apply

For a field-by-field canonical/live signature report without moving tables:

    python -m backend.scripts.prepare_legacy_submission_schema --diagnose

The diagnostic prints column signatures and full-schema category differences
for all five tables. It creates the canonical comparison schema inside a
savepoint and rolls it back before returning.

This moves the five original relations into `eairi_legacy` without renaming
them. PostgreSQL preserves their rows, indexes, constraints, identity sequence,
and foreign-key targets.

Then run the normal migration chain:

    alembic upgrade head

## Existing authentication timestamps

The published authentication migration defines `TIMESTAMPTZ` columns, and the
application writers pass timezone-aware UTC datetimes. That does not establish
the timezone used by an older manually-created `TIMESTAMP WITHOUT TIME ZONE`
column or the database session that wrote it. Revision `58b6a2d9f410` therefore
refuses to infer a timezone or convert such columns automatically. Confirm the
historical source timezone from deployment and database evidence, explicitly
convert the values, and retry the migration; do not assume UTC from current
application behavior alone.

## Fresh installation

Fresh installations skip the compatibility procedure and run:

    alembic upgrade head

Revision `58b6a2d9f410` creates the legacy family in `eairi_legacy` when absent,
or validates the complete family there before continuing. It rejects partial
families, obsolete same-schema renamed tables, and legacy tables left in the
application schema. Validation compares columns, defaults, keys, checks,
indexes, and foreign keys with the migration's canonical table definitions.
It also renames the new application tables created by the published submission
revision and aligns the authentication schema.
