"""Portas da aplicação (interfaces implementadas pela infraestrutura)."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from ..domain.models import Order


class OrderRepository(Protocol):
    def save(self, order: Order) -> None: ...

    def get_for_owner(self, order_id: str, owner_sub: str) -> Order | None: ...

    def list_all(self) -> list[Order]: ...


class ObjectStorage(Protocol):
    def put_json(self, key: str, payload: dict[str, object]) -> None: ...


class Clock(Protocol):
    def now(self) -> datetime: ...
