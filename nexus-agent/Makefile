.PHONY: help check format lint test sync sync-dev lock migrate demo-flow docker-migrate docker-demo-flow start-api-dev start-docker-dev stop-docker-dev logs-docker-dev start-docker stop-docker

COMPOSE_DEV := docker compose -f docker/docker-compose.dev.yml
UV := uv
export DOCKER_BUILDKIT := 1

.DEFAULT_GOAL := help

help: ## Show available commands
	@echo "NEXUS Agent Platform — service commands"
	@echo ""
	@echo ">>> Dependencies"
	@echo ">  make sync                   uv sync (runtime deps)"
	@echo ">  make sync-dev               uv sync with dev group"
	@echo ">  make lock                   uv lock (after editing pyproject.toml)"
	@echo ""
	@echo ">>> Development Commands"
	@echo ">  make check                  Format, lint, and test"
	@echo ">  make format                 Ruff format"
	@echo ">  make lint                   Ruff check"
	@echo ">  make test                   pytest"
	@echo ">  make migrate                Run Alembic migrations (alembic upgrade head)"
	@echo ">  make demo-flow              Run end-to-end demo script (--mode in-process by default)"
	@echo ">  make start-api-dev          FastAPI with reload (port 8001, UI at /ui)"
	@echo ""
	@echo ">>> Deployment Commands (Docker — reuses VM Postgres :5432 & Redis :6330)"
	@echo ">  make start-docker-dev       Build, run migrations inside Docker, and start nexus-agent container"
	@echo ">  make docker-migrate         Run Alembic migrations inside Docker container"
	@echo ">  make docker-demo-flow       Run E2E demo inside Docker container"
	@echo ">  make stop-docker-dev        Stop nexus-agent container"
	@echo ">  make logs-docker-dev        Tail nexus-agent container logs"
	@echo ">  make start-docker           Alias for start-docker-dev"
	@echo ">  make stop-docker            Alias for stop-docker-dev"

check: format lint test

format:
	$(UV) run ruff format src tests scripts

lint:
	$(UV) run ruff check src tests scripts

test:
	$(UV) run pytest -v

sync:
	$(UV) sync

sync-dev:
	$(UV) sync --group dev

lock:
	$(UV) lock

migrate:
	$(UV) run alembic upgrade head

demo-flow:
	$(UV) run python scripts/run_demo_flow.py --mode $(or $(MODE),in-process)

start-api-dev:
	$(UV) run uvicorn presentation.api.app:app --app-dir src --reload --host 0.0.0.0 --port $(or $(PORT),8001)

docker-migrate:
	$(COMPOSE_DEV) run --rm --no-deps api uv run --no-sync alembic upgrade head

docker-demo-flow:
	$(COMPOSE_DEV) run --rm --no-deps api uv run --no-sync python scripts/run_demo_flow.py --mode $(or $(MODE),in-process)

start-docker-dev:
	$(COMPOSE_DEV) build
	$(COMPOSE_DEV) down --remove-orphans
	$(COMPOSE_DEV) run --rm --no-deps api uv run --no-sync alembic upgrade head
	$(COMPOSE_DEV) up -d

stop-docker-dev:
	$(COMPOSE_DEV) down --remove-orphans

logs-docker-dev:
	$(COMPOSE_DEV) logs -f

start-docker: start-docker-dev

stop-docker: stop-docker-dev
