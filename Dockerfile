# Hardened non-root self-hosted PR Sentinel container (optional deployment profile).
# NOTE: Not built/tested locally on dev host because Docker is not installed (RS-023).
FROM python:3.12-slim

RUN useradd --create-home --shell /usr/sbin/nologin sentinel
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY schemas ./schemas

RUN pip install --no-cache-dir ".[ast,server]" && \
    mkdir -p /data && chown -R sentinel:sentinel /data /app

USER sentinel
ENV PR_SENTINEL_DB_PATH=/data/state.db \
    PR_SENTINEL_SERVER_HOST=0.0.0.0 \
    PR_SENTINEL_SERVER_PORT=8088 \
    PR_SENTINEL_OFFLINE=true

EXPOSE 8088
CMD ["pr-sentinel", "serve"]
