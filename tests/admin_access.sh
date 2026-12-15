#!/bin/sh
# Run against disposable storage only. The fixture resets roles to simulate an upgrade.
set -eu
cd "$(dirname "$0")"
cid=$(docker run --pull never --network none -d "${1:-modulex:local}")
cleanup() { docker stop -t 60 "$cid" >/dev/null || true; docker rm -v "$cid" >/dev/null; }
trap cleanup EXIT
for i in $(seq 1 60); do
    [ "$(docker inspect -f '{{.State.Health.Status}}' "$cid")" != healthy ] || break
    sleep 2
done
[ "$(docker inspect -f '{{.State.Health.Status}}' "$cid")" = healthy ]
docker exec -i "$cid" /opt/modulex/py/.venv/bin/python -IB - <admin_access.py
