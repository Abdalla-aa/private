#!/usr/bin/env bash
# Egress probe (architecture F.3, NFR-11): from inside each running container's network namespace, try to reach
# the internet. A container passes only when the attempt is refused (curl exit 7) or times out (28).
# Containers on internal-only networks have no route out at all. `edge` (published port) and `alertmanager`
# (SMTP relay) and `prometheus` (loopback UI port, mon_ui) are on non-internal networks and rely on the host's DOCKER-USER rules (make host-setup), so they
# are reported separately; on a machine without those rules they are expected to reach out.
#   scripts/egress_test.sh [probe-image]
set -uo pipefail
PROBE_IMAGE="${1:-${EGRESS_PROBE_IMAGE:-curlimages/curl:8.23.0}}"
HOST_RULES_ONLY="edge alertmanager prometheus"
fail=0
for cid in $(docker compose ps -q); do
  name="$(docker inspect --format '{{index .Config.Labels "com.docker.compose.service"}}' "$cid")"
  docker run --rm --network "container:$cid" --entrypoint curl "$PROBE_IMAGE" -sS -m 3 -o /dev/null https://1.1.1.1 >/dev/null 2>&1
  code=$?
  if [[ " $HOST_RULES_ONLY " == *" $name "* ]]; then
    if [[ $code == 7 || $code == 28 ]]; then echo "PASS  $name (blocked by host rules)"; else echo "INFO  $name reaches out (exit $code): needs the DOCKER-USER rules from make host-setup"; fi
  elif [[ $code == 7 || $code == 28 || $code == 6 ]]; then
    echo "PASS  $name (no route out, curl exit $code)"
  else
    echo "FAIL  $name (curl exit $code)"
    fail=1
  fi
done
exit $fail
