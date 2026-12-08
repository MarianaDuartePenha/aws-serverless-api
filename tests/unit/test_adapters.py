"""Testes dos adaptadores: memória, DynamoDB e S3 com SDK falso."""

from __future__ import annotations

import json

import pytest

from aws_serverless_api.domain.errors import DuplicateOrderError
from aws_serverless_api.infrastructure.aws import (
    DynamoDbOrderRepository,
    S3ObjectStorage,
    validate_object_key,
)
from aws_serverless_api.infrastructure.memory import (
    InMemoryObjectStorage,
    InMemoryOrderRepository,
)

from ..conftest import FakeAws, make_order

pytestmark = pytest.mark.unit


# --- Memória ---------------------------------------------------------------


def test_in_memory_repository() -> None:
    repository = InMemoryOrderRepository()
    order = make_order()
    repository.save(order)

    assert repository.get_for_owner("ord_001", "user-a") == order
    assert repository.get_for_owner("ord_001", "user-b") is None
    assert repository.get_for_owner("inexistente", "user-a") is None
    assert repository.list_all() == [order]


def test_in_memory_repository_rejects_duplicate() -> None:
    repository = InMemoryOrderRepository()
    repository.save(make_order())
    with pytest.raises(DuplicateOrderError):
        repository.save(make_order())


def test_in_memory_object_storage_is_isolated_copy() -> None:
    storage = InMemoryObjectStorage()
    payload: dict[str, object] = {"count": 1}
    storage.put_json("exports/orders/2026-01-01/orders.json", payload)
    payload["count"] = 99
    assert storage.objects["exports/orders/2026-01-01/orders.json"] == {"count": 1}


# --- DynamoDB com SDK falso ------------------------------------------------


def test_dynamodb_repository_roundtrip(aws: FakeAws) -> None:
    repository = DynamoDbOrderRepository("loja01-orders")
    repository.save(make_order("ord_001"))
    repository.save(make_order("ord_002"))

    found = repository.get_for_owner("ord_001", "user-a")
    assert found is not None
    assert found.amount_cents == 4_990
    assert repository.get_for_owner("ord_001", "user-b") is None
    assert repository.get_for_owner("nao-existe", "user-a") is None

    # Duas páginas: exercita a paginação do scan.
    assert {item.order_id for item in repository.list_all()} == {"ord_001", "ord_002"}


def test_dynamodb_repository_rejects_duplicate(aws: FakeAws) -> None:
    repository = DynamoDbOrderRepository("loja01-orders")
    repository.save(make_order())
    with pytest.raises(DuplicateOrderError):
        repository.save(make_order())


# --- S3 com SDK falso ------------------------------------------------------


def test_s3_put_json_uses_encryption(aws: FakeAws) -> None:
    storage = S3ObjectStorage("loja01-exports", prefix="exports/orders/")
    storage.put_json("exports/orders/2026-01-01/orders.json", {"count": 2})

    put = aws.s3.puts[0]
    assert put["Bucket"] == "loja01-exports"
    assert put["ContentType"] == "application/json"
    assert put["ServerSideEncryption"] == "AES256"
    assert json.loads(put["Body"]) == {"count": 2}


def test_s3_rejects_key_outside_prefix(aws: FakeAws) -> None:
    storage = S3ObjectStorage("loja01-exports", prefix="exports/orders/")
    with pytest.raises(ValueError):
        storage.put_json("outro/prefixo/orders.json", {"count": 0})
    assert aws.s3.puts == []


@pytest.mark.parametrize(
    "key",
    [
        "",
        "/absoluto",
        "a\\b",
        "a/../b",
        "a//b",
        "a/./b",
        "a/\x00/b",
        "a" * 513,
    ],
)
def test_validate_object_key_rejects_unsafe(key: str) -> None:
    with pytest.raises(ValueError):
        validate_object_key(key)


def test_validate_object_key_accepts_relative() -> None:
    assert validate_object_key("exports/orders/2026-01-01/orders.json") == (
        "exports/orders/2026-01-01/orders.json"
    )
