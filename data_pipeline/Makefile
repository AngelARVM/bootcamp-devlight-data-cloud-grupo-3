.PHONY: smoke-test
smoke-test:
	sudo env INGESTION_DATA_DIR="$$PWD/data" docker compose -f docker-compose.yml run --rm --build loader
	
.PHONY: psql

psql:
	docker compose up -d --wait db
	docker compose exec db sh -c 'exec psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'
	
.PHONY: dump-analitica

dump-analitica:
	docker compose up -d --wait db
	@set -eu; \
	tmp=$$(mktemp ./data/.analitica.XXXXXX); \
	trap 'rm -f "$$tmp"' EXIT; \
	docker compose exec -T db sh -c \
		'exec pg_dump -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" --schema=analitica --no-owner --no-privileges' \
		> "$$tmp"; \
	mv "$$tmp" ./data/analitica.sql
