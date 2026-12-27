from backend.app.schemas.transaction import TransactionInput
from backend.app.schemas.validation import TransactionValidationResponse
from backend.app.services.transaction_validation_service import (
    TransactionValidationService,
)


class RecordingRepository:
    def __init__(self) -> None:
        self.transactions: list[TransactionInput] | None = None
        self.results: list[TransactionValidationResponse] | None = None

    def save_validation_results(
        self,
        transactions: list[TransactionInput],
        results: list[TransactionValidationResponse],
    ) -> None:
        self.transactions = transactions
        self.results = results


def make_transaction(uti: str, notional_amount: int) -> TransactionInput:
    return TransactionInput.model_validate(
        {
            "uti": uti,
            "reporting_entity": "ENTITY-1",
            "counterparty_id": "CP-1",
            "other_counterparty_id": "CP-2",
            "responsible_submitting_entity": "ENTITY-1",
            "instrument_type": "SWAP",
            "asset_class": "IR",
            "trade_timestamp": "2026-12-01",
            "settlement_date": "2026-12-02",
            "notional_amount": notional_amount,
            "currency": "USD",
            "direction": "BUY",
            "source_system": "TEST",
        }
    )


def test_validate_and_persist_returns_and_persists_same_results() -> None:
    repository = RecordingRepository()
    service = TransactionValidationService(repository)
    transactions = [
        make_transaction("TXNVALID1", 100),
        make_transaction("TXNINVALID1", 0),
    ]

    results = service.validate_and_persist(transactions)

    assert [result.status for result in results] == ["VALID", "INVALID"]
    assert results[1].exceptions[0].code.value == "NOTIONAL_NOT_POSITIVE"
    assert repository.transactions is transactions
    assert repository.results is results
