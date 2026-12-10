PY ?= .venv/bin/python
IMAGE ?= bondforge:latest

.PHONY: run run-local test oracle benchmark montecarlo check clean venv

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

oracle:
	ORACLE_REQUIRED=1 $(PY) -m pytest -m oracle

benchmark:
	$(PY) -m bondforge benchmark

montecarlo:
	$(PY) -m bondforge montecarlo

check:
	$(PY) -m ruff check src tests
	$(PY) -m mypy
	$(PY) -m pytest

clean:
	rm -rf results/* .pytest_cache .mypy_cache .ruff_cache
