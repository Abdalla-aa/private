#!/usr/bin/env bash
# One-command verification on a Mac with Docker Desktop and Ollama (also works on a Linux Docker host).
#
#   scripts/verify_on_mac.sh                # both phases, about 45-75 minutes (most of it the 100-case evaluation)
#   scripts/verify_on_mac.sh --skip-model   # phase A only
#   scripts/verify_on_mac.sh --skip-e2e     # no browser tests (saves the Chromium download)
#   scripts/verify_on_mac.sh --skip-exploratory  # no exploratory prompt-v5 run after the evaluation
#   scripts/verify_on_mac.sh --yes          # do not ask before removing an existing RFA stack and its data
#   PORT=9443 scripts/verify_on_mac.sh      # another HTTPS port for the edge (default 8443)
#
# Phase A, as shipped: builds the images from the official base images, starts the stack with the labelled mock
#   model, then runs the smoke test, the network and egress checks and the browser tests - what CI runs on GitHub.
#   It also repeats the held-out retrieval test with the hashing stand-in (eval/PREREGISTRATION.md), as a replication.
# Phase B, real models: Ollama on this machine serves qwen2.5:7b-instruct-q4_K_M and bge-m3 (on the Mac's GPU).
#   deploy/verify/compose.host-ollama.yaml points the worker, scheduler and tools at it; the scheduler re-embeds the
#   evidence with bge-m3 when it restarts. Then the held-out retrieval test with bge-m3, the smoke test again and the
#   100-case assistant evaluation (prompt v4, pre-registered), then the same cases with prompt v5 as a labelled
#   exploratory run. The held-out set runs once per embedder: a result already committed is reported, not re-run.
#
# Everything is written to .dev/verify/<UTC time>/ and packed as .dev/verify/rfa-verify-<UTC time>.tar.gz, after a
# check that no password or key from secrets/ is inside. Send that file back. The stack keeps running afterwards
# (real model if phase B ran); `make clean` removes it and its data.
#
# Written for the bash 3.2 that macOS ships: no associative arrays, no `timeout`, no GNU-only flags.
# shellcheck disable=SC2329  # the step functions below are called through step()
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT="${PORT:-8443}"
OLLAMA_URL="${OLLAMA_URL:-http://127.0.0.1:11434}"
CHAT_MODEL="${RFA_LLM_MODEL:-qwen2.5:7b-instruct-q4_K_M}"
EMBED_MODEL="${RFA_EMBED_MODEL:-bge-m3}"
PROBE_IMAGE="curlimages/curl:8.23.0"
OVERRIDE="deploy/verify/compose.host-ollama.yaml"
SKIP_MODEL=no
SKIP_E2E=no
SKIP_EXPLORATORY=no
ASSUME_YES=no
for arg in "$@"; do
  case "$arg" in
    --skip-model) SKIP_MODEL=yes ;;
    --skip-e2e) SKIP_E2E=yes ;;
    --skip-exploratory) SKIP_EXPLORATORY=yes ;;
    --yes | -y) ASSUME_YES=yes ;;
    -h | --help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg (see --help)" >&2; exit 2 ;;
  esac
done

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="$ROOT/.dev/verify/$STAMP"
mkdir -p "$OUT/logs"
STEPS="$OUT/steps.tsv"
: >"$STEPS"
STARTED=$(date +%s)
STACK=none # none, mock-model or real-model: what is left running when the script ends
DIRTY_AT_START=unknown
export COMPOSE_PROJECT_NAME=rfa
unset COMPOSE_FILE

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
die() { printf '\n\033[31mStopped: %s\033[0m\n' "$*" >&2; finish 1; }

# step <name> <critical: yes|no> <command...>: runs the command with its output on screen and in logs/<name>.log,
# records PASS or FAIL with the duration, and stops the run when a critical step fails.
step() {
  local name="$1" critical="$2" rc start
  shift 2
  say "==> $name"
  start=$(date +%s)
  set +e
  "$@" 2>&1 | tee "$OUT/logs/$name.log"
  rc=${PIPESTATUS[0]}
  set -e
  local status=PASS
  [ "$rc" -eq 0 ] || status=FAIL
  printf '%s\t%s\t%s\n' "$name" "$status" "$(($(date +%s) - start))" >>"$STEPS"
  printf '    %s (%ss)\n' "$status" "$(($(date +%s) - start))"
  if [ "$rc" -ne 0 ] && [ "$critical" = yes ]; then die "$name failed; see .dev/verify/$STAMP/logs/$name.log"; fi
  return 0
}

