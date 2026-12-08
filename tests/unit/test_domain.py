"""Testes de domínio: invariantes do pedido e mascaramento de e-mail."""

from __future__ import annotations

from datetime import datetime

import pytest

from aws_serverless_api.domain.models import Order, OrderStatus
from aws_serverless_api.domain.privacy import mask_email

from ..conftest import NOW, make_order


def test_mask_email() -> None:
    assert mask_email("Maria.Silva@Loja01.Example") == "m***@loja01.example"


@pytest.mark.parametrize("email", ["", "sem-arroba", "@loja01.example", "maria@"])
def test_mask_email_rejects_invalid(email: str) -> None:
    with pytest.raises(ValueError):
        mask_email(email)


def test_order_is_valid_and_owned() -> None:
    order = make_order(owner_sub="user-a")
    assert order.is_owned_by("user-a") is True
    assert order.is_owned_by("user-b") is False
    assert order.status is OrderStatus.CREATED


@pytest.mark.parametrize(
    "factory",
    [
        lambda: Order("", "u", "m***@loja01.example", 1, OrderStatus.CREATED, NOW),
        lambda: Order("o" * 81, "u", "m***@loja01.example", 1, OrderStatus.CREATED, NOW),
        lambda: Order("o", "", "m***@loja01.example", 1, OrderStatus.CREATED, NOW),
        lambda: Order("o", "u", "sem-arroba", 1, OrderStatus.CREATED, NOW),
        lambda: Order("o", "u", "m***@loja01.example", 0, OrderStatus.CREATED, NOW),
        lambda: Order(
            "o", "u", "m***@loja01.example", 1, OrderStatus.CREATED, datetime(2026, 1, 1)
        ),
    ],
)
def test_order_rejects_invalid(factory: object) -> None:
    with pytest.raises(ValueError):
        factory()  # type: ignore[operator]
