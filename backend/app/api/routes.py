
from fastapi import APIRouter, status

from backend.app.schemas.transaction import (
    TransactionInput,
    TransactionPreviewResponse,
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
    """
    Validate the transaction's request structure.

    This endpoint does not persist data or perform
    regulatory business validation yet.
    """

    return TransactionPreviewResponse(
        uti=transaction.uti,
        status="SCHEMA_VALID",
        message=(
            "Transaction passed structural validation. "
            "Business validation is not implemented yet."
        ),
    )
