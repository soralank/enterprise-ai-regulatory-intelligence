from typing import Protocol

from backend.app.schemas.transaction import TransactionInput
from backend.app.schemas.validation import TransactionValidationResponse
from backend.app.services.validation import validate_transactions


class ValidationResultRepository(Protocol):
    def save_validation_results(
        self,
        transactions: list[TransactionInput],
        results: list[TransactionValidationResponse],
    ) -> None: ...


class TransactionValidationService:
    def __init__(self, repository: ValidationResultRepository) -> None:
        self._repository = repository

    def validate_and_persist(
        self,
        transactions: list[TransactionInput],
    ) -> list[TransactionValidationResponse]:
        results = validate_transactions(transactions)
        self._repository.save_validation_results(transactions, results)
        return results
