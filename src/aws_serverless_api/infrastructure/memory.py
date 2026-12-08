"""Adaptadores em memória: testes locais sem AWS."""

from __future__ import annotations

import copy

from ..domain.errors import DuplicateOrderError
from ..domain.models import Order


class InMemoryOrderRepository:
    """Repositório de pedidos em memória (didático)."""

    def __init__(self) -> None:
        self._items: dict[str, Order] = {}

    def save(self, order: Order) -> None:
        if order.order_id in self._items:
            raise DuplicateOrderError(f"pedido {order.order_id} já existe")
        self._items[order.order_id] = order

    def get_for_owner(self, order_id: str, owner_sub: str) -> Order | None:
        found = self._items.get(order_id)
        if found is None or not found.is_owned_by(owner_sub):
            return None
        return found

    def list_all(self) -> list[Order]:
        return list(self._items.values())


class InMemoryObjectStorage:
    """Armazenamento de objetos em memória, com trilha do que foi gravado."""

    def __init__(self) -> None:
        self.objects: dict[str, dict[str, object]] = {}

    def put_json(self, key: str, payload: dict[str, object]) -> None:
        self.objects[key] = copy.deepcopy(payload)
