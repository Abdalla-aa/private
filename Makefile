# RFA - common tasks. `make help` lists them.
#   OFFLINE=1   use the stand-in base images from deploy/offline (machines without registry access)
#   PORT=8443   published HTTPS port of the edge (default 443)

SHELL := /bin/bash
.DEFAULT_GOAL := help

PORT ?= 443
BASE_URL ?= https://localhost:$(PORT)
ENV_FILES := $(if $(wildcard .env),--env-file .env) $(if $(OFFLINE),--env-file .env.offline)
COMPOSE := RFA_HTTPS_PORT=$(PORT) docker compose $(ENV_FILES)
TOOLS := $(COMPOSE) --profile tools run --rm tools
PY := backend/.venv/bin/python

.PHONY: help
help: ## show this list
	@grep -hE '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[1m%-16s\033[0m %s\n", $$1, $$2}'

# ------------------------------------------------------------------ Docker stack
.PHONY: secrets standin build up down ps logs seed reembed demo-users smoke check-networks egress-test verify-mac restore-drill host-setup pull-models clean
secrets: ## create ./secrets (random passwords, tokens, self-signed TLS certificate)
	scripts/make-secrets.sh secrets

standin: ## build stand-in base images for machines without registry access (root, debootstrap)
	sudo deploy/offline/build-standin-images.sh

build: ## build the rfa-backend, rfa-forecast and rfa-edge images
	$(COMPOSE) build

up: ## start the stack (db, migrate, api, worker, scheduler, forecast, edge)
	$(COMPOSE) up -d --wait

down: ## stop the stack (data volumes are kept)
	$(COMPOSE) --profile tools --profile monitoring --profile gpu down

ps: ## container status and health
	$(COMPOSE) ps

logs: ## follow the logs of every service
	$(COMPOSE) logs -f --tail=100

seed: ## generate the synthetic exports, ingest them, create the probe account
	$(TOOLS) rfa generate
	$(TOOLS) rfa ingest
	$(TOOLS) rfa create-probe-user

reembed: ## embed the current snapshot again after changing RFA_EMBED_MODE or RFA_EMBED_MODEL (the scheduler also does at start-up)
	$(TOOLS) rfa ingest

demo-users: ## create the demo accounts; passwords go to secrets/demo-accounts.txt (not in prod)
	@umask 077; $(TOOLS) rfa seed-demo --out /tmp/demo-accounts.txt | grep -E '^(analyst|leader|admin)' > secrets/demo-accounts.txt
	@awk '{printf "  %-10s %s\n", $$1, $$2}' secrets/demo-accounts.txt; echo "(passwords in secrets/demo-accounts.txt)"

smoke: ## end-to-end smoke test through the edge (TLS, sign-in, forecast, EN+AR jobs, four-eyes, audit)
	$(PY) scripts/smoke.py --base-url $(BASE_URL) --accounts secrets/demo-accounts.txt --ca secrets/certs/tls.crt

check-networks: ## verify container network membership against the architecture (F.3)
	python3 scripts/check_networks.py

egress-test: ## from inside every running container, check that the internet is unreachable (F.3)
	RFA_HTTPS_PORT=$(PORT) scripts/egress_test.sh $(or $(EGRESS_PROBE_IMAGE),$(if $(OFFLINE),rfa-local/nginx:1.24.0-noble))

verify-mac: ## Mac with Docker Desktop + Ollama: official images, all stack tests, then the real-model evaluation (~1 h)
	scripts/verify_on_mac.sh $(VERIFY_ARGS)

restore-drill: ## backup, user deletion, restore, deletion re-applied, smoke test (uses the running stack)
	PORT=$(PORT) OFFLINE=$(OFFLINE) scripts/restore_drill.sh

host-setup: ## host firewall backstop: block container egress except Alertmanager -> SMTP relay (needs RELAY_IP)
	sudo RELAY_IP=$(RELAY_IP) deploy/host/egress-rules.sh

pull-models: ## GPU profile: pull the chat and embedding models into the llm volume
	$(COMPOSE) --profile gpu up -d llm
	$(COMPOSE) exec llm ollama pull qwen2.5:7b-instruct-q4_K_M
	$(COMPOSE) exec llm ollama pull bge-m3

clean: ## stop the stack and delete its volumes (database, artifacts, backups)
	$(COMPOSE) --profile tools --profile monitoring --profile gpu down -v

