"""Configuração da API serverless por ambiente (prefixo ``LOJA01_AWS_``)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LOJA01_AWS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    environment: str = "development"
    backend: Literal["memory", "aws"] = "memory"
    table_name: str = "loja01-orders"
    bucket_name: str = "loja01-order-exports"
    export_prefix: str = "exports/orders/"
    region_name: str | None = None
    max_body_bytes: int = Field(default=8192, ge=1024, le=1_048_576)
    jwt_issuer: str = "https://auth.loja01.example"
    jwt_audience: str = "loja01-api"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @model_validator(mode="after")
    def _production_requires_aws(self) -> Settings:
        if self.is_production and self.backend != "aws":
            raise ValueError("produção exige backend=aws (sem repositório em memória)")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
