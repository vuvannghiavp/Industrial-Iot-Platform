.PHONY: install run migrate seed test lint format clean

# Paths
VENV := .venv
PYTHON := $(VENV)/Scripts/python.exe
PIP := $(VENV)/Scripts/pip.exe
ALEMBIC := $(VENV)/Scripts/alembic.exe
UVICORN := $(VENV)/Scripts/uvicorn.exe

# --- Setup ---
install:
	python -m venv $(VENV)
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt

# --- Run ---
run:
	$(UVICORN) app.main:app --host 127.0.0.1 --port 8000 --reload

# --- Migration ---
migrate:
	$(ALEMBIC) upgrade head

migrate-create:
	@read -p "Migration name: " name; $(ALEMBIC) revision --autogenerate -m "$(name)"

# --- Seed ---
seed:
	@echo "Run seed files manually in DBeaver or psql:"
	@echo "  psql -d smarthome -f db/seeds/01_roles_and_admin.sql"

# --- Test ---
test:
	$(PYTHON) -m pytest tests/ -v

# --- Lint / Format ---
lint:
	$(PYTHON) -m ruff check app/ tests/ 2>/dev/null || echo "ruff not installed"

format:
	$(PYTHON) -m black app/ tests/ 2>/dev/null || echo "black not installed"

# --- Clean ---
clean:
	rm -rf $(VENV) __pycache__ .pytest_cache
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'