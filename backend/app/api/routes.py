
from fastapi import APIRouter, Depends, HTTPException, Request, status

from backend.agents.investigation_agent import InvestigationAgent
from backend.app.schemas.investigation import InvestigationResult
from backend.app.schemas.transaction import (
    TransactionBatchInput,
    TransactionInput,
    TransactionPreviewResponse,
)
from backend.app.schemas.validation import (
    TransactionValidationResponse,
    UTIGenerationResponse,
)
from backend.app.services.investigation_dependencies import (
    get_investigation_agent,
    get_investigation_repository,
)
from backend.app.services.investigation_repository import InvestigationRepository
from backend.app.services.llm_provider import (
    LLMConfigurationError,
    LLMProviderError,
)
from backend.app.services.validation import validate_transactions
from backend.app.services.uti_generation import (
    UTIGenerationRateLimitExceeded,
    generate_uti,
)
from backend.workflows.investigation_graph import (
    InvestigationOutputValidationError,
    InvestigationRetriesExhausted,
    ValidatedExceptionNotFound,
)

router = APIRouter(prefix="/api/v1", tags=["Transactions"])


@router.post(
    "/transactions/preview",
    response_model=TransactionPreviewResponse,
    status_code=status.HTTP_200_OK,
)
def preview_transaction(
    transaction: TransactionInput,
    repository: InvestigationRepository = Depends(get_investigation_repository),
) -> TransactionPreviewResponse:
    result = validate_transactions([transaction])[0]
    _persist_exceptions([transaction], [result], repository)
    return result


@router.post(
    "/transactions/validate",
    response_model=list[TransactionValidationResponse],
    status_code=status.HTTP_200_OK,
)
def validate_transaction_batch(
    batch: TransactionBatchInput,
    repository: InvestigationRepository = Depends(get_investigation_repository),
) -> list[TransactionValidationResponse]:
    results = validate_transactions(batch.transactions)
    _persist_exceptions(batch.transactions, results, repository)
    return results


@router.post(
    "/exceptions/{exception_id}/investigate",
    response_model=InvestigationResult,
    status_code=status.HTTP_201_CREATED,
    tags=["Investigations"],
)
def investigate_exception(
    exception_id: str,
    agent: InvestigationAgent = Depends(get_investigation_agent),
) -> InvestigationResult:
    try:
        return agent.investigate(exception_id)
    except ValidatedExceptionNotFound as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Validated exception was not found.",
        ) from error
    except LLMConfigurationError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    except (
        LLMProviderError,
        InvestigationRetriesExhausted,
        InvestigationOutputValidationError,
    ) as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error),
        ) from error


@router.get(
    "/investigations/{investigation_id}",
    response_model=InvestigationResult,
    tags=["Investigations"],
)
def get_investigation(
    investigation_id: str,
    repository: InvestigationRepository = Depends(get_investigation_repository),
) -> InvestigationResult:
    result = repository.get_investigation(investigation_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investigation was not found.",
        )
    return result


@router.post(
    "/utis/generate",
    response_model=UTIGenerationResponse,
    status_code=status.HTTP_201_CREATED,
)
def generate_transaction_uti(request: Request) -> UTIGenerationResponse:
    if request.client is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Client address is unavailable.",
        )

    try:
        uti = generate_uti(request.client.host)
    except UTIGenerationRateLimitExceeded as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="UTI generation is limited to five requests per hour per IP.",
            headers={"Retry-After": str(error.retry_after_seconds)},
        ) from error

    return UTIGenerationResponse(uti=uti)


def _persist_exceptions(
    transactions: list[TransactionInput],
    results: list[TransactionValidationResponse],
    repository: InvestigationRepository,
) -> None:
    repository.save_validation_results(transactions, results)
