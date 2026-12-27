from typing import Protocol

from backend.app.schemas.transaction import TransactionInput
from backend.app.schemas.validation import TransactionValidationResponse
from backend.app.services.validation import validate_transactions


class ValidationResultRepository(Protocol):
    def save_validation_results(
        self,
        transactions: list[TransactionInput],
        results: list[TransactionValidationResponse],
        client_id: str | None = None,
    ) -> None: ...


class TransactionValidationService:
    def __init__(self, repository: ValidationResultRepository) -> None:
        self._repository = repository

    def validate_and_persist(
        self,
        transactions: list[TransactionInput],
        *,
        client_id: str | None = None,
    ) -> list[TransactionValidationResponse]:
        results = validate_transactions(transactions)
        if client_id is None:
            self._repository.save_validation_results(transactions, results)
        else:
            self._repository.save_validation_results(
                transactions, results, client_id=client_id
            )
        return results
