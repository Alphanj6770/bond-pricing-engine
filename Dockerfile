# Base image pinned by digest (the multi-arch index for python:3.12-slim-bookworm, resolved 2026-12-11).
# Only linux/arm64 has been built and tested by the author; the digest also resolves linux/amd64.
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
RUN mkdir -p results

CMD ["python", "-m", "bondforge", "demo"]
