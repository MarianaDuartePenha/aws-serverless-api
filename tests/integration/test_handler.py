"""Integração: handler HTTP e handler de exportação com adaptadores em memória."""

from __future__ import annotations

import base64
import json

import pytest

from aws_serverless_api.application.use_cases import CreateOrder
from aws_serverless_api.interfaces.http import create_handler

from ..conftest import (
    FakeClock,
    FakeContainer,
    api_event,
    build_settings,
    claims,
)

pytestmark = pytest.mark.integration


def _body(**payload: object) -> str:
    return json.dumps(payload)


def _create(
    container: FakeContainer,
    *,
    sub: str = "user-a",
    amount: int = 4_990,
    email: str = "maria.silva@loja01.example",
    scope: str = "orders:read orders:write",
) -> dict[str, object]:
    response = container.http(
        api_event(
            "POST",
            "/orders",
            body=_body(customer_email=email, amount_cents=amount),
            claims=claims(sub, scope),
        )
    )
    assert response["statusCode"] == 201, response
    return json.loads(response["body"])


# --- Fluxo feliz -----------------------------------------------------------


def test_create_order_returns_masked_email(container: FakeContainer) -> None:
    body = _create(container)
    assert body["customer_email"] == "m***@loja01.example"
    assert body["amount_cents"] == 4_990
    assert body["status"] == "created"
    assert "maria.silva" not in json.dumps(body)

    stored = container.repository.get_for_owner(str(body["order_id"]), "user-a")
    assert stored is not None
    assert stored.customer_email_masked == "m***@loja01.example"


def test_get_own_order(container: FakeContainer) -> None:
    created = _create(container)
    response = container.http(
        api_event(
            "GET",
            f"/orders/{created['order_id']}",
            claims=claims("user-a", "orders:read"),
        )
    )
    assert response["statusCode"] == 200
    assert json.loads(response["body"])["order_id"] == created["order_id"]


