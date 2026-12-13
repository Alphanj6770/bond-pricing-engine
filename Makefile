PY ?= .venv/bin/python
IMAGE ?= bondforge:latest
# Every `make run` / `make evaluate` writes to a FRESH directory under OUT_ROOT (gitignored), never into results/.
OUT_ROOT ?= runs
# Input directory for `make evaluate` (bonds.json, calendars.json, market.json), mounted read-only.
IN ?= tests/fixtures/unseen_zero
ENGINE ?= batch
# Lets CI find and remove only the container it started.
RUN_LABEL ?= manual
# Source identity stamped into the image (label + BONDFORGE_COMMIT): the full commit, plus -dirty if the worktree differs.
REV := $(shell r=$$(git rev-parse HEAD 2>/dev/null) && { [ -z "$$(git status --porcelain 2>/dev/null)" ] && echo $$r || { h=$$({ git diff HEAD 2>/dev/null; git ls-files --others --exclude-standard -z 2>/dev/null | xargs -0 -I{} sh -c 'printf "%s\0" "{}"; cat "{}" 2>/dev/null'; } | shasum -a 256 | cut -c1-12); echo $$r-dirty-$$h; }; } || echo unknown)
# Optional files inside IN= that `make evaluate-all` picks up: demand.csv (+ CONTROLS/INSTRUMENTS) and quotes.csv.
CONTROLS ?=
INSTRUMENTS ?=
ALLOW_STALE ?= 0
DOCKER_RUN = docker run --rm --network none --label bondforge.run=$(RUN_LABEL) --user "$$(id -u):$$(id -g)"
# Demo-generated files in results/ (benchmark.*, montecarlo.*, oracle_matrix.csv are committed evidence, never listed here).
GENERATED = prices.json prices.csv cashflows.csv risk.csv scenarios.csv verify.json elasticity.json benchmark_mini.json report.md DEMO_FAILED.txt analytics.json analytics.csv key_rates.csv

.PHONY: build run check-image print-rev evaluate evaluate-fresh evaluate-all run-local test test-api test-frontend oracle benchmark bench-parallel montecarlo check clean venv serve web coverage analyze

build:
	docker build --build-arg SOURCE_REV=$(REV) -t $(IMAGE) .

# The documented one-command route: build the pinned image, then run the end-to-end demo OFFLINE (--network none)
# into a new directory whose absolute host path is printed. A failed run keeps its own directory and exits nonzero.
run: build
	@out=$$(./scripts/new_run_dir.sh "$(OUT_ROOT)" demo) && \
	echo "demo output directory: $$out" && \
	$(DOCKER_RUN) --mount "type=bind,source=$$out,target=/out" $(IMAGE) python -m bondforge demo --out /out && \
	echo "demo artifacts written to: $$out"

# Price your own portfolio with the existing CLI: read-only input mount, fresh output directory, batch engine, strict.
# Shared by `evaluate` and `evaluate-all`: build the image if it is missing, and REFUSE to run an image whose recorded
# source revision differs from the tree (ALLOW_STALE=1 overrides with a warning; `make evaluate-fresh` rebuilds instead).
check-image:
	@docker image inspect $(IMAGE) >/dev/null 2>&1 || { echo "image $(IMAGE) not found: building it first" >&2; $(MAKE) --no-print-directory build; }
	@have=$$(docker image inspect $(IMAGE) --format '{{ index .Config.Labels "bondforge.source_rev" }}' 2>/dev/null); \
	if [ "$$have" != "$(REV)" ]; then \
	  echo "image $(IMAGE) was built from source revision '$$have' but the tree is at '$(REV)': it may run obsolete code" >&2; \
	  if [ "$(ALLOW_STALE)" = "1" ]; then echo "WARNING: continuing because ALLOW_STALE=1" >&2; \
	  else echo "refusing to evaluate: run 'make evaluate-fresh' (or 'make build'), or set ALLOW_STALE=1" >&2; exit 1; fi; fi

print-rev:
	@echo $(REV)

# IN=dir with bonds.json, calendars.json, market.json.
evaluate: check-image
	@in=$$(cd "$(IN)" && pwd -P) && out=$$(./scripts/new_run_dir.sh "$(OUT_ROOT)" evaluate) && \
	echo "input (read-only): $$in" && echo "evaluate output directory: $$out" && \
	$(DOCKER_RUN) --mount "type=bind,source=$$in,target=/input,readonly" --mount "type=bind,source=$$out,target=/out" \
	  $(IMAGE) python -m bondforge price --bonds /input/bonds.json --calendars /input/calendars.json \
	  --market /input/market.json --engine $(ENGINE) --strict --output /out/prices.json --csv /out/prices.csv && \
	echo "evaluate artifacts written to: $$out"

# Rebuild the image from the current tree, then evaluate: never uses a stale image.
evaluate-fresh: build
	@$(MAKE) --no-print-directory evaluate

# The general evaluator: price + verify + risk + explain, plus analytics / elasticity when quotes.csv / demand.csv are in
# IN. Writes a completion manifest.json into a fresh directory. Offline, read-only input, non-root. Same freshness check.
evaluate-all: check-image
	@in=$$(cd "$(IN)" && pwd -P) && out=$$(./scripts/new_run_dir.sh "$(OUT_ROOT)" evaluate-all) && \
	extra="" && \
	{ [ ! -f "$$in/quotes.csv" ] || extra="$$extra --quotes /input/quotes.csv"; } && \
	{ [ ! -f "$$in/demand.csv" ] || extra="$$extra --demand /input/demand.csv --controls '$(CONTROLS)' --instruments '$(INSTRUMENTS)'"; } && \
	echo "input (read-only): $$in" && echo "evaluate-all output directory: $$out" && \
	$(DOCKER_RUN) --mount "type=bind,source=$$in,target=/input,readonly" --mount "type=bind,source=$$out,target=/out" \
	  $(IMAGE) sh -c "python -m bondforge evaluate-all --bonds /input/bonds.json --calendars /input/calendars.json \
	  --market /input/market.json --engine $(ENGINE) --strict --out /out $$extra" && \
	echo "evaluate-all artifacts and manifest.json written to: $$out"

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
