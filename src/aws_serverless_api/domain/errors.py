"""Erros de domínio e de aplicação."""

from __future__ import annotations


class DomainError(Exception):
    """Erro base do domínio/aplicação."""


class NotFoundError(DomainError):
    """Recurso inexistente ou de outro dono (não revela a diferença)."""


class DuplicateOrderError(DomainError):
    """Pedido já existe."""


class UnauthorizedError(DomainError):
    """Token ausente ou inválido."""


class ForbiddenError(DomainError):
    """Token válido sem o escopo necessário."""


class BadRequestError(DomainError):
    """Requisição malformada."""


class PayloadTooLargeError(DomainError):
    """Corpo acima do limite permitido."""


class StorageError(DomainError):
    """Falha no adaptador de armazenamento externo."""
