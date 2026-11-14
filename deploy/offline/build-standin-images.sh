#!/usr/bin/env bash
# Build local stand-ins for the public base images, for machines that cannot reach a container registry.
#
# The Dockerfiles and compose.yaml default to the official images (python, node, nginx, pgvector, uv). Where those
# cannot be pulled (the sandbox this project was verified in blocks every registry), this script builds images
# with the same role from Ubuntu 24.04 packages and a local CPython/Node, and .env.offline points the build at
# them. They are for verification only and are never pushed or used in production. Differences from the
# official images: Ubuntu instead of Debian/Alpine, nginx 1.24 (Ubuntu) instead of 1.30, pgvector 0.6.0
# (Ubuntu) instead of 0.8, and a minimal postgres entrypoint (pg-entrypoint.sh).
#
# Needs: root, debootstrap, docker, and a relocatable CPython 3.13 (PYTHON_PREFIX), Node 22 (NODE_PREFIX)
# and uv (UV_BIN) on this machine.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK="${WORK:-/var/tmp/rfa-standin}"
MIRROR="${MIRROR:-http://archive.ubuntu.com/ubuntu}"
PYTHON_PREFIX="${PYTHON_PREFIX:-/usr/local}"
PYTHON_VERSION="${PYTHON_VERSION:-3.13}"
NODE_PREFIX="${NODE_PREFIX:-/opt/node22}"
UV_BIN="${UV_BIN:-$(command -v uv)}"
mkdir -p "$WORK"
cd "$WORK"

