.PHONY: up psql load

up:
	docker compose up -d --wait

psql: up
	docker compose exec db sh -c 'exec psql -U "$$POSTGRES_USER" -d postgres'

load: up
	@test -s gas.sql || { echo "Falta gas.sql o está vacío"; exit 1; }
	@printf '%s\n' \
		"SELECT 'CREATE DATABASE gas_analitica' WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'gas_analitica')" \
		'\gexec' | docker compose exec -T db sh -c \
		'exec psql -X -v ON_ERROR_STOP=1 -U "$$POSTGRES_USER" -d postgres -f -'
	docker compose exec -T db sh -c \
		'exec psql -X -v ON_ERROR_STOP=1 --single-transaction -U "$$POSTGRES_USER" -d gas_analitica -f -' \
		< gas.sql

.PHONY: load-rds

load-rds:
	@set -eu; \
	test -s gas.sql || { echo "Falta gas.sql o está vacío"; exit 1; }; \
	: "$${RDS_HOST:?Falta RDS_HOST}"; \
	ca=$$(mktemp); \
	trap 'rm -f "$$ca"' EXIT; \
	curl -fsSL --retry 3 --max-time 30 \
		https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem \
		-o "$$ca"; \
	chmod 644 "$$ca"; \
	PGPASSWORD=$$(aws ssm get-parameter \
		--region "$${AWS_REGION:-us-east-2}" \
		--name "$${RDS_PASSWORD_PARAM:-/gas-tp/rds/bootstrap}" \
		--with-decryption --query 'Parameter.Value' --output text --no-cli-pager); \
	export PGPASSWORD; \
	docker run --rm -i \
		-e PGHOST="$$RDS_HOST" -e PGPORT=5432 -e PGDATABASE=gas \
		-e PGUSER=gas_admin -e PGPASSWORD -e PGCONNECT_TIMEOUT=10 \
		-e PGSSLMODE=verify-full -e PGSSLROOTCERT=/tmp/rds-ca.pem \
		--mount "type=bind,source=$$ca,target=/tmp/rds-ca.pem,readonly" \
		postgres:19 psql -X -v ON_ERROR_STOP=1 --single-transaction -f - \
		< gas.sql
