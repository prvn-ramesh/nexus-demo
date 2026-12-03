.PHONY: help check format lint test sync sync-dev lock migrate seed simulate docker-migrate docker-seed docker-simulate start-infra stop-infra start-api-dev start-celery-worker-dev start-celery-beat-dev start-docker-dev stop-docker-dev logs-docker-dev start-docker stop-docker

COMPOSE_INFRA := docker compose -f docker-compose.yml
COMPOSE_DEV := docker compose -f docker/docker-compose.dev.yml
UV := uv
export DOCKER_BUILDKIT := 1

.DEFAULT_GOAL := help

help: ## Show available commands
	@echo "UNO Mock Bank — service commands"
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
	@echo ">  make seed                   Seed deterministic bank data, PDFs, emails, and circulars"
	@echo ">  make simulate [SCENARIO=all]  Run event simulator (prefactor-spike|bsf-notice|loan-submission|sec-anomaly|bsp-circular|all)"
	@echo ">  make start-api-dev          FastAPI with reload (port 8000, UI at /ui)"
	@echo ">  make start-celery-worker-dev  Celery worker"
	@echo ">  make start-celery-beat-dev    Celery beat scheduler"
	@echo ""
	@echo ">>> Deployment Commands (Docker — reuses VM Postgres :5432 & Redis :6330)"
	@echo ">  make start-infra            Start MinIO (:9000/:9001) & Mailpit (:1025/:8025)"
	@echo ">  make stop-infra             Stop MinIO & Mailpit"
	@echo ">  make start-docker-dev       Build, run migrations + idempotent seed inside Docker, and start all services"
	@echo ">  make docker-migrate         Run Alembic migrations inside Docker container"
	@echo ">  make docker-seed            Run idempotent seeder inside Docker container"
	@echo ">  make docker-simulate [SCENARIO=all]  Run simulator inside Docker container"
	@echo ">  make stop-docker-dev        Stop mock-bank containers"
	@echo ">  make logs-docker-dev        Tail mock-bank container logs"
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

seed:
	$(UV) run python scripts/seed_mock_bank.py

simulate:
	$(UV) run python scripts/simulate_events.py --scenario $(or $(SCENARIO),all)

start-infra:
	$(COMPOSE_DEV) up -d minio mailpit

stop-infra:
	$(COMPOSE_DEV) stop minio mailpit

start-api-dev:
	$(UV) run uvicorn presentation.api.app:app --app-dir src --reload --host 0.0.0.0 --port $(or $(API_PORT),8000)

start-celery-worker-dev:
	$(UV) run celery -A infrastructure.celery.celery_app worker --loglevel=info

start-celery-beat-dev:
	$(UV) run celery -A infrastructure.celery.celery_app beat --loglevel=info

docker-migrate:
	$(COMPOSE_DEV) run --rm --no-deps api uv run --no-sync alembic upgrade head

docker-seed:
	$(COMPOSE_DEV) up -d minio mailpit
	$(COMPOSE_DEV) run --rm api uv run --no-sync python scripts/seed_mock_bank.py

docker-simulate:
	$(COMPOSE_DEV) run --rm api uv run --no-sync python scripts/simulate_events.py --scenario $(or $(SCENARIO),all)

start-docker-dev:
	$(COMPOSE_DEV) build
	$(COMPOSE_DEV) down --remove-orphans
	$(COMPOSE_DEV) up -d minio mailpit
	$(COMPOSE_DEV) run --rm --no-deps api uv run --no-sync alembic upgrade head
	$(COMPOSE_DEV) run --rm api uv run --no-sync python scripts/seed_mock_bank.py
	$(COMPOSE_DEV) up -d

stop-docker-dev:
	$(COMPOSE_DEV) down --remove-orphans

logs-docker-dev:
	$(COMPOSE_DEV) logs -f

start-docker: start-docker-dev

stop-docker: stop-docker-dev
