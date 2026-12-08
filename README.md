# aws-serverless-api — pedidos serverless da `loja_01`

API serverless do e-commerce fictício **`loja_01`**: **Lambda + API Gateway HTTP API +
DynamoDB + S3**, provisionada por **SAM**, com **IAM de menor privilégio**, bucket
privado e criptografia em repouso. Os testes de segurança leem o próprio template e
falham se o bucket ficar público ou se uma permissão virar curinga.

![CI](https://github.com/MarianaDuartePenha/aws-serverless-api/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.12-blue)
![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-green)

## O problema

Serverless é fácil de subir e fácil de errar: papel da Lambda com `s3:*`, bucket que
nasce público, e-mail do cliente no log, `amount_cents` aceito do corpo sem validação,
e um `GET /orders/{id}` que devolve o pedido de qualquer pessoa. Em pagamentos, cada um
desses erros é um incidente.

## A solução

Uma API de pedidos com autenticação delegada ao **JWT authorizer** do API Gateway and
defesa em profundidade no handler: `sub` obrigatório, escopo por rota, `extra="forbid"`,
limite de corpo, e-mail mascarado, `404` para pedido de outro dono e resposta de erro sem
detalhe interno. O **S3** guarda só exportações de conciliação, em bucket privado,
versionado, criptografado e com política que nega HTTP sem TLS.

![arquitetura](docs/architecture.svg)

## Arquitetura

```
Cliente ──► API Gateway (JWT authorizer)
              │
              ├── POST /orders      ──► OrdersFunction ──► DynamoDB (PutItem)
              ├── GET  /orders/{id} ──► OrdersFunction ──► DynamoDB (GetItem)
              └── GET  /health      ──► público

EventBridge (03:00 UTC) ──► ExportFunction ──► DynamoDB (Scan) ──► S3 (PutObject)
```

```
src/aws_serverless_api/
  domain/            Order, OrderStatus, mascaramento de e-mail, erros
  application/       portas (OrderRepository, ObjectStorage, Clock) + casos de uso
  infrastructure/    DynamoDB, S3, memória, relógio
  interfaces/http.py handler do API Gateway + handler do job de exportação
  config.py          settings por ambiente (LOJA01_AWS_*)
  main.py            composition root (backend=memory | aws)
template.yaml        SAM: API, funções, tabela, bucket, políticas IAM
```

Regra: `interfaces → application → domain`; `infrastructure` implementa as portas.
`domain` não importa `boto3`, `pydantic` nem o SDK da AWS.

## Como rodar localmente (sem AWS)

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env
pytest
```

Por padrão `BACKEND=memory`: o handler usa repositório e storage em memória. Para
exercitar o handler manualmente:

```python
from aws_serverless_api.main import handler

event = {
    "rawPath": "/orders",
    "headers": {},
    "body": '{"customer_email": "maria@loja01.example", "amount_cents": 4990}',
    "requestContext": {
        "http": {"method": "POST"},
        "authorizer": {"jwt": {"claims": {"sub": "user-a", "scope": "orders:write"}}},
    },
}
print(handler(event))
```

## Deploy na AWS (SAM)

```bash
sam build
sam deploy --guided \
  --parameter-overrides StageName=dev \
    JwtIssuer=https://auth.loja01.example JwtAudience=loja01-api
```

O `template.yaml` cria:

| Recurso | Configuração de segurança |
|---|---|
| `OrdersTable` (DynamoDB) | SSE habilitado, PITR, proteção contra exclusão, billing on-demand |
| `ExportsBucket` (S3) | Block Public Access (4 flags), AES256, versionamento, ownership enforced, expiração em 90 dias |
| `ExportsBucketPolicy` | nega `s3:*` quando `aws:SecureTransport=false` |
| `OrdersFunction` | só `dynamodb:PutItem/GetItem` + logs; sem S3, sem Scan |
| `ExportFunction` | só `dynamodb:Scan` + `s3:PutObject` no prefixo de exportação + logs |
| `OrdersApi` | JWT authorizer por padrão; `/health` público |

## Rotas

| Método | Rota | Auth | Escopo | Resposta |
|---|---|---|---|---|
| POST | `/orders` | JWT | `orders:write` | 201 com e-mail mascarado |
| GET | `/orders/{order_id}` | JWT | `orders:read` | 200 se for do dono; 404 se não |
| GET | `/health` | público | — | 200 `{"status":"ok"}` |

Status: `400` JSON inválido, `401` sem token, `403` sem escopo, `404` rota/pedido,
`405` método, `409` pedido duplicado, `413` corpo grande, `422` validação, `500` genérico.

## Testes

```bash
pytest
```

- **73 testes**, **93,59% de cobertura** (gate de 88%).
- `tests/unit/` cobre domínio, repositórios, adaptadores AWS com SDK falso, configuração
  e **segurança do template SAM**.
- `tests/integration/` cobre o handler ponta a ponta: BOLA, escopos, validação, limite de
  corpo, base64, request id, erros sem vazamento e o job de exportação.

Provas de segurança:

| Garantia | Teste |
|---|---|
| Bucket sem acesso público | `test_bucket_blocks_all_public_access` |
| Bucket criptografado e versionado | `test_bucket_is_encrypted_versioned_and_owner_enforced` |
| Política nega HTTP sem TLS | `test_bucket_policy_denies_insecure_transport` |
| IAM sem `*` / `serviço:*` | `test_no_lambda_policy_uses_wildcard_action_or_resource` |
| Menor privilégio por função | `test_orders_function_has_least_privilege` |
| BOLA bloqueado (404) | `test_other_user_cannot_read_order` |
| Mass assignment bloqueado (422) | `test_extra_field_is_422_and_echoes_only_field_name` |
| Erro interno não vaza detalhe | `test_unexpected_error_is_500_without_detail` |

## Decisões técnicas

- **IAM escrito à mão, não `*`**: cada função recebe só as ações que usa, no ARN exato.
- **Dono vem do token (`sub`)**: o corpo não decide de quem é o pedido; `GET` filtra por
  dono e devolve `404` para recurso alheio.
- **E-mail só mascarado**: o domínio guarda `m***@loja01.example`; o e-mail completo não
  é persistido nem logado.
- **`extra="forbid"`**: mass assignment vira `422`; a resposta lista só o nome do campo.
- **Handler puro**: a Lambda é uma função Python testável sem AWS; `boto3` é importado
  dentro dos adaptadores.
- **Security tests do template**: o IaC é verificado no CI, não só revisado.

## Segurança

- JWT validado pelo API Gateway (issuer/audience) + checagem de `sub`/escopo no handler.
- Limite de corpo (8 KB por padrão) e validação Pydantic com limites.
- Headers de segurança, `X-Request-ID` validado e propagado, erros genéricos.
- Bucket privado, criptografado, versionado e com TLS obrigatório.
- Container Lambda roda como usuário não-root.
- CI: `ruff`, `mypy`, `pytest`, `bandit`, `pip-audit` e Trivy.

- [`SECURITY.md`](SECURITY.md) — STRIDE e limites.
- [`docs/SECURITY_MODEL.md`](docs/SECURITY_MODEL.md) — dados, fronteiras e IAM.
- [`docs/INCIDENT_RESPONSE.md`](docs/INCIDENT_RESPONSE.md) — incidente de bucket S3
  público, com linha do tempo.

## English summary

Serverless orders API for the fictional store `loja_01`, built with SAM: Lambda behind
an API Gateway HTTP API with a JWT authorizer, DynamoDB for orders and a private,
encrypted, versioned S3 bucket for nightly exports. Ownership comes from the token
(`sub`), foreign orders return 404, e-mail is stored masked, request bodies are capped
and validated with `extra="forbid"`, and IAM policies use exact actions and ARNs with no
wildcards. 73 tests include executable checks of the SAM template (no public bucket, no
`*` action) and reach 93.59% coverage.
