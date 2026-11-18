## What changes and why

<!-- One or two sentences. Link the requirement (FR-xx / NFR-xx) or architecture section it serves. -->

## How it was checked

- [ ] `make lint` and `make test` pass locally (CI repeats them, plus the Compose stack, smoke and browser tests)
- [ ] New behaviour has a test; a fixed bug has a test that failed before the fix
- [ ] `make api-docs` was run if a route, model or error code changed
- [ ] `docs/traceability.md` is updated if a requirement's status changed
- [ ] No credentials, real accounts or real questions in the diff (the secret scan runs in CI)

## AI assistance

<!-- Which parts an AI tool drafted, and how they were reviewed. See CONTRIBUTING.md, "AI-assisted changes". -->
