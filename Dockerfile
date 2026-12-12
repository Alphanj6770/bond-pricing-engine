# Base image pinned by digest (the multi-arch index for python:3.12-slim-bookworm, resolved 2026-12-11).
# Validated on linux/arm64 locally and on native linux/amd64 in GitHub Actions.
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ENV PYTHONHASHSEED=0 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    ORACLE_REQUIRED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.lock ./
RUN pip install --require-hashes --no-deps -r requirements.lock

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-deps --no-build-isolation .

COPY sample_data ./sample_data
COPY api ./api
COPY tests ./tests
COPY benchmarks ./benchmarks
COPY scripts ./scripts
COPY schemas ./schemas
COPY examples ./examples
RUN mkdir -p results

# Source identity (set by `make build`; last so it never invalidates the dependency layers above).
ARG SOURCE_REV=unknown
ENV BONDFORGE_COMMIT=$SOURCE_REV
LABEL bondforge.source_rev=$SOURCE_REV

CMD ["python", "-m", "bondforge", "demo"]