# ------------------------------------------------------------------ what the bundle records
collect() {
  {
    echo "run: $STAMP (UTC), $(($(date +%s) - STARTED)) s"
    echo "options: port=$PORT skip_model=$SKIP_MODEL skip_e2e=$SKIP_E2E"
    echo "commit: $(git rev-parse HEAD 2>/dev/null) ($(git describe --always --dirty 2>/dev/null))"
    echo "uncommitted files when the run started: $DIRTY_AT_START"
    if command -v sw_vers >/dev/null; then
      echo "os: macOS $(sw_vers -productVersion) ($(sw_vers -buildVersion))"
      echo "cpu: $(sysctl -n machdep.cpu.brand_string 2>/dev/null)"
      echo "memory: $(($(sysctl -n hw.memsize) / 1073741824)) GiB"
    else
      echo "os: $(uname -srm)"
      echo "cpu: $(grep -m1 'model name' /proc/cpuinfo 2>/dev/null | cut -d: -f2-)"
      echo "memory: $(awk '/MemTotal/ {printf "%d GiB", $2 / 1048576}' /proc/meminfo 2>/dev/null)"
    fi
    echo "docker: $(docker version --format 'client {{.Client.Version}}, server {{.Server.Version}} {{.Server.Os}}/{{.Server.Arch}}' 2>/dev/null)"
    echo "docker resources: $(docker info --format '{{.NCPU}} CPUs, {{.MemTotal}} bytes' 2>/dev/null)"
    echo "compose: $(docker compose version --short 2>/dev/null)"
    echo "uv: $(uv --version 2>/dev/null)"
    if command -v ollama >/dev/null; then
      echo "ollama: $(ollama --version 2>/dev/null | tail -1)"
      echo "models:"
      ollama list 2>/dev/null | sed 's/^/  /'
    fi
  } >"$OUT/environment.txt" 2>&1
  {
    echo "Base images (pulled from their registries by this run) and the images built from them"
    for image in python:3.13.18-slim ghcr.io/astral-sh/uv:0.11.32 node:22.23.4-slim nginx:1.30.6-alpine \
      pgvector/pgvector:0.8.7-pg16 "$PROBE_IMAGE" rfa-backend:1.1.0 rfa-forecast:1.1.0 rfa-edge:1.1.0; do
      docker image inspect --format "$image  {{.Os}}/{{.Architecture}}  id={{.Id}}  digests={{.RepoDigests}}  created={{.Created}}" \
        "$image" 2>/dev/null || echo "$image  (not present)"
    done
  } >"$OUT/images.txt"
  docker compose ps -a >"$OUT/compose-ps.txt" 2>&1 || true
  docker compose logs --no-color --tail=400 >"$OUT/container-logs.txt" 2>&1 || true
  for f in assistant_eval_qwen assistant_eval_qwen_v5_exploratory; do
    for ext in json md; do
      [ -f "eval/results/$f.$ext" ] && cp "eval/results/$f.$ext" "$OUT/"
    done
  done
  {
    echo "# RFA verification run $STAMP"
    echo
    echo "| Step | Result | Seconds |"
    echo "| --- | --- | --- |"
    awk -F '\t' '{printf "| %s | %s | %s |\n", $1, $2, $3}' "$STEPS"
    for f in "$OUT"/heldout/retrieval-*.md; do
      [ -f "$f" ] || continue
      echo
      sed -n '1,40p' "$f" | sed 's/^# /## /'
    done
    if [ -f "$OUT/assistant_eval_qwen.md" ]; then
      echo
      echo "## Assistant evaluation with the real model (prompt v4, pre-registered)"
      echo
      sed -n '1,40p' "$OUT/assistant_eval_qwen.md"
    fi
    if [ -f "$OUT/assistant_eval_qwen_v5_exploratory.md" ]; then
      echo
      echo "## Exploratory: the same cases with prompt v5 (not pre-registered, no gate)"
      echo
      sed -n '1,40p' "$OUT/assistant_eval_qwen_v5_exploratory.md"
    fi
  } >"$OUT/summary.md"
}

