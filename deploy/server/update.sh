#!/bin/sh
# Bring the server up to the latest main: pull, rebuild, restart (the data folder is kept).
set -e
cd "$(dirname "$0")"
git -C ../.. pull --ff-only
docker compose up -d --build
docker image prune -f >/dev/null
docker compose ps
