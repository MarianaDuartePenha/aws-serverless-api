"""Composition root: escolhe adaptadores (memória local ou AWS) e monta handlers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .application.ports import ObjectStorage, OrderRepository
from .application.use_cases import CreateOrder, ExportOrders, GetOrder
from .config import Settings, get_settings
from .infrastructure.aws import DynamoDbOrderRepository, S3ObjectStorage
from .infrastructure.clock import SystemClock
from .infrastructure.memory import InMemoryObjectStorage, InMemoryOrderRepository


@dataclass
class Container:
    settings: Settings
    create_order: CreateOrder
    get_order: GetOrder
    export_orders: ExportOrders


def build_container(settings: Settings | None = None) -> Container:
    resolved = settings or get_settings()
    clock = SystemClock()
    repository: OrderRepository
    storage: ObjectStorage

    if resolved.backend == "aws":
        repository = DynamoDbOrderRepository(resolved.table_name, region_name=resolved.region_name)
        storage = S3ObjectStorage(
            resolved.bucket_name,
            prefix=resolved.export_prefix,
            region_name=resolved.region_name,
        )
    else:
        repository = InMemoryOrderRepository()
        storage = InMemoryObjectStorage()

    return Container(
        settings=resolved,
        create_order=CreateOrder(repository, clock),
        get_order=GetOrder(repository),
        export_orders=ExportOrders(repository, storage, clock, prefix=resolved.export_prefix),
    )


_container: Container | None = None


def _get_container() -> Container:
    global _container
    if _container is None:
        _container = build_container()
    return _container


def handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """Handler HTTP da AWS Lambda (API Gateway)."""
    from .interfaces.http import create_handler

    container = _get_container()
    return create_handler(container.settings, container.create_order, container.get_order)(
        event, context
    )


def export_handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """Handler do job agendado (EventBridge) que exporta pedidos para o S3."""
    from .interfaces.http import create_export_handler

    return create_export_handler(_get_container().export_orders)(event, context)
