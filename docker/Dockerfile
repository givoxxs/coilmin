# Coilmin as one container: the API serves the built screens, searches run as child processes, data lives in /data.
FROM node:24-bookworm-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.13-slim-bookworm
LABEL org.opencontainers.image.title="Coilmin" org.opencontainers.image.version="1.0.0" \
      org.opencontainers.image.vendor="Phan Văn Toàn" org.opencontainers.image.licenses="PolyForm-Noncommercial-1.0.0"
COPY requirements.txt /tmp/
RUN pip install -q --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt \
 && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin coilmin \
 && install -d -o coilmin -g coilmin /data /var/cache/coilmin
WORKDIR /app
COPY LICENSE COMMERCIAL.md THIRD_PARTY.md ./
COPY engine/ engine/
COPY server/ server/
COPY checker/ checker/
COPY samples/ samples/
COPY --from=web /web/dist web/dist
ENV PYTHONPATH=/app/engine:/app/server PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    NUMBA_CACHE_DIR=/var/cache/coilmin COILMIN_DATA=/data COILMIN_WEB=/app/web/dist COILMIN_SAMPLES=/app/samples
USER coilmin
RUN python -m coilmin.warm
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --start-interval=1s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
CMD ["sh", "-c", "python -m coilmin.warm && exec uvicorn coilmin_server.app:app --host 0.0.0.0 --port 8000 --no-server-header --no-access-log --timeout-graceful-shutdown 5"]
