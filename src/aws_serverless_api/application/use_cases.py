"""Casos de uso: criar pedido, buscar pedido do dono e exportar para o S3."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass

from ..domain.errors import NotFoundError
from ..domain.models import Order, OrderStatus
from ..domain.privacy import mask_email
from .ports import Clock, ObjectStorage, OrderRepository


class CreateOrder:
    """Cria um pedido com dono vindo do token e e-mail já mascarado."""

    def __init__(
        self,
        repository: OrderRepository,
        clock: Clock,
        *,
        id_factory: Callable[[], str] | None = None,
    ) -> None:
        self._repository = repository
        self._clock = clock
        self._id_factory = id_factory or (lambda: f"ord_{uuid.uuid4().hex}")

    def execute(self, owner_sub: str, customer_email: str, amount_cents: int) -> Order:
        order = Order(
            order_id=self._id_factory(),
            owner_sub=owner_sub,
            customer_email_masked=mask_email(customer_email),
            amount_cents=amount_cents,
            status=OrderStatus.CREATED,
            created_at=self._clock.now(),
        )
        self._repository.save(order)
        return order


class GetOrder:
    """Busca pedido garantindo que pertence ao dono autenticado."""

    def __init__(self, repository: OrderRepository) -> None:
        self._repository = repository

    def execute(self, order_id: str, owner_sub: str) -> Order:
        order = self._repository.get_for_owner(order_id, owner_sub)
        if order is None:
            # 404 para pedido alheio também: não confirma a existência do ID.
            raise NotFoundError("pedido não encontrado")
        return order


@dataclass(frozen=True, slots=True)
class ExportReport:
    key: str
    count: int


class ExportOrders:
    """Exporta todos os pedidos para o S3 (job agendado de conciliação)."""

    def __init__(
        self,
        repository: OrderRepository,
        storage: ObjectStorage,
        clock: Clock,
        *,
        prefix: str = "exports/orders/",
    ) -> None:
        self._repository = repository
        self._storage = storage
        self._clock = clock
        self._prefix = prefix

    def execute(self) -> ExportReport:
        now = self._clock.now()
        orders = sorted(self._repository.list_all(), key=lambda item: item.created_at)
        payload = {
            "exported_at": now.isoformat(),
            "count": len(orders),
            "orders": [self._to_dict(order) for order in orders],
        }
        key = f"{self._prefix}{now.date().isoformat()}/orders.json"
        self._storage.put_json(key, payload)
        return ExportReport(key=key, count=len(orders))

    @staticmethod
    def _to_dict(order: Order) -> dict[str, object]:
        return {
            "order_id": order.order_id,
            "customer_email_masked": order.customer_email_masked,
            "amount_cents": order.amount_cents,
            "status": order.status.value,
            "created_at": order.created_at.isoformat(),
        }
