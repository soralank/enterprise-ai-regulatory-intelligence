
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.validation import TransactionValidationResponse


class TransactionInput(BaseModel):
    """
    Input model for synthetic regulatory-style transactions.

    This validates the structure and data types.
    Business validation will be implemented separately.
    """

    model_config = ConfigDict(extra="forbid")

    uti: str
    reporting_entity: str
    counterparty_id: str
    other_counterparty_id: str
    responsible_submitting_entity: str
    instrument_type: str
    asset_class: str

    trade_timestamp: date
    settlement_date: date

    notional_amount: Decimal
    currency: str
    direction: str

    source_system: str


TransactionPreviewResponse = TransactionValidationResponse


class TransactionBatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transactions: list[TransactionInput] = Field(min_length=1)
