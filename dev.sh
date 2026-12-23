#!/bin/sh
# Run a command in the development image with this folder mounted, e.g.  ./dev.sh pytest -q
# CPUS limits the cores it may use, PORT publishes one port on 127.0.0.1.
set -e
cd "$(dirname "$0")"
docker image inspect coilmin-dev >/dev/null 2>&1 || docker build -q -t coilmin-dev -f docker/dev.Dockerfile . >/dev/null
[ -t 0 ] && tty=-t
exec docker run --rm -i $tty --cpus "${CPUS:-4}" ${PORT:+-p "127.0.0.1:$PORT:$PORT"} \
  -v "$PWD:/app" -v coilmin-dev-cache:/cache -v coilmin-dev-modules:/app/web/node_modules coilmin-dev "$@"
