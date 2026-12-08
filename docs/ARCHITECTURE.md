# Arquitetura — aws-serverless-api

## Camadas

```
interfaces/http.py         handler HTTP (API Gateway) + handler de exportação
application/
  ports.py                 OrderRepository, ObjectStorage, Clock
  use_cases.py             CreateOrder, GetOrder, ExportOrders
domain/
  models.py                Order, OrderStatus
  privacy.py               mask_email
  errors.py                NotFound, DuplicateOrder, Unauthorized, Forbidden, ...
infrastructure/
  aws.py                   DynamoDbOrderRepository, S3ObjectStorage
  memory.py                InMemoryOrderRepository, InMemoryObjectStorage
  clock.py                 SystemClock
config.py                  Settings (LOJA01_AWS_*)
main.py                    composition root e handlers da Lambda
template.yaml              SAM (API, funções, tabela, bucket, IAM)
```

Regra: `interfaces → application → domain`. `infrastructure` implementa portas de
`application`. `domain` não importa `boto3`, `pydantic` nem `os`.

## Fluxo de criação

```
POST /orders
  API Gateway:
    - valida o JWT (issuer/audience) e rejeita sem token
  handler:
    - request_id (header validado ou uuid)
    - claims["sub"] (401 se ausente)
    - escopo orders:write (403 se faltar)
    - limite de corpo (413) + JSON (400) + Pydantic extra=forbid (422)
    - mask_email(customer_email)
  CreateOrder:
    - monta Order(owner_sub=sub, email mascarado, status=created)
    - repository.save (PutItem condicional; 409 se já existir)
  resposta 201 com {order_id, customer_email mascarado, amount_cents, status, created_at}
```

O `owner_sub` **nunca** vem do corpo: é o `sub` do token. É isso que impede alguém de
criar um pedido em nome de outro.

## Fluxo de leitura (anti-BOLA)

```
GET /orders/{order_id}
  sub = claims["sub"]; escopo orders:read
  GetOrder.execute(order_id, sub)
    get_for_owner(order_id, sub)
      item existe e owner_sub == sub → 200
      item não existe OU owner_sub != sub → NotFoundError → 404
```

O `404` para recurso alheio evita confirmar a existência do ID (enumeração).

## Fluxo de exportação

```
EventBridge (cron 03:00 UTC)
  ExportFunction (export_handler)
    ExportOrders.execute()
      list_all()                     # Scan paginado
      payload = {exported_at, count, orders[...]}
      storage.put_json("exports/orders/YYYY-MM-DD/orders.json", payload)
        valida a chave (sem .., \ ou controle)
        exige prefixo exports/orders/
        PutObject com ContentType application/json e SSE AES256
```

A exportação é derivada: se falhar, o pedido continua íntegro e o job roda de novo no dia
seguinte.

## Modelo de dados (DynamoDB)

| Atributo | Tipo | Papel |
|---|---|---|
| `order_id` (PK) | S | identificador do pedido |
| `owner_sub` | S | dono (claim `sub`), usado no filtro de leitura |
| `customer_email_masked` | S | e-mail mascarado |
| `amount_cents` | N | valor em centavos |
| `status` | S | `created` |
| `created_at` | S | ISO-8601 UTC |

O `put_item` usa `ConditionExpression=attribute_not_exists(order_id)`: um pedido nunca é
sobrescrito.

## IAM (menor privilégio)

| Função | Ações | Recurso |
|---|---|---|
| `OrdersFunction` | `dynamodb:PutItem`, `dynamodb:GetItem` | ARN da tabela |
| `OrdersFunction` | `logs:CreateLogStream`, `logs:PutLogEvents` | log group da função |
| `ExportFunction` | `dynamodb:Scan` | ARN da tabela |
| `ExportFunction` | `s3:PutObject` | `${bucket}/${prefix}*` |
| `ExportFunction` | `logs:CreateLogStream`, `logs:PutLogEvents` | log group da função |

Nenhuma função pode deletar, atualizar ou ler fora do necessário. O teste
`test_no_lambda_policy_uses_wildcard_action_or_resource` falha se um `*` aparecer.

## Por que SAM

SAM é CloudFormation com atalhos para Lambda/API Gateway, então o template é auditável e
testável como dado. Os testes de `tests/unit/test_template_security.py` carregam o YAML e
verificam bucket privado, criptografia, TLS obrigatório, PITR e ausência de curingas —
transformando configuração de nuvem em teste de regressão.
