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
