# Everything needed to build, test and run Coilmin without touching the host: Python, Node and the test tools.
FROM node:24-bookworm-slim AS node
FROM python:3.13-slim-bookworm
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
COPY requirements.txt requirements-dev.txt /tmp/
RUN pip install -q --no-cache-dir -r /tmp/requirements-dev.txt
ENV PYTHONPATH=/app/engine:/app/server:/app/checker/python NUMBA_CACHE_DIR=/cache/numba PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    npm_config_cache=/cache/npm npm_config_update_notifier=false RUFF_CACHE_DIR=/cache/ruff
WORKDIR /app
