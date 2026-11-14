#!/usr/bin/env bash
# Host egress backstop (architecture F.3, NFR-11): containers of the RFA project may not open connections that
# leave the host, except Alertmanager to the lab SMTP relay on port 587. Inbound traffic to the published edge
# port and its replies are unaffected (replies are ESTABLISHED, not NEW).
#   sudo RELAY_IP=10.0.0.25 deploy/host/egress-rules.sh        (idempotent; run after `make up`, and at boot)
# Rules live in the DOCKER-USER chain, which Docker evaluates before its own forwarding rules.
# Not exercised in the cloud sandbox used for verification (no host firewall control); review before use.
set -euo pipefail
PROJECT="${COMPOSE_PROJECT_NAME:-rfa}"
RELAY_IP="${RELAY_IP:?set RELAY_IP to the lab SMTP relay address}"
EXT_IF="${EXT_IF:-$(ip route get 1.1.1.1 | awk '{for (i = 1; i <= NF; i++) if ($i == "dev") print $(i + 1); exit}')}"
CHAIN=RFA-EGRESS

iptables -N "$CHAIN" 2>/dev/null || iptables -F "$CHAIN"
iptables -C DOCKER-USER -j "$CHAIN" 2>/dev/null || iptables -I DOCKER-USER 1 -j "$CHAIN"

for net in $(docker network ls --filter "label=com.docker.compose.project=$PROJECT" --format '{{.Name}}'); do
  subnet="$(docker network inspect -f '{{range .IPAM.Config}}{{.Subnet}} {{end}}' "$net" | awk '{print $1}')"
  [[ -n "$subnet" ]] || continue
  if [[ "$net" == "${PROJECT}_alert_egress" ]]; then
    iptables -A "$CHAIN" -s "$subnet" -o "$EXT_IF" -d "$RELAY_IP" -p tcp --dport 587 -j RETURN
  fi
  iptables -A "$CHAIN" -s "$subnet" -o "$EXT_IF" -m conntrack --ctstate NEW -j DROP
  echo "egress blocked for $net ($subnet) via $EXT_IF"
done
iptables -A "$CHAIN" -j RETURN
