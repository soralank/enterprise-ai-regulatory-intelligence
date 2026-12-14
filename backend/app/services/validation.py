from collections.abc import Sequence

import pycountry

from backend.app.schemas.transaction import TransactionInput
from backend.app.schemas.validation import (
    TransactionValidationResponse,
    ValidationCode,
    ValidationException,
    ValidationSeverity,
)

MANDATORY_TEXT_FIELDS = (
    "uti",
    "reporting_entity",
    "counterparty_id",
    "other_counterparty_id",
    "responsible_submitting_entity",
    "instrument_type",
    "asset_class",
    "currency",
    "direction",
    "source_system",
)
ASSET_CLASSES = frozenset({"CO", "FX", "IR"})


def validate_transactions(
    transactions: Sequence[TransactionInput],
) -> list[TransactionValidationResponse]:
    duplicate_submission_indices = _find_duplicate_submissions(transactions)
    conflicting_uti_indices = _find_uti_counterparty_conflicts(transactions)
    results: list[TransactionValidationResponse] = []

    for index, transaction in enumerate(transactions):
        exceptions = _validate_transaction(transaction)
        if index in duplicate_submission_indices:
            exceptions.append(
                _exception(
                    ValidationCode.DUPLICATE_SUBMISSION,
                    "uti",
                    "An identical transaction submission appears more than once "
                    "in this batch.",
                )
            )
        if index in conflicting_uti_indices:
            exceptions.append(
                _exception(
                    ValidationCode.UTI_COUNTERPARTY_CONFLICT,
                    "uti",
                    "A UTI may be reused with the same counterparty pair "
                    "(in either order) or a disjoint pair, but not with "
                    "exactly one counterparty changed.",
                )
            )

        results.append(
            TransactionValidationResponse(
                uti=transaction.uti,
                status="INVALID" if exceptions else "VALID",
                message=(
                    f"Transaction has {len(exceptions)} validation exception(s)."
                    if exceptions
                    else "Transaction passed deterministic validation."
                ),
                exceptions=exceptions,
            )
        )

    return results


def _find_duplicate_submissions(
    transactions: Sequence[TransactionInput],
) -> set[int]:
    indices_by_submission: dict[tuple[object, ...], list[int]] = {}

    for index, transaction in enumerate(transactions):
        submission = tuple(transaction.model_dump().values())
        indices_by_submission.setdefault(submission, []).append(index)

    return {
        index
        for indices in indices_by_submission.values()
        if len(indices) > 1
        for index in indices
    }


def _find_uti_counterparty_conflicts(
    transactions: Sequence[TransactionInput],
) -> set[int]:
    pairs_by_uti: dict[str, list[tuple[int, frozenset[str]]]] = {}

    for index, transaction in enumerate(transactions):
        uti = transaction.uti
        counterparties = (
            transaction.counterparty_id.strip().casefold(),
            transaction.other_counterparty_id.strip().casefold(),
        )
        if (
            not uti
            or not all(counterparties)
            or "unknown" in counterparties
            or counterparties[0] == counterparties[1]
        ):
            continue

        pairs_by_uti.setdefault(uti, []).append(
            (index, frozenset(counterparties))
        )

    conflicting_indices: set[int] = set()
    for entries in pairs_by_uti.values():
        for position, (index, pair) in enumerate(entries):
            for other_index, other_pair in entries[position + 1 :]:
                if pair != other_pair and len(pair & other_pair) == 1:
                    conflicting_indices.add(index)
                    conflicting_indices.add(other_index)

    return conflicting_indices


def _validate_transaction(
    transaction: TransactionInput,
) -> list[ValidationException]:
    exceptions: list[ValidationException] = []

    for field in MANDATORY_TEXT_FIELDS:
        if not getattr(transaction, field).strip():
            exceptions.append(
                _exception(
                    ValidationCode.REQUIRED_ATTRIBUTE_MISSING,
                    field,
                    f"{field} is required and must not be blank.",
                )
            )

    if transaction.uti.strip() and not (
        transaction.uti.isascii() and transaction.uti.isalnum()
    ):
        exceptions.append(
            _exception(
                ValidationCode.UTI_FORMAT_INVALID,
                "uti",
                "UTI must contain only ASCII letters and digits.",
            )
        )

    counterparty_id = transaction.counterparty_id.strip()
    other_counterparty_id = transaction.other_counterparty_id.strip()
    for field, value in (
        ("counterparty_id", counterparty_id),
        ("other_counterparty_id", other_counterparty_id),
    ):
        if value and value.casefold() == "unknown":
            exceptions.append(
                _exception(
                    ValidationCode.COUNTERPARTY_UNKNOWN,
                    field,
                    f"{field} must identify a known counterparty.",
                )
            )

    if (
        counterparty_id
        and other_counterparty_id
        and counterparty_id.casefold() == other_counterparty_id.casefold()
    ):
        exceptions.append(
            _exception(
                ValidationCode.COUNTERPARTIES_IDENTICAL,
                "other_counterparty_id",
                "The two counterparties must be different.",
            )
        )

    if (
        transaction.asset_class.strip()
        and transaction.asset_class not in ASSET_CLASSES
    ):
        exceptions.append(
            _exception(
                ValidationCode.ASSET_CLASS_INVALID,
                "asset_class",
                "Asset class must be one of CO, FX, or IR.",
            )
        )

    if transaction.notional_amount <= 0:
        exceptions.append(
            _exception(
                ValidationCode.NOTIONAL_NOT_POSITIVE,
                "notional_amount",
                "Notional amount must be greater than zero.",
            )
        )

    currency = transaction.currency
    if currency and (
        currency != currency.strip()
        or currency != currency.upper()
        or pycountry.currencies.get(alpha_3=currency) is None
    ):
        exceptions.append(
            _exception(
                ValidationCode.CURRENCY_INVALID,
                "currency",
                "Currency must be a valid uppercase ISO 4217 alpha-3 code.",
            )
        )

    if transaction.settlement_date < transaction.trade_timestamp:
        exceptions.append(
            _exception(
                ValidationCode.SETTLEMENT_BEFORE_TRADE,
                "settlement_date",
                "Settlement date must be on or after the trade date.",
            )
        )

    return exceptions


def _exception(
    code: ValidationCode,
    field: str,
    message: str,
) -> ValidationException:
    return ValidationException(
        code=code,
        severity=ValidationSeverity.ERROR,
        field=field,
        message=message,
    )