# ------------------------------------------------------------------ development without Docker
.PHONY: dev-up dev-down install
install: ## install Python and Node dependencies for development (the shared contracts package comes with each service)
	cd forecast && uv sync --frozen
	cd backend && uv sync --frozen
	cd frontend && pnpm install --frozen-lockfile

dev-up: ## run the stack natively (needs a local PostgreSQL 16 + pgvector superuser)
	scripts/dev-stack.sh up

dev-down: ## stop the native stack
	scripts/dev-stack.sh down

# ------------------------------------------------------------------ quality gates
.PHONY: test test-backend test-forecast test-web lint audit e2e load eval eval-heldout api-docs validate validate-stack validate-recovery validate-load
test: test-forecast test-backend test-web ## all unit and integration tests

test-backend: ## backend unit + integration tests with coverage (integration needs PostgreSQL)
	cd backend && uv run --frozen pytest --cov=rfa --cov-report=term --cov-report=json:../eval/results/coverage-backend.json

test-forecast: ## forecast service tests
	cd forecast && uv run --frozen pytest -q

test-web: ## web app tests with coverage
	cd frontend && pnpm exec vitest run --coverage

lint: ## ruff, mypy (strict), import-linter, tsc, eslint, prettier for every package, plus ruff for scripts, eval and e2e
	cd backend && uv run --frozen ruff check rfa tests && uv run --frozen ruff format --check rfa tests && uv run --frozen mypy rfa && uv run --frozen lint-imports
	cd forecast && uv run --frozen ruff check rfa_forecast tests && uv run --frozen ruff format --check rfa_forecast tests && uv run --frozen mypy rfa_forecast
	cd forecast && uv run --frozen ruff check ../contracts && uv run --frozen ruff format --check ../contracts
	cd frontend && pnpm exec tsc --noEmit && pnpm exec eslint src && pnpm exec prettier --check src
	backend/.venv/bin/ruff check scripts eval e2e && backend/.venv/bin/ruff format --check scripts eval e2e

api-docs: ## regenerate docs/api.md and docs/api/openapi.json from the code
	$(PY) scripts/api_docs.py

audit: ## dependency vulnerability audit and secret scan
	cd backend && uv run --frozen pip-audit --progress-spinner off
	cd forecast && uv run --frozen pip-audit --progress-spinner off
	cd frontend && pnpm audit --prod
	$(PY) scripts/secret_scan.py

e2e: ## browser end-to-end tests against BASE_URL (stack and demo accounts must exist)
	cd backend && uv run --frozen pytest ../e2e -q --base-url $(BASE_URL)

load: ## mixed-workload and brief-burst load test against BASE_URL
	$(PY) eval/load_test.py --base-url $(BASE_URL) --accounts secrets/demo-accounts.txt --ca secrets/certs/tls.crt

eval: ## forecast evaluation, then the assistant evaluation against BASE_URL (results in eval/results)
	cd forecast && uv run --frozen python ../eval/forecast_eval.py
	cd backend && uv run --frozen python ../eval/assistant_eval.py --base-url $(BASE_URL)

# ------------------------------------------------------------------ validation evidence (VALIDATION.md)
validate: ## every unit, integration and web test with JUnit XML and coverage in eval/results/validation, then the summary
	scripts/validate.sh tests; rc=$$?; scripts/validate.sh summary; exit $$rc

validate-stack: ## smoke, browser end-to-end and security checks against the running stack (eval/results/validation)
	PORT=$(PORT) OFFLINE=$(OFFLINE) scripts/validate.sh stack; rc=$$?; scripts/validate.sh summary; exit $$rc

validate-recovery: ## recovery drill RC-1..RC-3 on the running stack (needs a Linux Docker host)
	PORT=$(PORT) OFFLINE=$(OFFLINE) scripts/validate.sh recovery

validate-load: ## load test (NFR-01) with container CPU and memory sampled every 5 s; about 14 minutes
	PORT=$(PORT) OFFLINE=$(OFFLINE) scripts/validate.sh load

eval-heldout: ## held-out retrieval test of policy r2 on the running stack, once per embedder (eval/PREREGISTRATION.md)
	$(PY) eval/heldout/heldout_eval.py --compose "docker compose $(ENV_FILES)" $(HELDOUT_ARGS)
