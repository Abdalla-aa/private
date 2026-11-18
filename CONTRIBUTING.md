# Contributing

How changes are made to RFA: the workflow, the checks a change must pass, and the conventions the code follows.
Setup is in the [README](README.md); the architecture is in [docs/architecture.md](docs/architecture.md).

## Workflow

1. Branch from `main` (`feature/<topic>` or `fix/<topic>`). `main` is the released line and should always pass CI.
2. Make one logical change per commit. A refactor and a behaviour change go in separate commits, so each can be
   reviewed and reverted on its own (see `git log` for examples).
3. Run the checks below, push, and open a pull request. The template asks how the change was checked and which
   parts an AI tool drafted.
4. CI (`.github/workflows/ci.yml`) runs lint, type checks, unit and integration tests with the coverage gate, the
   dependency audit and secret scan, and then builds the Compose stack from the official base images and runs the
   smoke, network, egress and browser tests against it. Merge only when CI is green.
5. Releases are tagged `vX.Y.Z` on `main` after `CHANGELOG.md` is updated; CI also runs on tags.

### Commit messages

- A summary line of at most 72 characters in the imperative ("Add the assistant kill switch"), then a blank line
  and a body that says why, when the summary does not.
- Name the requirement or architecture section the change serves (`FR-05`, `NFR-04`, `architecture D.2.6`).
- Commits made with an AI coding agent carry a `Co-Authored-By:` trailer naming the tool.

## Checks before you push

| Command | What it checks |
| --- | --- |
| `uvx pre-commit install` (once) | On every commit: the lint, type, API-reference and secret checks, for the projects whose files you staged |
| `make lint` | ruff (lint and format), mypy strict, import-linter layers, tsc, eslint, prettier |
| `make test` | Forecast, backend (unit and integration, coverage) and web app tests; integration needs PostgreSQL |
| `make api-docs` | Regenerates `docs/api.md` and `docs/api/openapi.json`; a unit test fails if you forget |
| `make audit` | `pip-audit` for both Python services, `pnpm audit`, and the repository secret scan |
| `make up seed demo-users smoke e2e` | The whole stack, end to end (see the README for `PORT` and `OFFLINE`) |

## Code conventions

**Layers.** In the backend, `rfa.api` (routers) calls `rfa.services`, which calls `rfa.repositories`; nothing calls
upwards. The AI, forecasting and ingestion adapters never import the web layer. import-linter enforces both rules
(`make lint`), so a violation fails CI rather than code review.

**Errors.** Services raise `ProblemError(status, code, detail)` from `rfa/errors.py`; the API renders it as an
RFC 9457 problem document. A new code goes into the `ErrorCode` literal and needs a one-line meaning in
`scripts/api_docs.py`, or the API reference check fails. Objects outside the caller's scope answer 404, exactly
like missing ones (`not_found`), so the API never reveals that they exist.

**Configuration.** Every setting is an `RFA_*` environment variable read by `rfa.config.Settings`; secrets are
files under `RFA_SECRETS_DIR` (`/run/secrets` in Compose), created by `make secrets`. Do not hard-code hosts,
ports, limits or credentials.

**Logging.** Use the standard `logging` module; `rfa.logs` writes JSON lines with the request id and a
pseudonymous actor reference. Questions, answers and brief text are never logged (NFR-04).

**Database.** Schema changes are a new Alembic revision in `backend/migrations/versions/` (the SQL lives in
`backend/rfa/sql/`). A new table that holds unit-scoped or personal data needs a forced row-level-security policy
and a test in `backend/tests/integration/test_rls_admin_privacy.py` showing that another user cannot read it.

**Style and documentation.** ruff and prettier decide formatting. mypy runs in strict mode. Every public module,
class, method and function has a docstring that says what it does and why (enforced by ruff's `D1` rules; tests
are exempt). Comments explain decisions, not syntax.

## Tests

- `backend/tests/unit`: pure logic, no database. `backend/tests/integration` (marked `integration`): the real
  schema, roles and row-level security in PostgreSQL 16 with pgvector; skipped when no server is reachable.
- `forecast/tests`: the forecast policy and its HTTP interface. `frontend/src/**/*.test.ts(x)`: pages, the API
  client and translations with Vitest. `e2e/`: Playwright against the running stack.
- A fixed bug gets a test that fails before the fix. Failure paths (unavailable model, database or forecast
  service, timeouts, bad input) are tested as deliberately as the happy path; see `test_failures.py`.
- The backend coverage gate is 80 % (NFR-06); the current figure is in `docs/testing.md`.
- Tests use synthetic data only. No real accounts, questions or answers go into tests, fixtures or CI logs.

## Dependencies

- Every dependency is pinned: Python in each service's `pyproject.toml` and `uv.lock`, JavaScript in
  `frontend/package.json` and `pnpm-lock.yaml`. Install with `--frozen` / `--frozen-lockfile` so a build never
  resolves new versions by itself.
- Python: `cd backend && uv add <package>==<version>`, then commit `pyproject.toml` and `uv.lock` together. The
  shared `contracts/` package declares version ranges; the services lock the exact versions.
- JavaScript: `cd frontend && pnpm add --save-exact <package>@<version>`.
- Base images are `ARG` defaults in `backend/Dockerfile`, `forecast/Dockerfile` and `edge/Dockerfile`, and
  `*_IMAGE` defaults in `compose.yaml`. Update them by hand, keep `UV_VERSION` and `NODE_VERSION` in the CI
  workflow in step, rebuild, and run `make smoke`.
- Dependabot proposes weekly updates for the Python and JavaScript locks and the CI actions, after a 7-day
  cooldown. Each one is a pull request that must pass CI like any other.

## Secrets and data

Credentials never enter the repository. `make secrets` generates them into `secrets/` (git-ignored), the secret
scan (`scripts/secret_scan.py`) runs in pre-commit and CI, and `.env` files are ignored. If a secret is committed
by mistake, rotate it first, then remove it from history. Datasets are generated by `rfa generate` and are
synthetic.

## AI-assisted changes

AI coding tools are welcome. The person who commits the change owns it:

- Read every line of the generated diff, and be able to explain what it does and why it is there.
- Run the checks above. Generated code meets the same bar as hand-written code: tests, types, docstrings, layers.
- Never paste secrets, real accounts or real questions into a prompt.
- A simulated component must be labelled as one in the code, the interface and the docs. `MockChat` and
  `HashingEmbedder` are the examples here: the web app shows a banner whenever the mock model is in use.
- Record significant AI use in [docs/ai-usage-and-contributions.md](docs/ai-usage-and-contributions.md) and in the
  commit trailer.
