# Linux / macOS / Cloud Shell. On Windows use .\tasks.ps1 <task>.
PY ?= .venv/bin/python

.PHONY: setup run test lint ingest eval docker deploy
setup:
	python3.12 -m venv .venv && $(PY) -m pip install -e ".[dev]" && [ -f .env ] || cp .env.example .env
run:
	$(PY) -m uvicorn app.main:app --reload --port 8080
test:
	$(PY) -m pytest -q --timeout=25
lint:
	$(PY) -m ruff check .
ingest:
	$(PY) -m app.cli ingest
eval:
	$(PY) -m app.cli eval --out reports/eval.json
docker:
	docker build -t fixthings . && docker run --rm -p 8080:8080 -e AUTO_SEED_DEMO=true -e STORE_BACKEND=memory fixthings
deploy:
	./infra/deploy.sh
