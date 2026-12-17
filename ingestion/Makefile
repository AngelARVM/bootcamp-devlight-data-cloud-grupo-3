.PHONY: smoke-test
smoke-test:
	sudo env INGESTION_DATA_DIR="$$PWD/data" docker compose -f docker-compose.yml run --rm --build loader
.PHONY: psql

psql:
	docker compose up -d --wait db
	docker compose exec db sh -c 'exec psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'
