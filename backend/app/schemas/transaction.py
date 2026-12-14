
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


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

    trade_timestamp: date
    settlement_date: date

    notional_amount: Decimal
    currency: str
    direction: str

    source_system: str


class TransactionPreviewResponse(BaseModel):
    uti: str
    status: str
    message: str
