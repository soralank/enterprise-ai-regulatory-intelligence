from enum import Enum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field


class ValidationSeverity(str, Enum):
    ERROR = "ERROR"


class ValidationCode(str, Enum):
    REQUIRED_ATTRIBUTE_MISSING = "REQUIRED_ATTRIBUTE_MISSING"
    DUPLICATE_SUBMISSION = "DUPLICATE_SUBMISSION"
    UTI_FORMAT_INVALID = "UTI_FORMAT_INVALID"
    UTI_COUNTERPARTY_CONFLICT = "UTI_COUNTERPARTY_CONFLICT"
    COUNTERPARTY_UNKNOWN = "COUNTERPARTY_UNKNOWN"
    COUNTERPARTIES_IDENTICAL = "COUNTERPARTIES_IDENTICAL"
    ASSET_CLASS_INVALID = "ASSET_CLASS_INVALID"
    NOTIONAL_NOT_POSITIVE = "NOTIONAL_NOT_POSITIVE"
    CURRENCY_INVALID = "CURRENCY_INVALID"
    SETTLEMENT_BEFORE_TRADE = "SETTLEMENT_BEFORE_TRADE"


class ValidationException(BaseModel):
    exception_id: str = Field(default_factory=lambda: str(uuid4()))
    code: ValidationCode
    severity: ValidationSeverity
    field: str
    message: str


class TransactionValidationResponse(BaseModel):
    uti: str
    status: Literal["VALID", "INVALID"]
    message: str
    exceptions: list[ValidationException] = Field(default_factory=list)


class UTIGenerationResponse(BaseModel):
    uti: str