rootfs() { # name, extra packages
  local name="$1" pkgs="$2"
  if [[ ! -d "$name" ]]; then
    debootstrap --variant=minbase --components=main,universe --include="ca-certificates,tzdata${pkgs:+,$pkgs}" \
      noble "$name" "$MIRROR"
  fi
  rm -rf "$name"/var/cache/apt/archives/*.deb "$name"/var/lib/apt/lists/*
  echo "deb $MIRROR noble main universe" >"$name/etc/apt/sources.list"
}

import() { # rootfs, tag, docker-import changes...
  local dir="$1" tag="$2"
  shift 2
  tar -C "$dir" --numeric-owner -c . | docker import "$@" - "$tag" >/dev/null
  echo "built $tag"
}

# Base: Ubuntu 24.04 minbase
rootfs rootfs-base ""
import rootfs-base rfa-local/ubuntu:noble --change 'ENV LANG=C.UTF-8' --change 'CMD ["bash"]'

# PostgreSQL 16 + pgvector with an entrypoint compatible with the official image's contract
rootfs rootfs-pg "postgresql-16,postgresql-16-pgvector,gosu"
rm -rf rootfs-pg/var/lib/postgresql/16/main rootfs-pg/etc/postgresql/16/main
install -m 755 "$HERE/pg-entrypoint.sh" rootfs-pg/usr/local/bin/docker-entrypoint.sh
mkdir -p rootfs-pg/docker-entrypoint-initdb.d
import rootfs-pg rfa-local/pgvector:0.6.0-pg16-noble \
  --change 'ENV LANG=C.UTF-8 PGDATA=/var/lib/postgresql/data PATH=/usr/lib/postgresql/16/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin' \
  --change 'ENTRYPOINT ["docker-entrypoint.sh"]' --change 'CMD ["postgres"]' --change 'STOPSIGNAL SIGINT' --change 'EXPOSE 5432'

# nginx (Ubuntu 1.24)
rootfs rootfs-nginx "nginx,curl"
rm -f rootfs-nginx/etc/nginx/sites-enabled/default
mkdir -p rootfs-nginx/usr/share/nginx/html
import rootfs-nginx rfa-local/nginx:1.24.0-noble --change 'ENV LANG=C.UTF-8' \
  --change 'CMD ["nginx", "-g", "daemon off;"]' --change 'STOPSIGNAL SIGQUIT' --change 'EXPOSE 80 443'

# CPython (relocatable build) without site-packages
rm -rf py && mkdir -p py/usr/local/bin py/usr/local/lib py/usr/local/include
cp -a "$PYTHON_PREFIX/bin/python$PYTHON_VERSION" py/usr/local/bin/
ln -s "python$PYTHON_VERSION" py/usr/local/bin/python3 && ln -s "python$PYTHON_VERSION" py/usr/local/bin/python
cp -a "$PYTHON_PREFIX"/lib/libpython3*.so* py/usr/local/lib/ 2>/dev/null || true
tar -C "$PYTHON_PREFIX/lib" --exclude="python$PYTHON_VERSION/site-packages" --exclude="python$PYTHON_VERSION/dist-packages" \
  --exclude="python$PYTHON_VERSION/test" --exclude='__pycache__' -c "python$PYTHON_VERSION" | tar -C py/usr/local/lib -x
mkdir -p "py/usr/local/lib/python$PYTHON_VERSION/site-packages"
[[ -d "$PYTHON_PREFIX/include/python$PYTHON_VERSION" ]] && cp -a "$PYTHON_PREFIX/include/python$PYTHON_VERSION" py/usr/local/include/
cat >py/Dockerfile <<'DOCKER'
FROM rfa-local/ubuntu:noble
COPY usr/local /usr/local
ENV LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1
RUN python3 -c "import ssl, sqlite3, zlib, sys; print(sys.version)"
CMD ["python3"]
DOCKER
docker build -q -t "rfa-local/python:$("$PYTHON_PREFIX/bin/python$PYTHON_VERSION" -c 'import platform; print(platform.python_version())')" py >/dev/null
echo "built rfa-local/python"

# Node (for the web build stage)
rm -rf node && mkdir -p node/usr/local/bin node/usr/local/lib/node_modules
cp -a "$NODE_PREFIX/bin/node" node/usr/local/bin/
cp -a "$NODE_PREFIX/lib/node_modules/npm" "$NODE_PREFIX/lib/node_modules/corepack" node/usr/local/lib/node_modules/
ln -s ../lib/node_modules/npm/bin/npm-cli.js node/usr/local/bin/npm
ln -s ../lib/node_modules/npm/bin/npx-cli.js node/usr/local/bin/npx
ln -s ../lib/node_modules/corepack/dist/corepack.js node/usr/local/bin/corepack
cat >node/Dockerfile <<'DOCKER'
FROM rfa-local/ubuntu:noble
COPY usr/local /usr/local
ENV LANG=C.UTF-8
RUN node --version
CMD ["node"]
DOCKER
docker build -q -t "rfa-local/node:$("$NODE_PREFIX/bin/node" --version | tr -d v)" node >/dev/null
echo "built rfa-local/node"

# uv (the official image is FROM scratch with /uv and /uvx)
rm -rf uv && mkdir -p uv
cp "$UV_BIN" uv/uv && cp "$(dirname "$UV_BIN")/uvx" uv/uvx
printf 'FROM scratch\nCOPY uv uvx /\n' >uv/Dockerfile
docker build -q -t "rfa-local/uv:$("$UV_BIN" --version | awk '{print $2}')" uv >/dev/null
echo "built rfa-local/uv"
docker images --format '{{.Repository}}:{{.Tag}}  {{.Size}}' | grep rfa-local

# Optional: the monitoring profile from Ubuntu packages (Prometheus 2.45, Alertmanager 0.26, exporters).
if [[ "${MONITORING:-0}" == "1" ]]; then
  rootfs rootfs-mon "prometheus,prometheus-alertmanager,prometheus-node-exporter,prometheus-postgres-exporter,prometheus-nginx-exporter"
  import rootfs-mon rfa-local/prom-base:noble --change 'ENV LANG=C.UTF-8'
  for tool in prometheus prometheus-alertmanager prometheus-node-exporter prometheus-postgres-exporter prometheus-nginx-exporter; do
    mkdir -p "mon-$tool"
    printf 'FROM rfa-local/prom-base:noble\nENTRYPOINT ["/usr/bin/%s"]\n' "$tool" >"mon-$tool/Dockerfile"
    docker build -q -t "rfa-local/$tool:noble" "mon-$tool" >/dev/null
    echo "built rfa-local/$tool:noble"
  done
fi
