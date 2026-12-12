PY ?= .venv/bin/python
IMAGE ?= bondforge:latest
# Every `make run` / `make evaluate` writes to a FRESH directory under OUT_ROOT (gitignored), never into results/.
OUT_ROOT ?= runs
# Input directory for `make evaluate` (bonds.json, calendars.json, market.json), mounted read-only.
IN ?= tests/fixtures/unseen_zero
ENGINE ?= batch
# Lets CI find and remove only the container it started.
RUN_LABEL ?= manual
DOCKER_RUN = docker run --rm --network none --label bondforge.run=$(RUN_LABEL) --user "$$(id -u):$$(id -g)"
# Demo-generated files in results/ (benchmark.*, montecarlo.*, oracle_matrix.csv are committed evidence, never listed here).
GENERATED = prices.json prices.csv cashflows.csv risk.csv scenarios.csv verify.json elasticity.json benchmark_mini.json report.md DEMO_FAILED.txt analytics.json analytics.csv key_rates.csv

.PHONY: build run evaluate run-local test test-api test-frontend oracle benchmark bench-parallel montecarlo check clean venv serve web coverage analyze

build:
	docker build -t $(IMAGE) .

# The documented one-command route: build the pinned image, then run the end-to-end demo OFFLINE (--network none)
# into a new directory whose absolute host path is printed. A failed run keeps its own directory and exits nonzero.
run: build
	@out=$$(./scripts/new_run_dir.sh "$(OUT_ROOT)" demo) && \
	echo "demo output directory: $$out" && \
	$(DOCKER_RUN) --mount "type=bind,source=$$out,target=/out" $(IMAGE) python -m bondforge demo --out /out && \
	echo "demo artifacts written to: $$out"

# Price your own portfolio with the existing CLI: read-only input mount, fresh output directory, batch engine, strict.
# Needs the image (run `make build` or `make run` first). IN=dir with bonds.json, calendars.json, market.json.
evaluate:
	@docker image inspect $(IMAGE) >/dev/null 2>&1 || { echo "image $(IMAGE) not found: run 'make build' first" >&2; exit 1; }
	@in=$$(cd "$(IN)" && pwd -P) && out=$$(./scripts/new_run_dir.sh "$(OUT_ROOT)" evaluate) && \
	echo "input (read-only): $$in" && echo "evaluate output directory: $$out" && \
	$(DOCKER_RUN) --mount "type=bind,source=$$in,target=/input,readonly" --mount "type=bind,source=$$out,target=/out" \
	  $(IMAGE) python -m bondforge price --bonds /input/bonds.json --calendars /input/calendars.json \
	  --market /input/market.json --engine $(ENGINE) --strict --output /out/prices.json --csv /out/prices.csv && \
	echo "evaluate artifacts written to: $$out"

venv:
	uv venv --python 3.12 .venv
	uv pip install --python $(PY) --require-hashes -r requirements.lock
	uv pip install --python $(PY) --no-deps --no-build-isolation -e .

# Local (non-Docker) demo into results/: the path `npm run sync-mocks` and the workbench read from.
run-local:
	$(PY) -m bondforge demo

test:
	$(PY) -m pytest -m "not oracle"

test-api:
	$(PY) -m pytest -q api/test_endpoints.py

test-frontend:
	cd frontend && npm test && npm run build

# Branch coverage of the engine (oracle tests included). Writes results/coverage.txt only when you redirect it yourself.
coverage:
	ORACLE_REQUIRED=1 $(PY) -m coverage run -m pytest tests
	$(PY) -m coverage report --fail-under=90

oracle:
	mkdir -p results
	@tmp=$$(mktemp results/.oracle_matrix.XXXXXX); \
	trap 'rm -f "$$tmp"' EXIT; \
	ORACLE_REQUIRED=1 BONDFORGE_ORACLE_MATRIX="$$tmp" $(PY) -m pytest -m oracle && \
	mv "$$tmp" results/oracle_matrix.csv

benchmark:
	$(PY) -m bondforge benchmark

# End-to-end parallel scaling (1/2/4 workers), each result checked identical to serial. Several minutes.
bench-parallel:
	$(PY) benchmarks/parallel_scaling.py

montecarlo:
	$(PY) -m bondforge montecarlo

# Relative value and key-rate risk on the sample portfolio and its synthetic quotes.
analyze:
	$(PY) -m bondforge analyze --bonds sample_data/bonds.json --calendars sample_data/calendars.json \
	  --market sample_data/market.json --quotes sample_data/quotes.csv --output results/analytics.json \
	  --csv results/analytics.csv --key-rates-csv results/key_rates.csv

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

# Removes per-invocation run directories and demo outputs only; committed evidence in results/ is kept.
clean:
	rm -rf runs .pytest_cache .mypy_cache .ruff_cache
	@if [ -d results ]; then cd results && rm -f $(GENERATED) explain_*.txt; fi