# No password, token or key from secrets/ may leave this machine: refuse to pack if any appears in the bundle.
secret_check() {
  backend/.venv/bin/python - "$OUT" <<'PY'
import pathlib, re, sys
out = pathlib.Path(sys.argv[1])
needles = set()
for f in pathlib.Path("secrets").rglob("*"):
    if f.is_file() and f.suffix not in (".crt", ".pem"):
        text = f.read_text(errors="ignore")
        if f.name == "demo-accounts.txt":
            needles |= {line.split()[2] for line in text.splitlines() if len(line.split()) >= 3}
        elif len(text.strip()) >= 8:
            needles.add(text.strip())
patterns = [re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), re.compile(r"\bDemo-[A-Za-z0-9_-]{12}\b")]
bad = []
for f in out.rglob("*"):
    if f.is_file():
        text = f.read_text(errors="ignore")
        if any(n in text for n in needles) or any(p.search(text) for p in patterns):
            bad.append(str(f.relative_to(out)))
print("secret check: " + ("FOUND in " + ", ".join(bad) if bad else "nothing from secrets/ in the bundle"))
sys.exit(1 if bad else 0)
PY
}

finish() {
  local code="${1:-0}"
  trap - EXIT
  say "Collecting the results"
  collect || true
  local bundle=""
  if [ ! -x backend/.venv/bin/python ]; then
    echo "Not packed: the run stopped before the Python environment existed, so the secret check could not run."
  elif secret_check; then
    bundle="$ROOT/.dev/verify/rfa-verify-$STAMP.tar.gz"
    tar -czf "$bundle" -C "$ROOT/.dev/verify" "$STAMP"
  else
    echo "Not packed: the secret check found a password, token or key in the files listed above. Nothing was sent anywhere."
  fi
  local passed failed
  passed=$(awk -F '\t' '$2 == "PASS"' "$STEPS" | wc -l | tr -d ' ')
  failed=$(awk -F '\t' '$2 == "FAIL"' "$STEPS" | wc -l | tr -d ' ')
  say "Finished in $((($(date +%s) - STARTED) / 60)) min: $passed steps passed, $failed failed"
  sed -n '3,40p' "$OUT/summary.md"
  if [ -n "$bundle" ]; then
    echo
    echo "Send this file: ${bundle#"$ROOT"/}"
  fi
  if [ "$STACK" != none ]; then
    echo
    echo "The stack is still running at https://localhost:$PORT (demo accounts in secrets/demo-accounts.txt)."
    if [ "$STACK" = real-model ]; then
      echo "  It uses the real model. To go back to the mock model: make up PORT=$PORT   (in a shell without COMPOSE_FILE;"
      echo "  the scheduler then re-embeds with the hashing stand-in within a few minutes)"
    fi
    echo "  Remove the stack and its data: make clean"
  fi
  exit "$code"
}
trap 'finish 1' EXIT

# ------------------------------------------------------------------ preflight
say "Preflight"
for tool in docker git uv curl; do
  command -v "$tool" >/dev/null || die "$tool is not installed (see README.md, Quick start)"
done
if [ "$SKIP_MODEL" = no ]; then
  command -v ollama >/dev/null || die "Ollama is not installed: https://ollama.com/download (or run with --skip-model)"
fi
docker info >/dev/null 2>&1 || die "Docker is not running: start Docker Desktop and try again"
docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is missing (it comes with Docker Desktop)"
mem=$(docker info --format '{{.MemTotal}}' 2>/dev/null || echo 0)
if [ "$mem" -lt 8000000000 ]; then
  echo "warning: Docker has $((mem / 1000000000)) GB of memory; give it at least 8 GB (Docker Desktop > Settings > Resources)"
fi
free_kb=$(df -k . | awk 'NR == 2 {print $4}')
if [ "$free_kb" -lt 25000000 ]; then
  echo "warning: $((free_kb / 1000000)) GB of free disk; images, models and data need about 20 GB"
fi
DIRTY_AT_START=$(git status --porcelain | wc -l | tr -d ' ')
if [ "$DIRTY_AT_START" -gt 0 ]; then
  echo "note: $DIRTY_AT_START uncommitted files in the working tree; the count is recorded in environment.txt"
