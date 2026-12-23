#!/bin/sh
# Try the screens against the real server:  docker/dev-app.sh 8080  then open http://127.0.0.1:8080
# One development container with the API and the Vite dev server (changes in web/src show at once), with an empty data
# folder that is thrown away at the end. The API itself does not reload: restart after changes in server/ or engine/.
# COILMIN_PASSWORD=... switches the login on, CPUS=2 limits the cores.
set -e
port=${1:?usage: docker/dev-app.sh <port>}
case $port in *[!0-9]*) echo "the port must be a number" >&2; exit 2 ;; esac
cd "$(dirname "$0")/.."

export PORT="$port"
exec ./dev.sh sh -c '
  port=$1
  export COILMIN_DATA=$(mktemp -d) COILMIN_PASSWORD=$2
  cd /app/web
  # the installed packages live in a volume; refresh them only when the lock file is newer
  [ node_modules/.package-lock.json -nt package-lock.json ] || npm ci --no-audit --no-fund
  trap "kill 0" INT TERM EXIT
  uvicorn coilmin_server.app:app --host 127.0.0.1 --port 8000 &
  api=$!
  npx vite --host 0.0.0.0 --port "$port" --strictPort &
  web=$!
  # if one of the two ends, end the other as well
  while kill -0 $api 2>/dev/null && kill -0 $web 2>/dev/null; do sleep 1; done
' dev-app "$port" "${COILMIN_PASSWORD:-}"
