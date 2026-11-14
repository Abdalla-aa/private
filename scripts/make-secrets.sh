#!/usr/bin/env bash
# Create the random secrets and a self-signed TLS certificate for a local Docker stack.
#   scripts/make-secrets.sh [dir]     (default ./secrets; never commit it: it is in .gitignore)
# Existing files are kept, so re-running is safe. Production uses /srv/rfa/prod/secrets and the lab CA (F.4).
# Files are 0644 inside a 0700 directory: Compose bind-mounts file secrets with their host permissions, and the
# non-root services (uid 10001/10002, postgres) must be able to read them inside their containers.
set -euo pipefail
dir="${1:-secrets}"
mkdir -p "$dir/certs"
chmod 700 "$dir"
for name in db_superuser_password db_migrator_password db_api_password db_worker_password db_ingest_password \
  db_retention_password db_scheduler_password hmac_pepper internal_token probe_password; do
  if [[ ! -s "$dir/$name" ]]; then
    openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 32 >"$dir/$name"
    chmod 644 "$dir/$name"
    echo "created $dir/$name"
  fi
done
if [[ ! -s "$dir/certs/tls.crt" ]]; then
  openssl req -x509 -newkey rsa:3072 -sha256 -days 397 -nodes -subj "/CN=rfa.local" \
    -addext "subjectAltName=DNS:localhost,DNS:edge,DNS:rfa.local,IP:127.0.0.1" \
    -keyout "$dir/certs/tls.key" -out "$dir/certs/tls.crt" 2>/dev/null
  chmod 644 "$dir/certs/tls.crt" "$dir/certs/tls.key"
  echo "created a self-signed certificate in $dir/certs (replace it with a lab-CA certificate outside development)"
fi
