"""Fixtures da API serverless: container em memória e eventos do API Gateway."""

from __future__ import annotations

import sys
import types
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest

from aws_serverless_api.application.use_cases import CreateOrder, ExportOrders, GetOrder
from aws_serverless_api.config import Settings
from aws_serverless_api.domain.models import Order, OrderStatus
from aws_serverless_api.infrastructure.memory import (
    InMemoryObjectStorage,
    InMemoryOrderRepository,
)
from aws_serverless_api.interfaces.http import create_export_handler, create_handler

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, now: datetime = NOW) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now


class FakeContainer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.repository = InMemoryOrderRepository()
        self.storage = InMemoryObjectStorage()
        clock = FakeClock()
        self.create_order = CreateOrder(self.repository, clock)
        self.get_order = GetOrder(self.repository)
        self.export_orders = ExportOrders(
            self.repository, self.storage, clock, prefix=settings.export_prefix
        )
        self.http = create_handler(settings, self.create_order, self.get_order)
        self.export = create_export_handler(self.export_orders)


def build_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "environment": "test",
        "backend": "memory",
        "max_body_bytes": 2048,
        "export_prefix": "exports/orders/",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


def api_event(
    method: str,
    path: str,
    *,
    body: str | None = None,
    claims: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    authorizer: dict[str, Any] = {}
    if claims is not None:
        authorizer = {"jwt": {"claims": claims}}
    return {
        "version": "2.0",
        "rawPath": path,
        "headers": headers or {},
        "body": body,
        "isBase64Encoded": False,
        "requestContext": {
            "http": {"method": method},
            "authorizer": authorizer,
        },
    }


def claims(sub: str = "user-a", scope: str = "orders:read orders:write") -> dict[str, Any]:
    return {"sub": sub, "scope": scope, "iss": "https://auth.loja01.example"}


def make_order(order_id: str = "ord_001", owner_sub: str = "user-a") -> Order:
    return Order(
        order_id=order_id,
        owner_sub=owner_sub,
        customer_email_masked="m***@loja01.example",
        amount_cents=4_990,
        status=OrderStatus.CREATED,
        created_at=NOW,
    )


@pytest.fixture
def container() -> FakeContainer:
    return FakeContainer(build_settings())


# --- Adaptadores AWS falsos (sem boto3 real) --------------------------------


class FakeClientError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeTable:
    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}

    def put_item(self, Item: dict[str, Any], ConditionExpression: str) -> None:
        assert ConditionExpression == "attribute_not_exists(order_id)"
        if Item["order_id"] in self.items:
            raise FakeClientError("ConditionalCheckFailedException")
        self.items[Item["order_id"]] = Item

    def get_item(self, Key: dict[str, Any], ConsistentRead: bool) -> dict[str, Any]:
        assert ConsistentRead is True
        item = self.items.get(Key["order_id"])
        return {"Item": item} if item else {}

    def scan(self, **kwargs: Any) -> dict[str, Any]:
        items = list(self.items.values())
        if len(items) <= 1:
            return {"Items": items}
        if "ExclusiveStartKey" not in kwargs:
            return {
                "Items": [items[0]],
                "LastEvaluatedKey": {"order_id": items[0]["order_id"]},
            }
        start = kwargs["ExclusiveStartKey"]["order_id"]
        return {"Items": [item for item in items if item["order_id"] != start]}


class FakeS3Client:
    def __init__(self) -> None:
        self.puts: list[dict[str, Any]] = []

    def put_object(self, **kwargs: Any) -> None:
        self.puts.append(kwargs)


class FakeAws:
    def __init__(self) -> None:
        self.table = FakeTable()
        self.s3 = FakeS3Client()

    def resource(self, service: str, region_name: str | None = None) -> Any:
        assert service == "dynamodb"
        return types.SimpleNamespace(Table=lambda _name: self.table)

    def client(self, service: str, region_name: str | None = None) -> Any:
        assert service == "s3"
        return self.s3


@pytest.fixture
def aws(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeAws]:
    fake = FakeAws()

    boto3 = types.ModuleType("boto3")
    boto3.resource = fake.resource  # type: ignore[attr-defined]
    boto3.client = fake.client  # type: ignore[attr-defined]

    botocore = types.ModuleType("botocore")
    exceptions = types.ModuleType("botocore.exceptions")
    exceptions.ClientError = FakeClientError  # type: ignore[attr-defined]
    botocore.exceptions = exceptions  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "boto3", boto3)
    monkeypatch.setitem(sys.modules, "botocore", botocore)
    monkeypatch.setitem(sys.modules, "botocore.exceptions", exceptions)
    yield fake
