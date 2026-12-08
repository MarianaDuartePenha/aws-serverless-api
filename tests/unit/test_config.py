"""Testes da configuração por ambiente."""

from __future__ import annotations

import pytest

from aws_serverless_api.config import Settings, get_settings


def test_defaults() -> None:
    settings = Settings(_env_file=None)
    assert settings.backend == "memory"
    assert settings.environment == "development"
    assert settings.is_production is False


def test_production_requires_aws_backend() -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, environment="production", backend="memory")


def test_production_with_aws_is_allowed() -> None:
    settings = Settings(_env_file=None, environment="production", backend="aws")
    assert settings.is_production is True


@pytest.mark.parametrize("max_body", [1, 2_000_000])
def test_body_limit_is_bounded(max_body: int) -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, max_body_bytes=max_body)


def test_get_settings_is_cached() -> None:
    get_settings.cache_clear()
    assert get_settings() is get_settings()
    get_settings.cache_clear()
