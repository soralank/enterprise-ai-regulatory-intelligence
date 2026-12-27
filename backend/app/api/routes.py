
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import AwareDatetime

from backend.agents.investigation_agent import InvestigationAgent
from backend.app.schemas.dashboard import DashboardSummaryResponse
from backend.app.schemas.exceptions import ExceptionListResponse
from backend.app.schemas.investigation import InvestigationResult
from backend.app.schemas.knowledge import (
    KnowledgeDocumentDetailResponse,
    KnowledgeDocumentListResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
)
from backend.app.schemas.transaction import (
    TransactionBatchInput,
    TransactionInput,
    TransactionPreviewResponse,
)
from backend.app.schemas.validation import (
    TransactionValidationResponse,
    UTIGenerationResponse,
)
from backend.app.services.dashboard_dependencies import (
    get_dashboard_service,
)
from backend.app.services.dashboard_service import (
    DashboardDateRangeError,
    DashboardService,
)
from backend.app.services.exception_list_service import ExceptionListService
from backend.app.services.investigation_dependencies import (
    get_exception_list_service,
    get_investigation_agent,
    get_investigation_repository,
    get_transaction_validation_service,
)
from backend.app.services.investigation_repository import InvestigationRepository
from backend.app.services.knowledge_base_service import KnowledgeBaseService
from backend.app.services.knowledge_dependencies import (
    get_knowledge_base_service,
)
from backend.app.services.llm_provider import (
    LLMConfigurationError,
    LLMProviderError,
)
from backend.app.services.transaction_validation_service import (
    TransactionValidationService,
)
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


@router.get(
    "/dashboard/summary",
    response_model=DashboardSummaryResponse,
    summary="Get operations dashboard summary",
    tags=["Dashboard"],
)
def get_dashboard_summary(
    from_: AwareDatetime | None = Query(default=None, alias="from"),
    to: AwareDatetime | None = Query(default=None),
    recent_limit: int = Query(default=10, ge=1, le=50),
    dashboard_service: DashboardService = Depends(get_dashboard_service),
) -> DashboardSummaryResponse:
    try:
        return dashboard_service.get_summary(
            start_at=from_,
            end_at=to,
            recent_limit=recent_limit,
        )
    except DashboardDateRangeError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error


@router.get(
    "/knowledge/documents",
    response_model=KnowledgeDocumentListResponse,
    summary="List knowledge documents",
    tags=["Knowledge Base"],
)
def list_knowledge_documents(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    knowledge_service: KnowledgeBaseService = Depends(
        get_knowledge_base_service
    ),
) -> KnowledgeDocumentListResponse:
    return knowledge_service.list_documents(
        page=page,
        page_size=page_size,
    )


@router.get(
    "/knowledge/documents/{document_id}",
    response_model=KnowledgeDocumentDetailResponse,
    summary="Get a knowledge document and its chunks",
    tags=["Knowledge Base"],
)
def get_knowledge_document(
    document_id: int,
    chunk_page: int = Query(default=1, ge=1),
    chunk_page_size: int = Query(default=50, ge=1, le=100),
    knowledge_service: KnowledgeBaseService = Depends(
        get_knowledge_base_service
    ),
) -> KnowledgeDocumentDetailResponse:
    document = knowledge_service.get_document(
        document_id=document_id,
        chunk_page=chunk_page,
        chunk_page_size=chunk_page_size,
    )
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Knowledge document was not found.",
        )
    return document


@router.post(
    "/knowledge/search",
    response_model=KnowledgeSearchResponse,
    summary="Search the knowledge corpus",
    tags=["Knowledge Base"],
)
def search_knowledge(
    request: KnowledgeSearchRequest,
    knowledge_service: KnowledgeBaseService = Depends(
        get_knowledge_base_service
    ),
) -> KnowledgeSearchResponse:
    return knowledge_service.search(request)


@router.get(
    "/exceptions",
    response_model=ExceptionListResponse,
    summary="List persisted exceptions",
    description=(
        "Returns one item per message error, ordered by created_at descending. "
        "NOT_RECORDED means no related investigation result is persisted; it "
        "does not distinguish an unattempted investigation from a failed attempt."
    ),
    tags=["Investigations"],
)
def list_exceptions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    error_code: str | None = Query(
        default=None,
        min_length=1,
        max_length=100,
        description="Exact match against the persisted error code.",
    ),
    severity: str | None = Query(
        default=None,
        min_length=1,
        max_length=16,
        description="Exact match against the persisted severity.",
    ),
    investigation_status: str | None = Query(
        default=None,
        min_length=1,
        max_length=20,
        description=(
            "Exact match against the latest persisted status, or NOT_RECORDED "
            "when the exception has no persisted investigation."
        ),
    ),
    exception_list_service: ExceptionListService = Depends(
        get_exception_list_service
    ),
) -> ExceptionListResponse:
    return exception_list_service.list_exceptions(
        page=page,
        page_size=page_size,
        error_code=error_code,
        severity=severity,
        investigation_status=investigation_status,
    )


@router.post(
    "/transactions/preview",
    response_model=TransactionPreviewResponse,
    status_code=status.HTTP_200_OK,
)
def preview_transaction(
    transaction: TransactionInput,
    validation_service: TransactionValidationService = Depends(
        get_transaction_validation_service
    ),
) -> TransactionPreviewResponse:
    return validation_service.validate_and_persist([transaction])[0]


@router.post(
    "/transactions/validate",
    response_model=list[TransactionValidationResponse],
    status_code=status.HTTP_200_OK,
)
def validate_transaction_batch(
    batch: TransactionBatchInput,
    validation_service: TransactionValidationService = Depends(
        get_transaction_validation_service
    ),
) -> list[TransactionValidationResponse]:
    return validation_service.validate_and_persist(batch.transactions)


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
