# CI builds both releases locally. Cloud Shell uses each role's pinned registry digest.
ARG API_IMAGE
ARG WORKER_IMAGE
FROM ${API_IMAGE} AS api
FROM ${WORKER_IMAGE} AS worker
FROM postgres:17.12-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHON_DOTENV_DISABLED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 EMLIS_TEST_PG_BIN=/usr/lib/postgresql/17/bin
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates libbz2-1.0 libexpat1 libffi8 liblzma5 libsqlite3-0 libuuid1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=api /usr/local/ /usr/local/
# PyPI psycopg[binary] wheels for CPython 3.12 on linux/amd64. Keep the API's dependencies.
RUN ldconfig && printf '%s\n' \
    'psycopg==3.3.6 --hash=sha256:a1db9f7148b06a28606767efaca51fa6f9398c5c0a3810519be69d7000bdb631' \
    'psycopg-binary==3.3.6 --hash=sha256:1679a1cb93fbe5a6d1fd58d82cbddcc6fcb8c61446ba7cae6eb2a7b19bc585de' \
    > /tmp/measure.txt \
    && python -m pip install --no-cache-dir --only-binary=:all: --no-deps --require-hashes -r /tmp/measure.txt \
    && rm /tmp/measure.txt && python -m pip check
COPY --from=api /app/ /app/
COPY --from=worker /app/ /worker/
WORKDIR /trial
COPY trial.py split.py database.py schema.json entry.py cmee.py /trial/ops/cloud_run/live/measure/
RUN chmod -R a+rX,a-w /trial
ENV HOME=/tmp
USER postgres
# Both processes share the API's Python installation. Reject worker pin drift.
RUN test "$(id -u)" != 0 && test -x "$EMLIS_TEST_PG_BIN/initdb" \
    && test -z "$(find /trial /app /worker -writable -print -quit)" \
    && python -B -c 'from pathlib import Path; pins = lambda root: set(Path(root, "constraints.txt").read_text().splitlines()); assert pins("/worker") <= pins("/app")' \
    && python -B -c 'import fastapi, httpx, psycopg, sqlite3; assert psycopg.pq.__impl__ == "binary"'
ENTRYPOINT ["python", "-B", "-m", "ops.cloud_run.live.measure.entry"]
CMD []
