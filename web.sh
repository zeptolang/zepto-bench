#!/bin/sh
# Run a command in a container with everything the web benchmark needs, in this folder.
here=$(cd "$(dirname "$0")" && pwd)
docker inspect zepto-web >/dev/null 2>&1 || docker run -d --rm --name zepto-web --network none --user "$(id -u):$(id -g)" \
    -v "$here/..:$here/.." langbench-web sleep infinity >/dev/null
exec docker exec -i -w "$here" zepto-web "$@"
