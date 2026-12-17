#!/bin/bash
set -euo pipefail

dnf install -y docker awscli-2 make git
systemctl enable --now docker

install -d -m 755 /usr/local/lib/docker/cli-plugins
curl -fsSL --retry 3 --connect-timeout 10 \
  https://github.com/docker/compose/releases/download/v5.6.0/docker-compose-linux-x86_64 \
  -o /usr/local/lib/docker/cli-plugins/docker-compose
chmod 755 /usr/local/lib/docker/cli-plugins/docker-compose

docker compose version
make --version

git clone --depth 1 --filter=blob:none --sparse --branch main \
  https://github.com/AngelARVM/bootcamp-devlight-data-cloud-grupo-3.git \
  /opt/gas-tp

git -C /opt/gas-tp sparse-checkout set app

install -d -m 755 /var/www/gas-tp
printf 'gas-tp-ok\n' > /var/www/gas-tp/healthz

docker run -d --name gas-tp-health --restart unless-stopped \
  -p 80:80 \
  -v /var/www/gas-tp:/usr/share/nginx/html:ro \
  nginx:alpine

work=$(mktemp -d /run/gas-tp-bootstrap.XXXXXX)
trap 'rm -rf -- "$work"' EXIT
umask 077

curl -fsSL --retry 3 --max-time 30 \
  https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem \
  -o "$work/rds-ca.pem"

export AWS_RETRY_MODE=standard AWS_MAX_ATTEMPTS=5
aws --no-cli-pager --region '${aws_region}' ssm get-parameter \
  --name '${rds_password_parameter}' --with-decryption \
  --query Parameter.Value --output text > "$work/admin-password"

od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > "$work/health-password"
printf '\n' >> "$work/health-password"

export PGHOST='${rds_host}' PGPORT='${rds_port}' PGDATABASE='${rds_database}'
docker run --rm -i --entrypoint /bin/sh \
  -e PGHOST -e PGPORT -e PGDATABASE -e PGUSER='${rds_admin}' \
  -e PGSSLMODE=verify-full -e PGSSLROOTCERT=/bootstrap/rds-ca.pem \
  -e PGCONNECT_TIMEOUT=10 -v "$work:/bootstrap:ro" postgres:17-alpine -ec '
    export PGPASSWORD="$(cat /bootstrap/admin-password)"
    export HEALTH_DB_PASSWORD="$(cat /bootstrap/health-password)"
    exec psql -X -v ON_ERROR_STOP=1
  ' <<'SQL'
\getenv health_password HEALTH_DB_PASSWORD
BEGIN;
SELECT 'CREATE ROLE gas_health LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gas_health') \gexec
ALTER ROLE gas_health WITH PASSWORD :'health_password';
SELECT format('GRANT CONNECT ON DATABASE %I TO gas_health', current_database()) \gexec
COMMIT;
SQL
rm -f -- "$work/admin-password"

cat > "$work/enable-rds-health.sh" <<'INSTALL_HEALTH'
${install_rds_health}
INSTALL_HEALTH
bash "$work/enable-rds-health.sh" "$work/health-password" "$work/rds-ca.pem"

(
  cd /opt/gas-tp/app
  export RDS_HOST='${rds_host}'
  export AWS_REGION='${aws_region}'
  export RDS_PASSWORD_PARAM='${rds_password_parameter}'
  make load-rds
)
