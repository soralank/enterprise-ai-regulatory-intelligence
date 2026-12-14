
from fastapi import APIRouter, HTTPException, Request, status

from backend.app.schemas.transaction import (
    TransactionBatchInput,
    TransactionInput,
    TransactionPreviewResponse,
)
from backend.app.schemas.validation import (
    TransactionValidationResponse,
    UTIGenerationResponse,
)
from backend.app.services.validation import validate_transactions
from backend.app.services.uti_generation import (
    UTIGenerationRateLimitExceeded,
    generate_uti,
)

router = APIRouter(prefix="/api/v1", tags=["Transactions"])


@router.post(
    "/transactions/preview",
    response_model=TransactionPreviewResponse,
    status_code=status.HTTP_200_OK,
)
def preview_transaction(
    transaction: TransactionInput,
) -> TransactionPreviewResponse:
    return validate_transactions([transaction])[0]


@router.post(
    "/transactions/validate",
    response_model=list[TransactionValidationResponse],
    status_code=status.HTTP_200_OK,
)
def validate_transaction_batch(
    batch: TransactionBatchInput,
) -> list[TransactionValidationResponse]:
    return validate_transactions(batch.transactions)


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
