#!/bin/sh
# Run a command in a container with Go, GCC and Python, in this folder. The parent folder is mounted.
here=$(cd "$(dirname "$0")" && pwd)
docker inspect zepto-dev >/dev/null 2>&1 || docker run -d --rm --name zepto-dev --user "$(id -u):$(id -g)" \
    -v "$here/..:$here/.." "${IMAGE:-langbench-toolchains:2026.12}" sleep infinity >/dev/null
exec docker exec -i -w "$here" zepto-dev "$@"
