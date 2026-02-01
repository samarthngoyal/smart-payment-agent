from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Literal, Optional

Status = Literal["SUCCESS", "FAIL"]

class PaymentEvent(BaseModel):
    ts: float = Field(..., description="Unix timestamp seconds")
    txn_id: str
    merchant_id: str
    amount: float

    issuer: str
    payment_method: Literal["CARD", "UPI", "WALLET", "NETBANKING"]
    route: Literal["route_A", "route_B"]

    latency_ms: int
    status: Status
    error_code: Optional[str] = None
    retry_count: int = 0
