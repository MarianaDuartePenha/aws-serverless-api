"""Adaptadores AWS: DynamoDB e S3.

``boto3`` é importado dentro dos métodos para que os testes locais rodem sem AWS
e sem o SDK instalado. Em produção, a Lambda usa estes adaptadores.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from ..domain.errors import DuplicateOrderError
from ..domain.models import Order, OrderStatus


def validate_object_key(key: str) -> str:
    """Aceita só chaves relativas, sem ``..``, contrabarra ou controle."""
    if not key or len(key) > 512:
        raise ValueError("chave de objeto inválida")
    if key.startswith("/") or "\\" in key:
        raise ValueError("chave de objeto inválida")
    if any(segment in {"", ".", ".."} for segment in key.split("/")):
        raise ValueError("chave de objeto inválida")
    if any(ord(char) < 32 for char in key):
        raise ValueError("chave de objeto inválida")
    return key


class DynamoDbOrderRepository:
    """Pedidos em DynamoDB com escrita condicional (não sobrescreve)."""

    def __init__(self, table_name: str, *, region_name: str | None = None) -> None:
        self._table_name = table_name
        self._region_name = region_name
        self._table: Any | None = None

    def _get_table(self) -> Any:
        if self._table is None:
            import boto3  # import tardio: testes locais não precisam do SDK

            resource = boto3.resource("dynamodb", region_name=self._region_name)
            self._table = resource.Table(self._table_name)
        return self._table

    def save(self, order: Order) -> None:
        from botocore.exceptions import ClientError

        item = {
            "order_id": order.order_id,
            "owner_sub": order.owner_sub,
            "customer_email_masked": order.customer_email_masked,
            "amount_cents": order.amount_cents,
            "status": order.status.value,
            "created_at": order.created_at.isoformat(),
        }
        try:
            self._get_table().put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(order_id)",
            )
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code == "ConditionalCheckFailedException":
                raise DuplicateOrderError(f"pedido {order.order_id} já existe") from exc
            raise

    def get_for_owner(self, order_id: str, owner_sub: str) -> Order | None:
        response = self._get_table().get_item(Key={"order_id": order_id}, ConsistentRead=True)
        item = response.get("Item")
        if item is None or item.get("owner_sub") != owner_sub:
            return None
        return self._to_order(item)

    def list_all(self) -> list[Order]:
        items: list[dict[str, Any]] = []
        kwargs: dict[str, Any] = {}
        while True:
            page = self._get_table().scan(**kwargs)
            items.extend(page.get("Items", []))
            last_key = page.get("LastEvaluatedKey")
            if not last_key:
                break
            kwargs["ExclusiveStartKey"] = last_key
        return [self._to_order(item) for item in items]

    @staticmethod
    def _to_order(item: dict[str, Any]) -> Order:
        return Order(
            order_id=str(item["order_id"]),
            owner_sub=str(item["owner_sub"]),
            customer_email_masked=str(item["customer_email_masked"]),
            amount_cents=int(item["amount_cents"]),
            status=OrderStatus(str(item["status"])),
            created_at=datetime.fromisoformat(str(item["created_at"])),
        )


class S3ObjectStorage:
    """Grava JSON no S3 com criptografia em repouso e prefixo obrigatório."""

    def __init__(
        self,
        bucket: str,
        *,
        prefix: str = "exports/orders/",
        region_name: str | None = None,
        server_side_encryption: str = "AES256",
    ) -> None:
        self._bucket = bucket
        self._prefix = prefix
        self._region_name = region_name
        self._sse = server_side_encryption
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is None:
            import boto3

            self._client = boto3.client("s3", region_name=self._region_name)
        return self._client

    def put_json(self, key: str, payload: dict[str, object]) -> None:
        validate_object_key(key)
        if not key.startswith(self._prefix):
            raise ValueError("chave fora do prefixo permitido")
        self._get_client().put_object(
            Bucket=self._bucket,
            Key=key,
            Body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            ContentType="application/json",
            ServerSideEncryption=self._sse,
        )
