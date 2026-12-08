# syntax=docker/dockerfile:1
# Imagem de container para AWS Lambda (mesmo handler do template SAM).
FROM public.ecr.aws/lambda/python:3.12

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[aws]" \
    && groupadd --system app \
    && useradd --system --gid app --home-dir /tmp app \
    && chown -R app:app /var/task /tmp

# Roda como não-root também no container da Lambda.
USER app

CMD ["aws_serverless_api.main.handler"]
