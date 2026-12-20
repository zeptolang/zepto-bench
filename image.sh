#!/bin/sh
# Build the compiler from ../zepto and bake it into the benchmark images.
# The first one, langbench-toolchains:2026.12, comes from langbench (docker/Dockerfile).
set -e
cd "$(dirname "$0")"
./dev.sh sh -c 'cd ../zepto && CGO_ENABLED=0 go build -trimpath -o build/zepto .' < /dev/null
cp ../zepto/build/zepto zepto
docker build -q -t langbench-toolchains:2026.12-zepto -f Dockerfile .
cp zepto web/zepto
docker build -q -t langbench-web -f web/Dockerfile web
docker build -q -t langbench-web-zepto -f web/Dockerfile.zepto web
docker build -q -t langbench-web-strong -f web/Dockerfile.strong web
rm zepto web/zepto