def test_health_is_public_and_has_security_headers(container: FakeContainer) -> None:
    response = container.http(api_event("GET", "/health"))
    assert response["statusCode"] == 200
    headers = response["headers"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Cache-Control"] == "no-store"
    assert "default-src 'none'" in headers["Content-Security-Policy"]


# --- BOLA / autorização ----------------------------------------------------


def test_other_user_cannot_read_order(container: FakeContainer) -> None:
    created = _create(container, sub="user-a")
    response = container.http(
        api_event(
            "GET",
            f"/orders/{created['order_id']}",
            claims=claims("user-b", "orders:read"),
        )
    )
    assert response["statusCode"] == 404
    assert "user-a" not in response["body"]


def test_missing_token_is_401(container: FakeContainer) -> None:
    response = container.http(
        api_event("POST", "/orders", body=_body(customer_email="a@b.co", amount_cents=1))
    )
    assert response["statusCode"] == 401


def test_missing_scope_is_403(container: FakeContainer) -> None:
    response = container.http(
        api_event(
            "POST",
            "/orders",
            body=_body(customer_email="a@b.co", amount_cents=1),
            claims=claims("user-a", "orders:read"),
        )
    )
    assert response["statusCode"] == 403


def test_admin_bypasses_scope(container: FakeContainer) -> None:
    response = container.http(
        api_event(
            "POST",
            "/orders",
            body=_body(customer_email="a@b.co", amount_cents=1),
            claims=claims("admin", "admin"),
        )
    )
    assert response["statusCode"] == 201


def test_token_without_sub_is_401(container: FakeContainer) -> None:
    response = container.http(
        api_event(
            "POST",
            "/orders",
            body=_body(customer_email="a@b.co", amount_cents=1),
            claims={"scope": "orders:write"},
        )
    )
    assert response["statusCode"] == 401


# --- Validação -------------------------------------------------------------


def test_extra_field_is_422_and_echoes_only_field_name(container: FakeContainer) -> None:
    response = container.http(
        api_event(
            "POST",
            "/orders",
            body=_body(
                customer_email="maria@loja01.example",
                amount_cents=100,
                internal_cost_cents=1,
            ),
            claims=claims(),
        )
    )
    assert response["statusCode"] == 422
    body = json.loads(response["body"])
    assert body["fields"] == ["internal_cost_cents"]
    assert "maria@loja01.example" not in response["body"]


def test_invalid_email_is_422(container: FakeContainer) -> None:
    response = container.http(
        api_event(
            "POST",
            "/orders",
            body=_body(customer_email="sem-arroba", amount_cents=100),
            claims=claims(),
        )
    )
    assert response["statusCode"] == 422


def test_zero_amount_is_422(container: FakeContainer) -> None:
    response = container.http(
        api_event(
            "POST",
            "/orders",
            body=_body(customer_email="maria@loja01.example", amount_cents=0),
            claims=claims(),
        )
    )
    assert response["statusCode"] == 422


def test_missing_body_is_400(container: FakeContainer) -> None:
    response = container.http(api_event("POST", "/orders", claims=claims()))
    assert response["statusCode"] == 400


def test_invalid_json_is_400(container: FakeContainer) -> None:
    response = container.http(api_event("POST", "/orders", body="{nao-json", claims=claims()))
    assert response["statusCode"] == 400


def test_json_array_is_400(container: FakeContainer) -> None:
    response = container.http(api_event("POST", "/orders", body="[]", claims=claims()))
    assert response["statusCode"] == 400


def test_payload_too_large_is_413() -> None:
    container = FakeContainer(build_settings(max_body_bytes=1024))
    huge = "a" * 2000
    response = container.http(
        api_event(
            "POST",
            "/orders",
            body=_body(customer_email=f"{huge}@loja01.example", amount_cents=1),
            claims=claims(),
        )
    )
    assert response["statusCode"] == 413


def test_base64_body_is_accepted(container: FakeContainer) -> None:
    raw = _body(customer_email="maria@loja01.example", amount_cents=100).encode()
    event = api_event("POST", "/orders", claims=claims())
    event["body"] = base64.b64encode(raw).decode()
    event["isBase64Encoded"] = True
    response = container.http(event)
    assert response["statusCode"] == 201


def test_invalid_base64_is_400(container: FakeContainer) -> None:
    event = api_event("POST", "/orders", claims=claims())
    event["body"] = "!!!nao-base64!!!"
    event["isBase64Encoded"] = True
    response = container.http(event)
    assert response["statusCode"] == 400


# --- Rotas e request id ----------------------------------------------------


def test_unknown_route_is_404(container: FakeContainer) -> None:
    assert container.http(api_event("GET", "/nope"))["statusCode"] == 404


def test_wrong_method_is_405(container: FakeContainer) -> None:
    response = container.http(api_event("GET", "/orders", claims=claims()))
    assert response["statusCode"] == 405


def test_valid_request_id_is_preserved(container: FakeContainer) -> None:
    response = container.http(api_event("GET", "/health", headers={"X-Request-ID": "req-12345678"}))
    assert response["headers"]["X-Request-ID"] == "req-12345678"


def test_invalid_request_id_is_replaced(container: FakeContainer) -> None:
    response = container.http(api_event("GET", "/health", headers={"X-Request-ID": "x"}))
    assert response["headers"]["X-Request-ID"] != "x"


def test_api_v1_event_shape_is_supported(container: FakeContainer) -> None:
    event = {
        "httpMethod": "GET",
        "path": "/health",
        "headers": {},
        "requestContext": {"authorizer": {}},
    }
    assert container.http(event)["statusCode"] == 200


def test_v1_authorizer_claims_are_supported(container: FakeContainer) -> None:
    event = {
        "httpMethod": "POST",
        "path": "/orders",
        "headers": {},
        "body": _body(customer_email="maria@loja01.example", amount_cents=100),
        "requestContext": {"authorizer": {"claims": claims("user-a")}},
    }
    assert container.http(event)["statusCode"] == 201


# --- Erros internos e duplicidade -----------------------------------------


class _BrokenCreateOrder:
    def execute(self, *_args: object, **_kwargs: object) -> object:
        raise RuntimeError("detalhe interno que não pode vazar")


def test_unexpected_error_is_500_without_detail(container: FakeContainer) -> None:
    handler = create_handler(
        container.settings,
        _BrokenCreateOrder(),  # type: ignore[arg-type]
        container.get_order,
    )
    response = handler(
        api_event(
            "POST",
            "/orders",
            body=_body(customer_email="maria@loja01.example", amount_cents=100),
            claims=claims(),
        )
    )
    assert response["statusCode"] == 500
    assert "detalhe interno" not in response["body"]
    assert "Traceback" not in response["body"]


def test_duplicate_order_is_409(container: FakeContainer) -> None:
    fixed = CreateOrder(container.repository, FakeClock(), id_factory=lambda: "ord_fixo")
    handler = create_handler(container.settings, fixed, container.get_order)
    event = api_event(
        "POST",
        "/orders",
        body=_body(customer_email="maria@loja01.example", amount_cents=100),
        claims=claims(),
    )
    assert handler(event)["statusCode"] == 201
    assert handler(event)["statusCode"] == 409


# --- Exportação ------------------------------------------------------------


def test_export_writes_to_storage(container: FakeContainer) -> None:
    _create(container, sub="user-a")
    _create(container, sub="user-b")

    result = container.export({}, None)

    assert result["count"] == 2
    key = str(result["exported"])
    assert key.startswith("exports/orders/")
    assert key in container.storage.objects
    payload = container.storage.objects[key]
    assert payload["count"] == 2
    assert all("***@" in str(order["customer_email_masked"]) for order in payload["orders"])


def test_export_with_no_orders(container: FakeContainer) -> None:
    result = container.export({}, None)
    assert result["count"] == 0


def test_composition_root_handlers(monkeypatch: pytest.MonkeyPatch) -> None:
    import aws_serverless_api.main as main_module

    container = FakeContainer(build_settings())
    monkeypatch.setattr(main_module, "_container", container)

    health = main_module.handler(api_event("GET", "/health"), None)
    assert health["statusCode"] == 200

    exported = main_module.export_handler({}, None)
    assert exported["count"] == 0

    # Garante que o container é reaproveitado entre invocações.
    assert main_module._get_container() is container
