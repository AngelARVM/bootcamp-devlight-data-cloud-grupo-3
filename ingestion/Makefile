.PHONY: smoke-test
smoke-test:
	sudo env INGESTION_DATA_DIR="$$PWD/data" docker compose -f docker-compose.yml run --rm --build loader
