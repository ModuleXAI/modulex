#!/bin/sh
# A new container with an anonymous data volume. No access to the project volume or the internet.
set -eu
cd "$(dirname "$0")"
image=${1:-modulex-community:local}
cid=$(docker run -d --network none --security-opt no-new-privileges:true --cap-drop ALL \
    --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add SETUID --cap-add SETGID --cap-add FOWNER --cap-add KILL \
    -e LOCAL_MODEL_ID=offline-test -e LOCAL_MODEL_BASE_URL=http://127.0.0.1:18093/v1 \
    "$image")
cleanup() {
    docker stop -t 60 "$cid" >/dev/null 2>&1 || true
    docker rm -v "$cid" >/dev/null
}
trap cleanup EXIT
trap 'exit 1' INT TERM
ready() {
    attempts=0
    until docker exec "$cid" python /opt/modulex/deploy/runtime.py health >/dev/null 2>&1; do
        attempts=$((attempts + 1))
        if [ "$attempts" -gt 120 ] || [ "$(docker inspect -f '{{.State.Running}}' "$cid")" != true ]; then
            docker logs "$cid" 2>&1 | grep -E '^ModuleX \| [a-zA-Z0-9() ._-]{1,85}$' | tail -10 >&2
            echo "Local installation failed to start" >&2
            exit 1
        fi
        sleep 2
    done
}
ready
docker exec -u modulex -i "$cid" python -B - <<'SOURCE_CHECK'
import os
from pathlib import Path

for name in ("py/app/main.py", "py/data/ai_knowledge/static_knowledge.json",
             "py/integrations/pyproject.toml", "deploy/runtime.py",
             "web/public/modulex-logo.svg", "web/server.js", "realtime/package.json",
             "realtime/dist/index.js"):
    source = Path("/opt/modulex") / name
    with source.open("rb") as handle:
        assert handle.read(1)
    assert not os.access(source, os.W_OK)
print("Application files are readable and immutable for the service account")
SOURCE_CHECK
docker cp installation.py "$cid":/tmp/installation.py
docker cp services.py "$cid":/tmp/services.py
docker cp local_provider.py "$cid":/tmp/local_provider.py
docker exec "$cid" /opt/modulex/py/.venv/bin/python /tmp/installation.py
count=$(docker exec -u postgres "$cid" psql -h /run/modulex/postgres -d modulex -qXAtc \
    "SELECT count(*) FROM pg_tables WHERE schemaname='public' AND tablename ~ '(credit|subscription|stripe|wallet|modulex_key)'")
test "$count" = 0
docker restart -t 60 "$cid" >/dev/null
ready
docker exec "$cid" /opt/modulex/py/.venv/bin/python /tmp/installation.py check-restart
docker exec -i "$cid" python -B - <<'LOCAL_RUNTIME_CHECK'
import os
from pathlib import Path

assert os.environ["ORT_DISABLE_TELEMETRY"] == "1"
assert not Path("/tmp/.ses").exists() and not Path("/root/.cache/Microsoft").exists()
assert not list(Path("/run/modulex").rglob(".onnxruntime"))
print("No ONNX Runtime telemetry cache after ingestion and queries")
LOCAL_RUNTIME_CHECK
logs=$(docker logs "$cid" 2>&1)
allowed='^ModuleX \| (checking PUBLIC_URL|opening installation volume|starting PostgreSQL and pgvector|starting Valkey|preparing API and local schema|starting workers and collaboration|starting ingress|ready on port 8080)$'
if [ -z "$logs" ] || printf '%s\n' "$logs" | grep -Eqv "$allowed"; then
    echo 'Unexpected container output' >&2
    exit 1
fi
echo "Offline installation passed."
