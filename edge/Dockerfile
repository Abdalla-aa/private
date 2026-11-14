# rfa-edge: nginx with the built single-page app.
# Build from the repository root:  docker build -f edge/Dockerfile -t rfa-edge .
ARG NODE_IMAGE=node:22.23.4-slim
ARG NGINX_IMAGE=nginx:1.30.6-alpine

FROM ${NODE_IMAGE} AS web
ENV PNPM_HOME=/opt/pnpm PATH=/opt/pnpm:$PATH CI=true
# BUILD_CA (optional build secret) lets the build trust a TLS-intercepting proxy without baking it in.
RUN --mount=type=secret,id=build_ca \
    if [ -s /run/secrets/build_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/build_ca; fi; \
    npm install --global --no-fund --no-audit pnpm@10.28.0
WORKDIR /web
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN --mount=type=secret,id=build_ca \
    if [ -s /run/secrets/build_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/build_ca; fi; \
    pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm run build

FROM ${NGINX_IMAGE}
LABEL org.opencontainers.image.title="rfa-edge" \
      org.opencontainers.image.description="RFA edge: TLS, single-page app and reverse proxy"
COPY edge/nginx.conf /etc/nginx/nginx.conf
COPY edge/rfa-proxy.conf /etc/nginx/rfa-proxy.conf
COPY edge/maintenance.html /usr/share/nginx/errors/maintenance.html
COPY --from=web /web/dist /usr/share/nginx/html
EXPOSE 443 8081
CMD ["nginx", "-g", "daemon off;"]
