
from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import AwareDatetime, BaseModel, Field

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
from backend.app.schemas.submission import (
    SubmissionDetail,
    SubmissionListResponse,
    SubmissionSummary,
)
from backend.app.schemas.validation import (
    TransactionValidationResponse,
    UTIGenerationResponse,
)
from backend.app.core.config import settings
from backend.app.services.dashboard_dependencies import (
    get_dashboard_service,
)
from backend.app.services.dashboard_service import (
    DashboardDateRangeError,
    DashboardService,
)
from backend.app.services.auth_dependencies import (
    get_current_user,
    get_authentication_service,
)
from backend.app.services.authentication import (
    SESSION_COOKIE_NAME,
    AuthenticatedUser,
    AuthenticationService,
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
from backend.app.services.submission_dependencies import (
    get_submission_processing_service,
)
from backend.app.services.submission_processing import (
    SubmissionContentError,
    SubmissionProcessingService,
)
from backend.workflows.investigation_graph import (
    InvestigationOutputValidationError,
    InvestigationRetriesExhausted,
    ValidatedExceptionNotFound,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["Transactions"],
    dependencies=[Depends(get_current_user)],
)
auth_router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])
MAX_UPLOAD_BYTES = settings.submission_max_bytes


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class SessionResponse(BaseModel):
    user_id: str
    email: str
    role: str
    client_id: str
    client_name: str


def _session_response(user: AuthenticatedUser) -> SessionResponse:
    return SessionResponse(
        user_id=user.user_id,
        email=user.email,
        role=user.role,
        client_id=user.client_id,
        client_name=user.client_name,
    )


@auth_router.post("/login", response_model=SessionResponse)
def login(
    payload: LoginRequest,
    response: Response,
    auth: AuthenticationService = Depends(get_authentication_service),
) -> SessionResponse:
    authenticated = auth.login(payload.email, payload.password)
    if authenticated is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email or password is incorrect.",
        )
    token, user = authenticated
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        httponly=True,
        secure=settings.environment.lower() not in {"development", "test"},
        samesite="lax",
        max_age=12 * 60 * 60,
        path="/",
    )
    return _session_response(user)


@auth_router.get("/session", response_model=SessionResponse)
def get_session(
    user: AuthenticatedUser = Depends(get_current_user),
) -> SessionResponse:
    return _session_response(user)


@auth_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    auth: AuthenticationService = Depends(get_authentication_service),
) -> Response:
    auth.logout(request.cookies.get(SESSION_COOKIE_NAME))
    response.delete_cookie(SESSION_COOKIE_NAME, path="/", samesite="lax")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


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
    user: AuthenticatedUser = Depends(get_current_user),
    dashboard_service: DashboardService = Depends(get_dashboard_service),
) -> DashboardSummaryResponse:
    try:
        return dashboard_service.get_summary(
            start_at=from_,
            end_at=to,
            recent_limit=recent_limit,
            client_id=None if user.role == "PLATFORM_ADMIN" else user.client_id,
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
    user: AuthenticatedUser = Depends(get_current_user),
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
        client_id=None if user.role == "PLATFORM_ADMIN" else user.client_id,
    )


@router.post(
    "/transactions/preview",
    response_model=TransactionPreviewResponse,
    status_code=status.HTTP_200_OK,
)
def preview_transaction(
    transaction: TransactionInput,
    user: AuthenticatedUser = Depends(get_current_user),
    validation_service: TransactionValidationService = Depends(
        get_transaction_validation_service
    ),
) -> TransactionPreviewResponse:
    return validation_service.validate_and_persist(
        [transaction],
        client_id=None if user.role == "PLATFORM_ADMIN" else user.client_id,
    )[0]


@router.post(
    "/transactions/validate",
    response_model=list[TransactionValidationResponse],
    status_code=status.HTTP_200_OK,
)
def validate_transaction_batch(
    batch: TransactionBatchInput,
    user: AuthenticatedUser = Depends(get_current_user),
    validation_service: TransactionValidationService = Depends(
        get_transaction_validation_service
    ),
) -> list[TransactionValidationResponse]:
    return validation_service.validate_and_persist(
        batch.transactions,
        client_id=None if user.role == "PLATFORM_ADMIN" else user.client_id,
    )


@router.post(
    "/exceptions/{exception_id}/investigate",
    response_model=InvestigationResult,
    status_code=status.HTTP_201_CREATED,
    tags=["Investigations"],
)
def investigate_exception(
    exception_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    agent: InvestigationAgent = Depends(get_investigation_agent),
    repository: InvestigationRepository = Depends(get_investigation_repository),
) -> InvestigationResult:
    if user.role != "PLATFORM_ADMIN" and repository.get_exception(
        exception_id, client_id=user.client_id
    ) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Validated exception was not found.")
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
    user: AuthenticatedUser = Depends(get_current_user),
    repository: InvestigationRepository = Depends(get_investigation_repository),
) -> InvestigationResult:
    result = repository.get_investigation(
        investigation_id,
        client_id=None if user.role == "PLATFORM_ADMIN" else user.client_id,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Investigation was not found.",
        )
    return result


@router.post(
    "/submissions",
    response_model=SubmissionDetail,
    status_code=status.HTTP_201_CREATED,
    tags=["Submissions"],
)
def create_submission(
    file: UploadFile = File(...),
    user: AuthenticatedUser = Depends(get_current_user),
    submission_service: SubmissionProcessingService = Depends(
        get_submission_processing_service
    ),
) -> SubmissionDetail:
    if user.role == "PLATFORM_ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Choose a client account before submitting transaction files.",
        )

    try:
        chunks = []
        byte_size = 0
        while True:
            chunk = file.file.read(1024 * 1024)
            if not chunk:
                break
            byte_size += len(chunk)
            if byte_size > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="The uploaded file exceeds the configured size limit.",
                )
            chunks.append(chunk)
        return SubmissionDetail.model_validate(
            submission_service.submit_bytes(
                client_id=user.client_id,
                file_name=file.filename or "",
                content=b"".join(chunks),
                source_channel="WEB_PORTAL",
            )
        )
    except SubmissionContentError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    finally:
        file.file.close()


@router.get(
    "/submissions",
    response_model=SubmissionListResponse,
    tags=["Submissions"],
)
def list_submissions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    user: AuthenticatedUser = Depends(get_current_user),
    submission_service: SubmissionProcessingService = Depends(
        get_submission_processing_service
    ),
) -> SubmissionListResponse:
    items, total_count = submission_service.list_submissions(
        client_id=None if user.role == "PLATFORM_ADMIN" else user.client_id,
        page=page,
        page_size=page_size,
    )
    return SubmissionListResponse(
        items=[SubmissionSummary.model_validate(item) for item in items],
        page=page,
        page_size=page_size,
        total_count=total_count,
        total_pages=(total_count + page_size - 1) // page_size,
    )


@router.get(
    "/submissions/{submission_id}",
    response_model=SubmissionDetail,
    tags=["Submissions"],
)
def get_submission(
    submission_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    user: AuthenticatedUser = Depends(get_current_user),
    submission_service: SubmissionProcessingService = Depends(
        get_submission_processing_service
    ),
) -> SubmissionDetail:
    submission = submission_service.get_submission(
        submission_id,
        client_id=None if user.role == "PLATFORM_ADMIN" else user.client_id,
        page=page,
        page_size=page_size,
    )
    if submission is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Submission was not found.",
        )
    return SubmissionDetail.model_validate(submission)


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
