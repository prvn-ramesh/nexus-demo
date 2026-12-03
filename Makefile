.PHONY: help check format lint test sync sync-dev migrate seed docker-migrate docker-seed start-infra stop-infra start-docker-dev stop-docker-dev demo-flow

.DEFAULT_GOAL := help

help: ## Show available workspace commands
	@echo "UNO NEXUS Platform — workspace commands"
	@echo ""
	@echo ">>> Validation & Quality"
	@echo ">  make check              Format, lint, and test both mock-bank & nexus-agent"
	@echo ">  make test               Run pytest across both services"
	@echo ">  make lint               Run ruff check across both services"
	@echo ">  make format             Run ruff format across both services"
	@echo ""
	@echo ">>> Infrastructure & Database (reuses VM Postgres :5432 & Redis :6330)"
	@echo ">  make start-infra        Start mock-bank MinIO & Mailpit containers"
	@echo ">  make stop-infra         Stop mock-bank MinIO & Mailpit containers"
	@echo ">  make migrate            Run Alembic migrations in both mock-bank & nexus-agent"
	@echo ">  make seed               Seed deterministic UNO Mock Bank data"
	@echo ""
	@echo ">>> Docker Stacks (no host Python/uv sync required)"
	@echo ">  make start-docker-dev   Build, migrate & seed inside Docker, and start mock-bank (:8000/ui) + nexus-agent (:8001/ui)"
	@echo ">  make docker-migrate     Run Alembic migrations inside Docker containers"
	@echo ">  make docker-seed        Run idempotent seed inside mock-bank Docker container"
	@echo ">  make stop-docker-dev    Stop all NEXUS & Mock Bank containers"
	@echo ">  make demo-flow          Run cross-system end-to-end demo script"
	@echo ""
	@echo "Per-service commands:"
	@echo "  cd mock-bank && make help"
	@echo "  cd nexus-agent && make help"

sync:
	@$(MAKE) -C mock-bank sync
	@$(MAKE) -C nexus-agent sync

sync-dev:
	@$(MAKE) -C mock-bank sync-dev
	@$(MAKE) -C nexus-agent sync-dev

format:
	@$(MAKE) -C mock-bank format
	@$(MAKE) -C nexus-agent format

lint:
	@$(MAKE) -C mock-bank lint
	@$(MAKE) -C nexus-agent lint

test:
	@$(MAKE) -C mock-bank test
	@$(MAKE) -C nexus-agent test

check: format lint test

start-infra:
	@$(MAKE) -C mock-bank start-infra

stop-infra:
	@$(MAKE) -C mock-bank stop-infra

migrate:
	@$(MAKE) -C mock-bank migrate
	@$(MAKE) -C nexus-agent migrate

seed:
	@$(MAKE) -C mock-bank seed

docker-migrate:
	@$(MAKE) -C mock-bank docker-migrate
	@$(MAKE) -C nexus-agent docker-migrate

docker-seed:
	@$(MAKE) -C mock-bank docker-seed

start-docker-dev:
	@$(MAKE) -C mock-bank start-docker-dev
	@$(MAKE) -C nexus-agent start-docker-dev

stop-docker-dev:
	@$(MAKE) -C nexus-agent stop-docker-dev
	@$(MAKE) -C mock-bank stop-docker-dev
	@$(MAKE) -C mock-bank stop-infra

demo-flow:
	@$(MAKE) -C nexus-agent demo-flow
