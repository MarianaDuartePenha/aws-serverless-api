# syntax=docker/dockerfile:1
# Imagem de container para AWS Lambda (mesmo handler do template SAM).
FROM public.ecr.aws/lambda/python:3.12

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

COPY pyproject.toml README.md ./
COPY src ./src
# Atualiza os pacotes do Amazon Linux para receber correções de segurança da base.
RUN dnf -y --releasever=latest upgrade \
    && dnf clean all

# A imagem base da Lambda (Amazon Linux) não traz shadow-utils; usamos UID/GID
# numéricos em vez de groupadd/useradd para manter o container non-root.
RUN pip install --no-cache-dir ".[aws]" \
    && chown -R 10001:10001 /var/task /tmp

# Roda como não-root também no container da Lambda.
USER 10001:10001

CMD ["aws_serverless_api.main.handler"]
