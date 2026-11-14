# rfa-forecast: the stateless forecast service (I4), statsmodels only.
# Build from the repository root:  docker build -f forecast/Dockerfile -t rfa-forecast .
ARG PYTHON_IMAGE=python:3.13.18-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.32

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PYTHON=/usr/local/bin/python3 \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src/forecast
COPY contracts /src/contracts
COPY forecast/pyproject.toml forecast/uv.lock ./
# BUILD_CA (optional build secret) lets the build trust a TLS-intercepting proxy without baking it in.
RUN --mount=type=secret,id=build_ca \
    if [ -s /run/secrets/build_ca ]; then export SSL_CERT_FILE=/run/secrets/build_ca; fi; \
    uv sync --frozen --no-dev --no-install-project --no-install-package rfa-contracts
COPY forecast/README.md ./
COPY forecast/rfa_forecast ./rfa_forecast
RUN --mount=type=secret,id=build_ca \
    if [ -s /run/secrets/build_ca ]; then export SSL_CERT_FILE=/run/secrets/build_ca; fi; \
    uv sync --frozen --no-dev --no-editable

FROM ${PYTHON_IMAGE}
LABEL org.opencontainers.image.title="rfa-forecast" \
      org.opencontainers.image.description="RFA forecast service (auto-cv-v2: ETS and seasonal naive)"
RUN groupadd --system --gid 10002 forecast \
 && useradd --system --uid 10002 --gid forecast --no-create-home --shell /usr/sbin/nologin forecast
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 RFA_INTERNAL_TOKEN_FILE=/run/secrets/internal_token
USER forecast
EXPOSE 8100
CMD ["python", "-m", "rfa_forecast"]
