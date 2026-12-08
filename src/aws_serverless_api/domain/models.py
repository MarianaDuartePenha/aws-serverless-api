"""Entidades do domínio de pedidos (puras, sem I/O)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class OrderStatus(StrEnum):
    CREATED = "created"


@dataclass(frozen=True, slots=True)
class Order:
    """Pedido da loja_01.

    O dono é identificado por ``owner_sub`` (claim ``sub`` do token), nunca pelo
    e-mail. O e-mail do cliente só existe mascarado — não guardamos PII completa.
    """

    order_id: str
    owner_sub: str
    customer_email_masked: str
    amount_cents: int
    status: OrderStatus
    created_at: datetime

    def __post_init__(self) -> None:
        if not self.order_id or len(self.order_id) > 80:
            raise ValueError("order_id inválido")
        if not self.owner_sub or len(self.owner_sub) > 120:
            raise ValueError("owner_sub inválido")
        if "@" not in self.customer_email_masked:
            raise ValueError("customer_email_masked inválido")
        if self.amount_cents <= 0:
            raise ValueError("amount_cents deve ser positivo")
        if self.created_at.tzinfo is None:
            raise ValueError("created_at precisa ter timezone")
        if self.status is not OrderStatus.CREATED:
            raise ValueError("status inválido")

    def is_owned_by(self, owner_sub: str) -> bool:
        return self.owner_sub == owner_sub
