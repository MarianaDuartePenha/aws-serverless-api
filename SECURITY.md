# Política de Segurança — aws-serverless-api

## Versões suportadas

| Versão | Suporte |
|--------|---------|
| 1.0.x  | ✅       |

## Como reportar uma vulnerabilidade

- Canal: `security@loja01.example` (fictício, deste portfólio).
- Confirmação de recebimento em até **2 dias úteis**.
- Correção de falha crítica em até **7 dias**; demais em até **30 dias**.
- Disclosure coordenada em **90 dias** ou antes, por acordo.
- Não abra issue pública com detalhe explorável.

## Modelo de ameaças (STRIDE)

| Ameaça | Cenário neste serviço | Controle | Onde está |
|---|---|---|---|
| Spoofing | Chamar a API sem token ou com token de outra aplicação | JWT authorizer (issuer/audience) + `sub` obrigatório no handler | `interfaces/http.py`, `template.yaml` |
| Tampering | Enviar `internal_cost_cents` ou outro campo no corpo | `extra="forbid"` → 422 | `interfaces/http.py` |
| Tampering | Sobrescrever pedido existente | `ConditionExpression=attribute_not_exists` | `infrastructure/aws.py` |
| Repudiation | Negar uma criação de pedido | `X-Request-ID` validado e devolvido; CloudWatch/CloudTrail | `interfaces/http.py`, `template.yaml` |
| Information disclosure | Ler pedido de outro usuário (BOLA/IDOR) | `get_for_owner(id, sub)` → 404 para recurso alheio | `application/use_cases.py` |
| Information disclosure | E-mail completo em banco/log/resposta | mascaramento no domínio (`m***@loja01.example`) | `domain/privacy.py` |
| Information disclosure | Bucket de exportação público | Block Public Access (4 flags), AES256, política TLS-only | `template.yaml` |
| Denial of service | Corpo gigante ou JSON profundo | limite de 8 KB + validação Pydantic; throttle do API Gateway | `interfaces/http.py`, `config.py` |
| Elevation of privilege | Usuário sem `orders:write` criar pedido | escopo por rota; `admin` explícito | `interfaces/http.py` |
| Elevation of privilege | Função com `s3:*`/`dynamodb:*` | IAM com ações e ARNs exatos, por função | `template.yaml` |

## Controles implementados

- [x] JWT authorizer no API Gateway + `sub` obrigatório — `interfaces/http.py`
- [x] Escopo por rota (`orders:read`, `orders:write`) — `interfaces/http.py`
- [x] Ownership via `sub` do token; 404 para pedido alheio — `application/use_cases.py`
- [x] `extra="forbid"` e limites de campo — `interfaces/http.py`
- [x] Limite de corpo configurável — `config.py`
- [x] E-mail mascarado no domínio — `domain/privacy.py`
- [x] Escrita condicional no DynamoDB (sem overwrite) — `infrastructure/aws.py`
- [x] Chave S3 validada e restrita ao prefixo — `infrastructure/aws.py`
- [x] Criptografia S3 (AES256) e chave S3 com SSE no `put_object` — `infrastructure/aws.py`, `template.yaml`
- [x] Bucket privado, versionado, ownership enforced, expiração — `template.yaml`
- [x] Política que nega `aws:SecureTransport=false` — `template.yaml`
- [x] DynamoDB com SSE, PITR e proteção contra exclusão — `template.yaml`
- [x] IAM de menor privilégio por função — `template.yaml`
- [x] Erros genéricos e headers de segurança — `interfaces/http.py`
- [x] Container Lambda non-root — `Dockerfile`
- [x] Testes de segurança do template no CI — `tests/unit/test_template_security.py`

## Dados tratados

| Dado | Classificação | Onde | Retenção |
|---|---|---|---|
| `order_id` | Interno | DynamoDB | enquanto o pedido existir |
| `owner_sub` | Interno (identificador opaco) | DynamoDB | junto ao pedido |
| `customer_email_masked` | Pessoal (mascarado) | DynamoDB, exportação S3 | junto ao pedido/exportação |
| `amount_cents` | Interno/financeiro | DynamoDB, exportação S3 | junto ao pedido |
| E-mail completo | Pessoal | **nunca** persistido, logado ou devolvido | — |
| Token JWT | Credencial | cliente | TTL definido pelo emissor |

Nenhum dado de cartão (PAN/CVV) é tratado por este serviço.

## Limites conhecidos

- O token é emitido por um provedor externo; este repositório não implementa emissão,
  revogação nem rotação de chave.
- Sem WAF nem rate limit por rota no template; em produção, adicionar AWS WAF e throttle
  no stage do API Gateway.
- O job de exportação não tem DLQ: falha é retentada pelo agendador; adicionar
  `DeadLetterConfig` e alarme em produção.
- Exportações contêm e-mail mascarado e valores; o bucket é privado, mas o dado ainda é
  pessoal. Retenção de 90 dias via lifecycle.
- `Scan` é aceitável para exportação diária de baixo volume; em escala, usar índice/stream.

## Verificação local

```bash
pip install -e ".[dev]"
ruff check src tests
mypy src
bandit -r src -ll
pip-audit
pytest
```

O job de CI `quality` roda tudo acima; o job `docker` constrói a imagem Lambda e a
escaneia com Trivy (falha em HIGH/CRITICAL).