fi
[ -d secrets ] || step secrets yes make secrets  # also needed by Compose to read the stack definition
existing=$(docker ps -a -q --filter label=com.docker.compose.project=rfa | wc -l | tr -d ' ')
volumes=$(docker volume ls -q --filter label=com.docker.compose.project=rfa | wc -l | tr -d ' ')
if [ "$existing" -gt 0 ] || [ "$volumes" -gt 0 ]; then
  echo "An RFA stack already exists here ($existing containers, $volumes volumes). The verification starts from"
  echo "scratch, so it runs 'make clean', which deletes that stack's database, artifacts and backups."
  if [ "$ASSUME_YES" = no ]; then
    [ -t 0 ] || die "not removing the existing stack without confirmation; rerun with --yes"
    printf 'Remove it now? [y/N] '
    read -r answer
    case "$answer" in y | Y | yes) ;; *) die "kept the existing stack; nothing was changed" ;; esac
  fi
  step clean-existing yes make clean
fi
if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then
  die "port $PORT is in use; choose another, for example: PORT=9443 scripts/verify_on_mac.sh"
fi
echo "ok: tools, Docker ($((mem / 1000000000)) GB of memory), disk, port $PORT"

# ------------------------------------------------------------------ phase A: as shipped
say "Phase A: official base images, labelled mock model"
python_env() { (cd backend && uv sync --frozen); }
step python-env yes python_env
# One retry: a failed download (the usual cause of a failed build on a laptop's network) does not end the run, and
# the layers already built are reused.
build_images() {
  make build && return 0
  echo "build failed; retrying once in 20 s (the layers already built are reused)"
  sleep 20
  make build
}
step build yes build_images
STACK=mock-model # from here on, containers may be running even if a step fails
step up yes make up PORT="$PORT"
step seed yes make seed PORT="$PORT"
step demo-users yes make demo-users PORT="$PORT"
step smoke-mock no make smoke PORT="$PORT"
step check-networks no make check-networks
step egress-test no make egress-test PORT="$PORT"
browser_tests() {
  (cd backend && uv run --frozen playwright install chromium &&
    uv run --frozen pytest ../e2e -q --base-url "https://localhost:$PORT" --junitxml="$OUT/junit-e2e.xml" \
      --evidence-dir "$OUT/e2e")
}
[ "$SKIP_E2E" = yes ] || step browser-tests no browser_tests
# The held-out set runs once per embedder (eval/PREREGISTRATION.md). When the repository already holds the result
# for an embedder, the step copies that committed result into this run's folder instead of running the set again.
heldout() {
  local committed="eval/results/heldout/retrieval-$1.json"
  if [ -f "$committed" ]; then
    mkdir -p "$OUT/heldout"
    cp "$committed" "${committed%.json}.md" "$OUT/heldout/"
    echo "not run again: $committed is committed (commit $(git log -1 --format=%h -- "$committed")); the held-out"
    echo "set runs once per embedder, so this run reports that result"
    return 0
  fi
  backend/.venv/bin/python eval/heldout/heldout_eval.py --results-dir "$OUT/heldout"
}
step heldout-hashing no heldout hashing-1024

