# Modelo de Segurança — aws-serverless-api

## 1. Classificação dos dados

| Dado | Classificação | Onde vive | Controle |
|---|---|---|---|
| `order_id` | Interno | DynamoDB | PK, sem significado pessoal |
| `owner_sub` | Interno | DynamoDB | identificador opaco do token |
| `amount_cents` | Interno/financeiro | DynamoDB, S3 | acesso só pelas funções |
| `customer_email_masked` | Pessoal (mascarado) | DynamoDB, S3 | `m***@loja01.example` |
| E-mail completo | Pessoal | **não armazenado pela aplicação** | mascarado antes de persistir |
| JWT | Credencial | cliente | TTL do emissor; não logado |
| Logs | Interno | CloudWatch | sem corpo, sem e-mail, sem token |

## 2. Fronteira de confiança

```
Internet ──► API Gateway ──► Lambda ──► DynamoDB
             (JWT)          (valida)     (SSE, PITR)

EventBridge ──► Lambda export ──► S3 (privado, AES256, TLS)
```

- A **entrada** (headers, corpo, path) é hostil: limite de tamanho, JSON estrito,
  Pydantic `extra="forbid"`, `sub`/escopo do token.
- O **token** é validado pelo API Gateway (issuer/audience) e reforçado no handler
  (`sub` presente, escopo correto).
- O **DynamoDB e o S3** estão fora da VPC por padrão; o acesso é só pelas roles das
  funções, com ações e ARNs específicos.
- O **bucket** é uma fronteira de dados: mesmo sendo privado, contém dado pessoal
  mascarado e valores financeiros.

## 3. Controles por arquivo

| Controle | Arquivo |
|---|---|
| JWT authorizer e rotas | `template.yaml` (`OrdersApi`, `Events`) |
| `sub` e escopo por rota | `interfaces/http.py` (`_subject`, `_require_scope`) |
| `extra="forbid"` e limites | `interfaces/http.py` (`CreateOrderRequest`) |
| Limite de corpo | `interfaces/http.py`, `config.py` |
| Ownership (anti-BOLA) | `application/use_cases.py` (`GetOrder`) |
| E-mail mascarado | `domain/privacy.py` |
| Escrita condicional | `infrastructure/aws.py` (`DynamoDbOrderRepository.save`) |
| Chave S3 restrita | `infrastructure/aws.py` (`validate_object_key`) |
| Criptografia S3 | `infrastructure/aws.py`, `template.yaml` |
| Bucket privado e TLS-only | `template.yaml` (`ExportsBucket`, `ExportsBucketPolicy`) |
| Menor privilégio IAM | `template.yaml` (`Policies`) |
| Erros sem detalhe | `interfaces/http.py` |
| Container non-root | `Dockerfile` |

## 4. Segredos

- Não há segredo de aplicação no repositório.
- O issuer/audience do JWT são parâmetros do template, não segredos.
- Credenciais da Lambda vêm da **role de execução** (STS), nunca de variável estática.
- `.env` no `.gitignore`; `.env.example` só com valores falsos.
- Nenhuma chave de acesso de longa duração (`AKIA...`) no código.

## 5. Ameaças residuais

- **Token comprometido**: sem revogação local; mitigar com TTL curto no emissor e
  detecção de uso anômalo.
- **Sem WAF/throttle por rota**: adicionar AWS WAF e `DefaultRouteSettings` de throttle
  no stage em produção.
- **Exportação sem DLQ**: falha é retentada no próximo dia; adicionar DLQ e alarme.
- **Scan**: adequado ao volume do laboratório; em escala, usar DynamoDB Streams/índice.
- **Upload manual no bucket**: o caso de incidente em `docs/INCIDENT_RESPONSE.md` mostra
  que o bucket pode receber arquivo fora da aplicação. Em produção, restringir `PutObject`
  ao prefixo `exports/orders/` e à role de exportação.

## 6. Não objetivo

- Não emite nem revoga tokens (usa provedor externo).
- Não processa dados de cartão (PCI DSS).
- Não substitui um WAF, um SIEM ou um processo de DLP.
- Não é multi-região.
