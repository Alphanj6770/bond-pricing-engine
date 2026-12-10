PY ?= .venv/bin/python
IMAGE ?= bondforge:latest

.PHONY: run run-local test test-api test-frontend oracle benchmark montecarlo check clean venv serve web

# One-command run: build the pinned image, then run the end-to-end demo inside it.
run:
	docker build -t $(IMAGE) .
	docker run --rm -v "$(CURDIR)/results:/app/results" $(IMAGE)

venv:
	uv venv --python 3.12 .venv
	uv pip install --python $(PY) --require-hashes -r requirements.lock
	uv pip install --python $(PY) --no-deps --no-build-isolation -e .

run-local:
	$(PY) -m bondforge demo

test:
	$(PY) -m pytest -m "not oracle"

test-api:
	$(PY) -m pytest -q api/test_endpoints.py

test-frontend:
	cd frontend && npm test && npm run build

oracle:
	ORACLE_REQUIRED=1 $(PY) -m pytest -m oracle

benchmark:
	$(PY) -m bondforge benchmark

montecarlo:
	$(PY) -m bondforge montecarlo

serve:
	$(PY) -m api

web:
	cd frontend && npm run dev

check:
	$(PY) -m ruff check src tests api
	MYPYPATH=src $(PY) -m mypy src api --ignore-missing-imports
	$(PY) -m pytest
	$(PY) -m pytest -q api/test_endpoints.py
	cd frontend && npm test && npm run build

clean:
	rm -rf results/* .pytest_cache .mypy_cache .ruff_cache
