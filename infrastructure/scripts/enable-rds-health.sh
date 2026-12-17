#!/bin/bash
set -euo pipefail

if [[ $# -ne 2 || $EUID -ne 0 ]]; then
  printf 'Uso: enable-rds-health.sh ARCHIVO_CONTRASEÑA ARCHIVO_CA\n' >&2
  exit 2
fi

: "${PGHOST:?}" "${PGPORT:?}" "${PGDATABASE:?}"
password_file="$1"
ca_file="$2"
nginx=gas-tp-health
probe=gas-tp-rds-health
network=gas-tp-health-net
credentials=/var/lib/gas-tp-rds-health

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

# La EC2 del laboratorio ya sirve /healthz desde este contenedor.
docker exec "$nginx" nginx -t
docker cp "$nginx:/etc/nginx/conf.d/default.conf" "$work/default.conf.backup"

mkdir "$work/image"
cat > "$work/image/Dockerfile" <<'DOCKERFILE'
FROM python:3.14.11-slim-trixie
RUN pip install --no-cache-dir 'psycopg[binary]==3.3.10'
COPY --chmod=644 health.py /app/health.py
USER 65534:65534
CMD ["python", "-u", "/app/health.py"]
DOCKERFILE

cat > "$work/image/health.py" <<'PYTHON'
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psycopg


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/healthz/rds":
            self.send_error(404)
            return

        status = 503
        result = {"status": "unavailable"}
        try:
            password = Path("/run/rds/password").read_text().rstrip("\n")
            with psycopg.connect(
                password=password,
                sslmode="verify-full",
                sslrootcert="/run/rds/rds-ca.pem",
                connect_timeout=3,
                options="-c statement_timeout=2000",
                autocommit=True,
            ) as connection:
                if connection.execute("SELECT 1").fetchone() == (1,):
                    status = 200
                    result = {"status": "ok", "rds": 1}
        except (OSError, psycopg.Error) as error:
            self.log_error("RDS check failed: %s", type(error).__name__)

        body = json.dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), HealthHandler).serve_forever()
PYTHON

docker build -t gas-tp/rds-health:local "$work/image"

install -d -m 700 "$credentials"
install -m 644 "$ca_file" "$credentials/rds-ca.pem"
install -m 640 -g 65534 "$password_file" "$credentials/password"

if ! docker network inspect "$network" >/dev/null 2>&1; then
  docker network create "$network"
fi
if [[ -z $(docker inspect -f '{{with index .NetworkSettings.Networks "gas-tp-health-net"}}{{.NetworkID}}{{end}}' "$nginx") ]]; then
  docker network connect "$network" "$nginx"
fi
if docker container inspect "$probe" >/dev/null 2>&1; then
  docker rm -f "$probe"
fi

docker run -d --name "$probe" --network "$network" --restart unless-stopped \
  -e PGHOST -e PGPORT -e PGDATABASE -e PGUSER=gas_health \
  -v "$credentials/password:/run/rds/password:ro" \
  -v "$credentials/rds-ca.pem:/run/rds/rds-ca.pem:ro" \
  gas-tp/rds-health:local

cat > "$work/default.conf" <<'NGINX'
server {
    listen 80 default_server;
    root /usr/share/nginx/html;

    location = /healthz/rds {
        resolver 127.0.0.11 valid=10s ipv6=off;
        set $rds_health gas-tp-rds-health:8080;
        proxy_pass http://$rds_health;
        proxy_connect_timeout 2s;
        proxy_read_timeout 8s;
    }
}
NGINX

docker cp "$work/default.conf" "$nginx:/etc/nginx/conf.d/default.conf"
if ! docker exec "$nginx" nginx -t; then
  docker cp "$work/default.conf.backup" "$nginx:/etc/nginx/conf.d/default.conf"
  exit 1
fi
docker exec "$nginx" nginx -s reload
curl --fail-with-body -i --retry 2 --retry-all-errors --retry-delay 1 \
  --max-time 12 http://127.0.0.1/healthz/rds
