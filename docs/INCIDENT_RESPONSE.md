# Resposta a Incidentes — aws-serverless-api

Plano para **exposição do bucket de exportações** da `loja_01` (S3), com dados de pedidos
e, no pior caso, um arquivo manual com e-mail completo.

## 1. Classificação

| Severidade | Critério |
|---|---|
| **S1** | Dado pessoal completo (e-mail/CPF) ou dado de cartão exposto, com download confirmado |
| **S2** | Dado pessoal mascarado + valores financeiros expostos, ou exposição provável |
| **S3** | Bucket/política incorreta sem evidência de acesso |
| **S4** | Configuração bloqueada por teste/Config, sem dado real |

## 2. Detecção

Sinais:

- **GuardDuty**: `Policy:S3/BucketPublicAccessGranted` ou `Policy:S3/BucketPublicAccessGranted` variantes.
- **AWS Config**: regra `s3-bucket-public-read-prohibited` / `s3-bucket-public-write-prohibited` em `NON_COMPLIANT`.
- **S3 server access logs**: requisições `REST.GET.OBJECT` com `Requester` anônimo.
- **CloudTrail**: `PutBucketPolicy` / `DeletePublicAccessBlock` por um principal inesperado.

Consulta no CloudWatch Logs Insights (CloudTrail):

```
fields @timestamp, eventName, requestParameters.bucketName, userIdentity.arn, sourceIPAddress
| filter eventName in ["PutBucketPolicy", "PutBucketAcl", "DeletePublicAccessBlock", "PutPublicAccessBlock"]
| sort @timestamp desc
| limit 100
```

Consulta nos access logs do S3:

```
fields @timestamp, request_uri, remote_ip, requester, operation, status
| filter bucket = "loja01-order-exports" and operation = "REST.GET.OBJECT" and requester = "-"
| stats count() by remote_ip
```

## 3. Contenção (primeiros 15 minutos)

1. **Restaurar o Block Public Access** imediatamente:
   ```bash
   aws s3api put-public-access-block \
     --bucket loja01-order-exports \
     --public-access-block-configuration \
     BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
   ```
2. **Remover a política pública** e salvar a política anterior como evidência:
   ```bash
   aws s3api get-bucket-policy --bucket loja01-order-exports > evidencia/politica-antes.json
   aws s3api delete-bucket-policy --bucket loja01-order-exports
   ```
3. **Desabilitar/rotacionar** chaves de longa duração que tocaram o bucket; revisar a role
   de exportação.
4. **Não apagar** objetos, access logs ou CloudTrail: exportar para conta de log imutável.
5. Se houver arquivo com e-mail completo, restringir o objeto e copiá-lo para quarentena
   antes de qualquer remoção.

## 4. Erradicação e recuperação

- Corrigir a causa (política pública, upload manual, role excessiva).
- Reaplicar o template SAM com Block Public Access, TLS-only e IAM por prefixo.
- Revogar URLs pré-assinadas ativas e credenciais comprometidas.
- Confirmar com AWS Config e com o teste de template (`pytest tests/unit/test_template_security.py`).
- Validar que o bucket só aceita `PutObject` da role de exportação no prefixo
  `exports/orders/`.

## 5. Evidências e forense

- Exportar **CloudTrail** do período (`lookup-events`) e os **S3 server access logs**.
- Copiar para bucket com **Object Lock** e calcular `sha256sum` de cada arquivo.
- Registrar: janela temporal, nº de `GET` anônimos, IPs, objetos baixados, campos expostos.
- Guardar a política anterior, o diff do template e o `request_id` das execuções.
- Nunca colar PII em ticket/chat; referenciar por `order_id`/objeto.

## 6. Notificação (LGPD art. 48)

| Conteúdo exposto | ANPD | Titulares |
|---|---|---|
| E-mail completo + nome/CPF | Sim | Sim |
| E-mail mascarado + valor do pedido | Avaliar (risco baixo) | Avaliar |
| Somente IDs/valores sem PII | Não | Não |

- Prazo: **até 3 dias úteis** (Resolução CD/ANPD nº 15/2024) a partir do conhecimento.
- Quem decide: controlador, com orientação do DPO (`dpo@loja01.example`).
- Registrar a decisão e a justificativa mesmo quando não houver comunicação.

## 7. Comunicação

> Assunto: Comunicado de segurança — loja_01
>
> Prezado(a) cliente, em 07/12/2026 identificamos que um arquivo de conciliação ficou
> acessível por uma configuração incorreta no armazenamento. Bloqueamos o acesso,
> preservamos as evidências, corrigimos a permissão e ampliamos os testes de
> configuração. Não solicitamos senha, código ou pagamento por e-mail. Dúvidas:
> privacidade@loja01.example. DPO: dpo@loja01.example.

## 8. Pós-incidente

- RCA sem culpa em até 5 dias úteis.
- Ações: Config rules obrigatórias, bloqueio de upload manual fora do prefixo, alarme
  para `GetObject` anônimo, teste de template no CI, revisão de roles.
- Métricas: MTTD, MTTR, nº de objetos/registros expostos, recorrência.

## 9. Exemplo narrado (loja_01)

**T+0 — detecção (07/12/2026, 08:40 UTC).** O GuardDuty emite
`Policy:S3/BucketPublicAccessGranted` para `loja01-order-exports`. O AWS Config marca a
regra `s3-bucket-public-read-prohibited` como `NON_COMPLIANT` no mesmo minuto.

**T+5min — contenção.** O plantonista aplica `put-public-access-block` com as quatro
flags, salva a política anterior em `evidencia/politica-antes.json` e remove a política
pública. O acesso anônimo para imediatamente.

**T+18min — escopo.** Os access logs mostram **214 downloads** de
`clientes_2026-11-30.csv.gz` por **19 IPs em 4 países** em 36 horas. O arquivo foi
colocado manualmente por um analista de conciliação e contém e-mail completo e valor de
pedido — não veio da aplicação, que só grava e-mail mascarado. **Severidade S1.**

**T+30min — erradicação.** A role do analista perde `s3:PutObject` no bucket; o upload
passa a ser feito por um job que grava somente em `exports/orders/` com SSE. As
credenciais usadas são rotacionadas. O arquivo é movido para quarentena com hash.

**T+45min — evidência.** CloudTrail e access logs são copiados para um bucket com Object
Lock; `sha256sum` de cada arquivo entra no checklist. Nada é apagado antes da cópia.

**T+2h — notificação.** O DPO decide comunicar ANPD e titulares em até 3 dias úteis, com
o texto do §7, porque havia e-mail completo associado a pedidos. O jurídico registra a
decisão no `registro-incidente`.

**T+5 dias — RCA.** Causa raiz: upload manual fora do fluxo da aplicação em um bucket que
permitia política pública. Ações: (1) bucket policy exige `aws:SecureTransport` e prefixo;
(2) Config rules obrigatórias; (3) alarme para `GET` anônimo; (4) novo teste no CI que
falha se `PublicAccessBlockConfiguration` não tiver as quatro flags. O teste
`test_bucket_blocks_all_public_access` cobre a regressão.