# ------------------------------------------------------------------ phase B: real models through host Ollama
if [ "$SKIP_MODEL" = no ]; then
  say "Phase B: $CHAT_MODEL and $EMBED_MODEL through Ollama on this machine"
  curl -fsS -m 5 "$OLLAMA_URL/api/version" >/dev/null 2>&1 ||
    die "Ollama is not answering at $OLLAMA_URL: open the Ollama app (or run 'ollama serve') and try again"
  pull_models() { ollama pull "$CHAT_MODEL" && ollama pull "$EMBED_MODEL"; }
  step pull-models yes pull_models

  container_reaches_ollama() {
    docker run --rm --add-host=host.docker.internal:host-gateway --entrypoint curl "$PROBE_IMAGE" \
      -fsS -m 5 http://host.docker.internal:11434/api/version && return 0
    echo "Containers cannot reach Ollama on this machine. On a Mac, quit and reopen the Ollama app; if that does not"
    echo "help, run 'launchctl setenv OLLAMA_HOST 0.0.0.0:11434', restart Ollama, and rerun this script (undo it"
    echo "afterwards with 'launchctl unsetenv OLLAMA_HOST'). On Linux, start Ollama with OLLAMA_HOST=0.0.0.0."
    return 1
  }
  step container-reaches-ollama yes container_reaches_ollama

  # Load both models now and keep them loaded, so the first questions are not timed with the model load.
  # Load the chat model with the worker's context size (num_ctx 4096): Ollama reloads a model when a request asks
  # for another context, and runs 2 and 3 paid that reload on the first timed question (the smoke test).
  warm_up() {
    curl -fsS -m 300 "$OLLAMA_URL/api/generate" -d "{\"model\": \"$CHAT_MODEL\", \"prompt\": \"Reply OK\",
      \"stream\": false, \"keep_alive\": \"60m\", \"options\": {\"num_predict\": 4, \"num_ctx\": 4096}}" >/dev/null &&
      curl -fsS -m 300 "$OLLAMA_URL/api/embed" -d "{\"model\": \"$EMBED_MODEL\", \"input\": [\"warm up\"],
      \"keep_alive\": \"60m\"}" >/dev/null && echo "both models loaded"
  }
  step warm-up no warm_up

  export COMPOSE_FILE="compose.yaml:$OVERRIDE"
  step switch-to-ollama yes make up PORT="$PORT"
  STACK=real-model

  # The scheduler sees that the current cards were embedded by the hashing stand-in and embeds them again with
  # bge-m3 at start-up (the documents too). Wait for it, and show the stored models as evidence.
  wait_for_reembedding() {
    local query="SELECT 'cards ' || e.embed_model || ' ' || count(*) FROM data_snapshot d
        JOIN snapshot_evidence s ON s.snapshot_version = d.snapshot_version
        JOIN evidence_item e ON e.evidence_id = s.evidence_id WHERE d.is_current GROUP BY e.embed_model
      UNION ALL SELECT 'documents ' || embed_model || ' ' || count(*) FROM document_chunk GROUP BY embed_model"
    local i state
    for i in $(seq 1 120); do
      state=$(docker compose exec -T db psql -U postgres -d rfa -At -c "$query" 2>/dev/null || true)
      if [ -n "$state" ] && ! echo "$state" | grep -qv " $EMBED_MODEL "; then
        echo "$state"
        echo "current snapshot and documents embedded with $EMBED_MODEL (after $((i * 15)) s)"
        return 0
      fi
      [ $((i % 4)) -eq 0 ] && echo "waiting for the scheduler to re-embed ($((i * 15)) s): $(echo "$state" | tr '\n' ';')"
      sleep 15
    done
    echo "not re-embedded after 30 min; scheduler log:"
    docker compose logs --no-color --tail=40 scheduler
    return 1
  }
  step reembed-with-bge-m3 yes wait_for_reembedding

  # Re-embedding publishes a new snapshot, which the scheduler then calibrates and pre-warms (one forecast per unit).
  # Until both are done, forecasts fall back to the seasonal-naive stand-in, and the pre-warm keeps the forecast
  # service busy. The first real-model run (2026-12-07) started the evaluation 30 s after the re-embedding, so 50 of
  # its 101 jobs used the fallback (defect recorded in docs/testing.md). Wait for both, then show how long they took.
  wait_for_forecasts() {
    local query="SELECT (SELECT count(*) FROM forecast_calibration c JOIN data_snapshot d
          ON d.snapshot_version = c.snapshot_version AND d.is_current) || ' ' ||
        (SELECT count(DISTINCT r.unit_id) FROM readiness_monthly r JOIN data_snapshot d
          ON d.snapshot_version = r.snapshot_version AND d.is_current JOIN unit u ON u.id = r.unit_id AND u.is_active)
        || ' ' || (SELECT count(DISTINCT f.unit_id) FROM forecast_run f JOIN data_snapshot d
          ON d.snapshot_version = f.snapshot_version AND d.is_current WHERE NOT f.fallback)"
    local stats="SELECT d.snapshot_version || ': ' || count(*) || ' forecasts, duration p50 ' ||
        percentile_cont(0.5) WITHIN GROUP (ORDER BY f.duration_ms)::int || ' ms, max ' || max(f.duration_ms) || ' ms'
        FROM forecast_run f JOIN data_snapshot d ON d.snapshot_version = f.snapshot_version
        WHERE NOT f.fallback GROUP BY d.snapshot_version ORDER BY 1"
    local i state rows units warm
    for i in $(seq 1 180); do
      state=$(docker compose exec -T db psql -U postgres -d rfa -At -c "$query" 2>/dev/null || true)
      read -r rows units warm <<<"${state:-0 1 0}"
      if [ "${rows:-0}" -eq 12 ] && [ "${warm:-0}" -ge "${units:-1}" ]; then
        echo "current snapshot calibrated (12 horizons) and pre-warmed ($warm of $units units) after $(((i - 1) * 10)) s"
        docker compose exec -T db psql -U postgres -d rfa -At -c "$stats" | sed 's/^/  /'
        docker compose logs --no-color scheduler 2>/dev/null | grep -E '"(calibration|prewarm)' | tail -4 | cut -c1-300
        sleep 15 # let requests the pre-warm abandoned finish before the timed questions start
        return 0
      fi
      [ $((i % 6)) -eq 0 ] && echo "waiting for calibration and pre-warm ($((i * 10)) s): calibration rows $rows of 12, units $warm of $units"
      sleep 10
    done
    echo "not calibrated and pre-warmed after 30 min; scheduler log:"
    docker compose logs --no-color --tail=40 scheduler
    return 1
  }
  step forecasts-ready yes wait_for_forecasts
  step heldout-bge-m3 no heldout bge-m3
  step smoke-real-model no make smoke PORT="$PORT"
  assistant_eval() {
    (cd backend && uv run --frozen python ../eval/assistant_eval.py --base-url "https://localhost:$PORT" \
      --out assistant_eval_qwen)
  }
  step assistant-eval-real-model no assistant_eval

  # Exploratory, not pre-registered: the same 100 cases with prompt v5 (the answer format and the meaning of each
  # status written out). Its numbers are reported apart and count towards no gate (VALIDATION.md 3.4). The worker
  # is recreated with RFA_PROMPT_VERSION=v5 for this step only and set back to v4 afterwards.
  exploratory_v5() {
    local rc=0
    RFA_PROMPT_VERSION=v5 RFA_HTTPS_PORT="$PORT" docker compose up -d --wait --no-deps worker || return 1
    docker compose exec -T worker printenv RFA_PROMPT_VERSION | grep -qx v5 || { echo "worker is not on v5"; return 1; }
    (cd backend && uv run --frozen python ../eval/assistant_eval.py --base-url "https://localhost:$PORT" \
      --out assistant_eval_qwen_v5_exploratory \
      --note "Exploratory run, not pre-registered: prompt v5 on the same 100 cases after the v4 results were seen. It counts towards no gate.") || rc=$?
    RFA_PROMPT_VERSION=v4 RFA_HTTPS_PORT="$PORT" docker compose up -d --wait --no-deps worker || rc=1
    return "$rc"
  }
  [ "$SKIP_EXPLORATORY" = yes ] || step assistant-eval-v5-exploratory no exploratory_v5

  # Every real-model job: question, prompt version, status, checks, summary, claims and any rejected raw output, so
  # the answers can be studied without the database (the secret check below covers these files too).
  export_answers() {
    local jobs="SELECT j.created_at, r.checks->'prompt'->>'prompt_version' AS prompt_version, j.language, j.unit_id,
        j.question, j.status AS job_status, j.error_code, r.model, r.output->>'status' AS answer_status,
        r.checks->>'passed' AS checks_passed, r.checks->>'failed_check' AS failed_check,
        r.output->>'summary' AS summary, r.output->'claims' AS claims, r.forecast->>'fallback' AS forecast_fallback,
        r.checks->'prompt' AS prompt_report, x.failure_code AS raw_failure_code, x.raw_text
      FROM assistant_job j LEFT JOIN assistant_result r ON r.job_id = j.id
      LEFT JOIN assistant_result_raw x ON x.job_id = j.id
      WHERE coalesce(r.model, '') NOT LIKE 'mock%' AND j.created_at >= (SELECT min(j2.created_at) FROM assistant_job j2
        JOIN assistant_result r2 ON r2.job_id = j2.id WHERE r2.model NOT LIKE 'mock%') ORDER BY j.created_at"
    local outcomes="SELECT r.checks->'prompt'->>'prompt_version' AS prompt_version, j.language,
        r.output->>'status' AS answer_status, coalesce(r.checks->>'failed_check', '-') AS failed_check, count(*) AS jobs
      FROM assistant_job j JOIN assistant_result r ON r.job_id = j.id WHERE r.model NOT LIKE 'mock%'
      GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4"
    docker compose exec -T db psql -U postgres -d rfa -v ON_ERROR_STOP=1 -q \
      -c "\\copy ($jobs) TO STDOUT WITH CSV HEADER" >"$OUT/real-model-answers.csv" &&
      docker compose exec -T db psql -U postgres -d rfa -v ON_ERROR_STOP=1 -q \
        -c "\\copy ($outcomes) TO STDOUT WITH CSV HEADER" >"$OUT/real-model-outcomes.csv" &&
      cat "$OUT/real-model-outcomes.csv"
  }
  step export-answers no export_answers
fi

finish 0
