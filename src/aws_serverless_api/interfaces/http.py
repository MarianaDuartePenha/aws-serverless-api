"""Interface HTTP para API Gateway (payload v2, com fallback v1).

Responsabilidades: autenticar/autorizar, validar entrada, chamar o caso de uso e
devolver uma resposta JSON com headers de segurança. Nenhum detalhe interno
(stack, SQL, nome de tabela) vaza para o cliente.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import uuid
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from ..application.use_cases import CreateOrder, ExportOrders, GetOrder
from ..config import Settings
from ..domain.errors import (
    BadRequestError,
    DuplicateOrderError,
    ForbiddenError,
    NotFoundError,
    PayloadTooLargeError,
    UnauthorizedError,
)
from ..domain.models import Order

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

_SECURITY_HEADERS = {
    "Content-Type": "application/json; charset=utf-8",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


class CreateOrderRequest(BaseModel):
    """Entrada do POST /orders. Campos extras são rejeitados (anti mass assignment)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    customer_email: str = Field(min_length=3, max_length=254)
    amount_cents: int = Field(gt=0, le=100_000_000)

    @field_validator("customer_email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        if not _EMAIL_RE.match(value):
            raise ValueError("e-mail inválido")
        return value.lower()


def _headers(event: dict[str, Any]) -> dict[str, str]:
    raw = event.get("headers") or {}
    return {str(key).lower(): str(value) for key, value in raw.items()}


def _request_id(event: dict[str, Any]) -> str:
    candidate = _headers(event).get("x-request-id", "")
    if _REQUEST_ID_RE.match(candidate):
        return candidate
    return uuid.uuid4().hex


def _method(event: dict[str, Any]) -> str:
    request_context = event.get("requestContext") or {}
    http = request_context.get("http") or {}
    return str(http.get("method") or event.get("httpMethod") or "").upper()


def _path(event: dict[str, Any]) -> str:
    return str(event.get("rawPath") or event.get("path") or "/")


def _claims(event: dict[str, Any]) -> dict[str, Any]:
    request_context = event.get("requestContext") or {}
    authorizer = request_context.get("authorizer") or {}
    jwt = authorizer.get("jwt") or {}
    claims = jwt.get("claims")
    if claims is None:
        claims = authorizer.get("claims")
    return claims if isinstance(claims, dict) else {}


def _subject(claims: dict[str, Any]) -> str:
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.strip():
        raise UnauthorizedError("token sem identificação")
    return subject.strip()


def _scopes(claims: dict[str, Any]) -> set[str]:
    raw = claims.get("scope") or claims.get("scopes") or ""
    if isinstance(raw, str):
        return {item for item in raw.split() if item}
    if isinstance(raw, list):
        return {str(item) for item in raw}
    return set()


def _require_scope(claims: dict[str, Any], required: str) -> None:
    scopes = _scopes(claims)
    if "admin" in scopes or required in scopes:
        return
    raise ForbiddenError("escopo insuficiente")


def _parse_json(event: dict[str, Any], max_body_bytes: int) -> dict[str, Any]:
    raw = event.get("body")
    if raw is None or raw == "":
        raise BadRequestError("corpo ausente")
    if event.get("isBase64Encoded"):
        try:
            raw = base64.b64decode(raw, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
            raise BadRequestError("corpo inválido") from exc
    if len(raw.encode("utf-8")) > max_body_bytes:
        raise PayloadTooLargeError("corpo excede o limite")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BadRequestError("JSON inválido") from exc
    if not isinstance(data, dict):
        raise BadRequestError("JSON precisa ser um objeto")
    return data


def _order_body(order: Order) -> dict[str, object]:
    return {
        "order_id": order.order_id,
        "customer_email": order.customer_email_masked,
        "amount_cents": order.amount_cents,
        "status": order.status.value,
        "created_at": order.created_at.isoformat(),
    }


def _response(status: int, body: dict[str, object], request_id: str) -> dict[str, Any]:
    headers = dict(_SECURITY_HEADERS)
    headers["X-Request-ID"] = request_id
    return {
        "statusCode": status,
        "headers": headers,
        "body": json.dumps(body, ensure_ascii=False),
        "isBase64Encoded": False,
    }


def _error(status: int, code: str, request_id: str) -> dict[str, Any]:
    return _response(status, {"error": code, "request_id": request_id}, request_id)


def create_handler(
    settings: Settings,
    create_order: CreateOrder,
    get_order: GetOrder,
) -> Callable[[dict[str, Any], Any], dict[str, Any]]:
    """Monta o handler HTTP (uma closure por container)."""

    def handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
        request_id = _request_id(event)
        try:
            method = _method(event)
            path = _path(event)

            if method == "GET" and path == "/health":
                return _response(200, {"status": "ok"}, request_id)

            if path == "/orders" and method == "POST":
                claims = _claims(event)
                subject = _subject(claims)
                _require_scope(claims, "orders:write")
                payload = _parse_json(event, settings.max_body_bytes)
                request = CreateOrderRequest.model_validate(payload)
                order = create_order.execute(subject, request.customer_email, request.amount_cents)
                return _response(201, _order_body(order), request_id)

            if path.startswith("/orders/") and method == "GET":
                claims = _claims(event)
                subject = _subject(claims)
                _require_scope(claims, "orders:read")
                order_id = path[len("/orders/") :].strip("/")
                if not order_id or "/" in order_id:
                    raise NotFoundError("pedido não encontrado")
                order = get_order.execute(order_id, subject)
                return _response(200, _order_body(order), request_id)

            if path == "/orders" or path.startswith("/orders/"):
                return _error(405, "method_not_allowed", request_id)

            return _error(404, "not_found", request_id)

        except UnauthorizedError:
            return _error(401, "unauthorized", request_id)
        except ForbiddenError:
            return _error(403, "forbidden", request_id)
        except NotFoundError:
            return _error(404, "not_found", request_id)
        except DuplicateOrderError:
            return _error(409, "duplicate_order", request_id)
        except PayloadTooLargeError:
            return _error(413, "payload_too_large", request_id)
        except BadRequestError:
            return _error(400, "bad_request", request_id)
        except ValidationError as exc:
            fields = sorted({str(error["loc"][-1]) for error in exc.errors() if error.get("loc")})
            return _response(
                422,
                {"error": "invalid_request", "fields": fields, "request_id": request_id},
                request_id,
            )
        except ValueError:
            return _error(422, "invalid_request", request_id)
        except Exception:  # noqa: BLE001 - nunca vaza detalhe interno ao cliente
            return _error(500, "internal_error", request_id)

    return handler


def create_export_handler(
    export_orders: ExportOrders,
) -> Callable[[dict[str, Any], Any], dict[str, Any]]:
    """Handler do job agendado: exporta pedidos para o S3."""

    def handler(_event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
        report = export_orders.execute()
        return {"exported": report.key, "count": report.count}

    return handler
