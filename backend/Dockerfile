# rfa-backend: one image for api, worker, scheduler, migrate and the CLI (ADR-01 modular monolith).
# Build from the repository root:  docker build -f backend/Dockerfile -t rfa-backend .
ARG PYTHON_IMAGE=python:3.13.18-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.32

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python3 \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src/backend
# Dependencies first (cached until the lock file changes), then the project itself.
COPY contracts /src/contracts
COPY backend/pyproject.toml backend/uv.lock ./
# BUILD_CA (optional build secret) lets the build trust a TLS-intercepting proxy without baking it in.
RUN --mount=type=secret,id=build_ca \
    if [ -s /run/secrets/build_ca ]; then export SSL_CERT_FILE=/run/secrets/build_ca; fi; \
    uv sync --frozen --no-dev --no-install-project --no-install-package rfa-contracts
COPY backend/README.md* backend/alembic.ini ./
COPY backend/rfa ./rfa
COPY backend/migrations ./migrations
RUN --mount=type=secret,id=build_ca \
    if [ -s /run/secrets/build_ca ]; then export SSL_CERT_FILE=/run/secrets/build_ca; fi; \
    uv sync --frozen --no-dev --no-editable

FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="rfa-backend" \
      org.opencontainers.image.description="RFA API, worker, scheduler and CLI" \
      org.opencontainers.image.source="https://github.com/<owner>/rfa"
RUN groupadd --system --gid 10001 rfa \
 && useradd --system --uid 10001 --gid rfa --home-dir /srv/rfa --no-create-home --shell /usr/sbin/nologin rfa \
 && mkdir -p /srv/rfa/artifacts /srv/backups \
 && chown -R rfa:rfa /srv/rfa /srv/backups
COPY --from=build /opt/venv /opt/venv
COPY backend/alembic.ini /opt/rfa/alembic.ini
COPY backend/migrations /opt/rfa/migrations
COPY deploy/db/bootstrap.sql /opt/rfa/bootstrap.sql
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    RFA_ALEMBIC_INI=/opt/rfa/alembic.ini \
    RFA_SECRETS_DIR=/run/secrets
USER rfa
WORKDIR /srv/rfa
EXPOSE 8000 9101 9102
CMD ["rfa", "api"]
