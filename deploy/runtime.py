"""Start one private installation. Only the reverse proxy listens outside loopback."""
from __future__ import annotations

import contextlib
import http.client
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import signal
import socket
import subprocess
import tempfile
import shutil
import sys
import time

import hosting
from volume import data_path, exclusive, native_home
from postgres_config import SECRET_NAMES, connection

NATIVE = sys.argv[1:] == ["native"]
ROOT = Path(__file__).resolve().parents[1]
HOME = native_home().resolve()
DATA = data_path(NATIVE)
ASSETS = HOME / "runtime" if NATIVE else ROOT
WEB = ROOT / "web/.next/standalone" if NATIVE else ROOT / "web"
PRIVATE = DATA / "private"
PG = DATA / "postgres"
HOST = "127.0.0.1"
PUBLIC_PORT = int(os.getenv("MODULEX_PORT", "8080")) if NATIVE else 8080


def internal_ports():
    if not NATIVE:
        return 5432, 6379, 8000, 3001, 3000
    with contextlib.ExitStack() as stack:
        # Reserve the public port as well. An in-use port must fail before opening the volume.
        ingress = stack.enter_context(socket.socket())
        ingress.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            ingress.bind((HOST, PUBLIC_PORT))
        except OSError:
            raise SystemExit("Choose a free loopback port with MODULEX_PORT") from None
        ports = []
        for _ in range(5):
            probe = stack.enter_context(socket.socket())
            probe.bind((HOST, 0))
            ports.append(probe.getsockname()[1])
        return ports


DB_PORT, CACHE_PORT, API_PORT, WS_PORT, WEB_PORT = internal_ports()
RUN = Path(tempfile.mkdtemp(prefix="mx-", dir="/tmp")) if NATIVE else Path("/run/modulex")
BASE = {"PATH": os.environ["PATH"], "LANG": "C.UTF-8", "TZ": "UTC", "PYTHONDONTWRITEBYTECODE": "1"}
PROCESSES: dict[str, subprocess.Popen] = {}
PHASE = "initialization"


def announce(status: str):
    # Only static lifecycle messages belong on the container's logging stream.
    print(f"ModuleX | {status}", flush=True)


def stage(label: str):
    global PHASE
    PHASE = label
    announce(label)


def account(name: str) -> dict:
    if NATIVE:
        return dict(umask=0o077)
    record = pwd.getpwnam(name)
    return dict(user=record.pw_uid, group=record.pw_gid, extra_groups=[], umask=0o077)


def directory(path: Path, user: str, mode: int = 0o700):
    if path.is_symlink():
        raise ValueError("Unexpected symbolic link in data directory")
    path.mkdir(exist_ok=True, mode=mode)
    if NATIVE:
        os.chmod(path, 0o700)
        return
    record = pwd.getpwnam(user)
    os.chown(path, record.pw_uid, record.pw_gid)
    os.chmod(path, mode)


def secret(name: str, generate: bool) -> str:
    path = PRIVATE / name
    if path.is_symlink():
        raise ValueError("Unexpected symbolic link in private directory")
    if not path.exists() and generate:
        new = PRIVATE / ("." + name + "." + secrets.token_hex(4))
        with new.open("x") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(secrets.token_urlsafe(48) + "\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(new, path)
    value = path.read_text().strip()
    valid = hosting.valid_code(value) if name == "SETUP_TOKEN" else re.fullmatch(r"[A-Za-z0-9_-]{43,128}", value)
    if not valid:
        raise ValueError("Invalid installation key")
    return value


def start(name: str, argv: list[str], user: str, env: dict | None = None, *, cwd=ROOT, config=None):
    proc = subprocess.Popen(
        argv, cwd=cwd, env={**BASE, "HOME": str(RUN / user), **(env or {})},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        stdin=subprocess.PIPE if config else subprocess.DEVNULL,
        start_new_session=True, **account(user),
    )
    PROCESSES[name] = proc
    if config:
        proc.stdin.write(config.encode())
        proc.stdin.close()
    return proc


def check_processes():
    for name, child in PROCESSES.items():
        if child.poll() is not None:
            stage(f"{name} stopped unexpectedly")
            raise RuntimeError("Child stopped")


def wait_until(probe, timeout=100):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        check_processes()
        if probe():
            return
        time.sleep(0.25)
    raise TimeoutError("Service did not become ready")


def listening(port: int) -> bool:
    try:
        with socket.create_connection((HOST, port), timeout=1):
            return True
    except OSError:
        return False


def healthy(port: int, url: str, headers=None) -> bool:
    conn = http.client.HTTPConnection(HOST, port, timeout=2)
    try:
        conn.request("GET", url, headers=headers or {})
        return conn.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def database(password: str):
    owner = pwd.getpwuid(os.getuid()).pw_name if NATIVE else "postgres"
    role = "modulex_app" if owner == "modulex" else "modulex"
    directory(PG, "postgres")
    directory(RUN / "postgres", "postgres")
    if not (PG / "PG_VERSION").exists():
        subprocess.run(
            ["initdb", "-D", str(PG), "--auth-local=peer", "--auth-host=scram-sha-256",
             "--encoding=UTF8", "--locale=C" if NATIVE else "--locale=C.UTF-8", "--username", owner],
            check=True, cwd=PG, env=BASE, capture_output=True, **account("postgres"),
        )
    start("PostgreSQL", [
        "postgres", "-D", str(PG), "-k", str(RUN / "postgres"), "-p", str(DB_PORT), "-h", HOST,
        "-c", "log_statement=none", "-c", "log_min_error_statement=panic",
        "-c", "password_encryption=scram-sha-256", "-c", "max_connections=160",
    ], "postgres", cwd=PG)

    def sql(query, db="postgres", *, check=True):
        return subprocess.run(
            ["psql", "-qXAt", "-v", "ON_ERROR_STOP=1", "-h", str(RUN / "postgres"), "-p", str(DB_PORT), "-d", db],
            input=query, text=True, cwd=PG, env=BASE, capture_output=True, check=check, timeout=10,
            **account("postgres"),
        )

    wait_until(lambda: sql("SELECT 1", check=False).returncode == 0)
    if not sql(f"SELECT 1 FROM pg_roles WHERE rolname='{role}'").stdout.strip():
        # Password has already been restricted to the base64url alphabet above.
        sql(f"CREATE ROLE {role} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD '{password}'")
    if not sql("SELECT 1 FROM pg_database WHERE datname='modulex'").stdout.strip():
        sql(f"CREATE DATABASE modulex OWNER {role}")
    sql("CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm;", "modulex")
    return f"postgresql://{role}:{password}@{HOST}:{DB_PORT}/modulex"


def external_database(path: Path):
    if NATIVE or PG.exists():
        raise ValueError("Use a fresh container without a local database")
    config = json.loads(path.read_text())
    dsn = connection(config)
    keys = {key: config[key] for key in SECRET_NAMES}
    # Retain the legacy installation marker for existing backups and database leases only.
    token = PRIVATE / "SETUP_TOKEN"
    if token.exists() and secret("SETUP_TOKEN", False) != keys["SETUP_TOKEN"]:
        raise ValueError("Installation volume does not match the mounted settings")
    if not token.exists():
        with token.open("x") as output:
            output.write(keys["SETUP_TOKEN"] + "\n")
    ca = Path(os.getenv("MODULEX_CA_FILE", "/etc/ssl/certs/ca-certificates.crt"))
    trusted = RUN / "database-ca.pem"
    trusted.write_bytes(ca.read_bytes())
    trusted.chmod(0o644)
    tls = {"PGSSLROOTCERT": str(trusted), "PGSSLMODE": "verify-full",
           "PGCONNECT_TIMEOUT": "10", "PGTCPUSER_TIMEOUT": "30000"}
    fingerprint = hashlib.sha256("\0".join(keys[k] for k in SECRET_NAMES).encode()).hexdigest()
    ready = RUN / "modulex/database-ready"
    ready.unlink(missing_ok=True)
    start("database lease", [".venv/bin/python", str(ROOT / "deploy/database_guard.py")],
          "modulex", {**tls, "DATABASE_URL": dsn, "INSTALLATION_DIGEST": fingerprint},
          cwd=ROOT / "py")
    wait_until(ready.exists, 45)
    return dsn, keys, tls


def queue():
    # PostgreSQL owns durable jobs, files and workflow state. This process is ephemeral.
    password = secrets.token_urlsafe(48)
    start("Valkey", ["valkey-server", "-"], "queue", cwd=RUN / "queue", config=(
        f"bind {HOST}\nrequirepass {password}\nprotected-mode yes\nport {CACHE_PORT}\n"
        'save ""\nappendonly no\nloglevel warning\n'
    ))
    wait_until(lambda: listening(CACHE_PORT))
    return f"redis://:{password}@{HOST}:{CACHE_PORT}/0"


def origin():
    return hosting.public_origin(PUBLIC_PORT, NATIVE)


def launch():
    os.umask(0o077)
    stage("checking PUBLIC_URL")
    url, host, scheme = origin()
    if NATIVE and (host not in ("localhost", HOST) or scheme != "http" or os.geteuid() == 0):
        raise ValueError("Native mode requires a loopback URL and a regular user")
    stage("opening installation volume")
    hosting.check_storage(DATA, bool(os.getenv("MODULEX_DATABASE_CONFIG")))
    if NATIVE:
        DATA.chmod(0o700)
    directory(PRIVATE, "root")
    directory(RUN, "root", 0o711)
    for user in ["modulex", "queue", "web", "socket"]:
        directory(RUN / user, user)
    directory(RUN / "proxy", "www-data")
    directory(DATA / "files", "modulex")
    directory(DATA / "knowledge", "modulex")
    directory(WEB / ".next/cache", "web")
    external = os.getenv("MODULEX_DATABASE_CONFIG")
    tls = {}
    if external:
        stage("checking database TLS, extensions, installation keys and lease")
        dsn, keys, tls = external_database(Path(external))
    else:
        new = not (PG / "PG_VERSION").exists()
        if new and (PRIVATE / "SETUP_TOKEN").exists() and not (PRIVATE / "POSTGRES_PASSWORD").exists():
            raise ValueError("External installation requires its database settings")
        keys = {key: secret(key, new) for key in SECRET_NAMES}
        stage("starting PostgreSQL and pgvector")
        dsn = database(secret("POSTGRES_PASSWORD", new))
    stage("starting Valkey")
    cache = queue()
    runtime = {
        "DATABASE_URL": dsn.replace("postgresql:", "postgresql+asyncpg:", 1),
        "REDIS_URL": cache, "ENVIRONMENT": "production", "DEBUG": "false",
        "ALLOWED_HOSTS": url, "FRONTEND_URL": url, "BASE_URL": url + "/backend",
        "OAUTH_FRONTEND_REDIRECT_BASE": url, "MODULEX_LOCAL": "1",
        "KB_FILES_PATH": str(DATA / "knowledge"), "ORG_FILES_PATH": str(DATA / "files"),
        "TIKTOKEN_CACHE_DIR": str(ASSETS / "encodings"), "LANGSMITH_TRACING": "false",
        "LANGCHAIN_TRACING_V2": "false", "AWS_EC2_METADATA_DISABLED": "true",
        "MODULEX_MODEL_DIR": str(ASSETS / "model"), "ORT_DISABLE_TELEMETRY": "1",
        "MODULEX_WASI_DIR": str(ASSETS / "wasi"),
        "PROJECTS_BASE_DOMAIN": "localhost" if host in ("localhost", HOST) else "",
        "MODULEX_POSTGRES_FILES": "1" if external else "0",
        "LOG_LEVEL": "ERROR", **tls, **keys,
    }
    # Never pass unrelated host or deployment credentials into application processes.
    for key in os.environ:
        if key in {
            "MAX_STORAGE_BYTES", "MAX_PROJECTS", "MAX_WORKSPACE_MEMBERS", "MAX_KNOWLEDGE_BASES",
            "MAX_FILE_SIZE_BYTES", "API_REQUESTS_PER_MINUTE", "RUNS_PER_MINUTE",
            "MCP_GATEWAY_BASE_URL", "MCP_OAUTH_ENABLED", "MCP_OAUTH_ISSUER",
            "MCP_ALL_DEPLOYED_SCOPE_ENABLED", "PROJECTS_BASE_DOMAIN",
            "PROJECTS_CUSTOM_DOMAIN_CNAME_TARGET", "PROJECTS_CUSTOM_DOMAIN_VERIFICATION_ID",
            "MODULEX_CODE_PROVIDER", "E2B_API_KEY", "E2B_TEMPLATE", "E2B_ALLOW_NETWORK",
            "LOCAL_MODEL_BASE_URL", "LOCAL_MODEL_ID", "MODULEX_MODEL_BASE_URLS",
            "HTTP_EGRESS_ALLOWLIST",
        } or re.fullmatch(r"[A-Z0-9_]+_OAUTH2?_CLIENT_(ID|SECRET)", key):
            runtime[key] = os.environ[key]

    if obsidian_url := os.getenv("MODULEX_OBSIDIAN_URL"):
        runtime["MODULEX_OBSIDIAN_URL"] = obsidian_url
    if connector_ca := os.getenv("MODULEX_CONNECTOR_CA_FILE"):
        import ssl
        trusted = RUN / "connector-ca.pem"
        trusted.write_bytes(Path(connector_ca).read_bytes())
        trusted.chmod(0o644)
        ssl.create_default_context(cafile=str(trusted))
        runtime["MODULEX_CONNECTOR_CA_FILE"] = str(trusted)

    if settings_file := os.getenv("MODULEX_PROVIDER_CONFIG"):
        from provider_config import read_providers
        path = Path(settings_file)
        if NATIVE and (path.resolve().is_relative_to(ROOT) or path.stat().st_mode & 0o077):
            raise ValueError("Use a private provider file outside the checkout")
        runtime.update(read_providers(path))

    # The legacy volume marker is never an account credential.
    runtime.pop("SETUP_TOKEN", None)
    stage("preparing API and local schema")
    start("API", [".venv/bin/python", "-m", "uvicorn", "app.main:app", "--host", HOST,
                  "--port", str(API_PORT), "--no-access-log", "--proxy-headers",
                  "--forwarded-allow-ips", HOST], "modulex", runtime, cwd=ROOT / "py")
    wait_until(lambda: healthy(API_PORT, "/system/health"), 180)
    # Before opening ingress, provision privately. Never pass admin secrets to app services.
    admin_env = {k: os.environ[k] for k in ("MODULEX_ADMIN_EMAIL", "MODULEX_ADMIN_PASSWORD",
                 "MODULEX_DATABASE_CONFIG", "MODULEX_CA_FILE", "MODULEX_HOME") if k in os.environ}
    subprocess.run([".venv/bin/python", str(ROOT / "deploy/admin.py"), "--startup",
                    *(["--native"] if NATIVE else [])], check=True, timeout=45, cwd=ROOT / "py",
                   env={**BASE, **admin_env}, capture_output=True)
    stage("starting workers and collaboration")
    start("worker", [".venv/bin/python", "-m", "app.workers.run_worker", "-c", "2"],
          "modulex", runtime, cwd=ROOT / "py")
    common = {"NODE_ENV": "production", "FRONTEND_URL": url, "NEXT_TELEMETRY_DISABLED": "1"}
    socket_tls = {"NODE_EXTRA_CA_CERTS": tls["PGSSLROOTCERT"]} if tls else {}
    start("realtime", ["node", "dist/index.js"], "socket",
          {**common, **socket_tls, "PORT": str(WS_PORT), "DATABASE_URL": dsn, "REDIS_URL": cache}, cwd=ROOT / "realtime")
    start("web", ["node", "server.js"], "web",
          {**common, "PORT": str(WEB_PORT), "HOSTNAME": HOST,
           "MODULEX_INTERNAL_URL": f"http://{HOST}:{API_PORT}"}, cwd=WEB)
    wait_until(lambda: healthy(WS_PORT, "/health") and healthy(WEB_PORT, "/auth/login"))
    stage("starting ingress")
    template = (ROOT / "deploy/nginx.conf").read_text()
    if NATIVE:
        template = template.replace("/run/modulex", str(RUN))
        ports = {"8000": API_PORT, "3000": WEB_PORT, "3001": WS_PORT}
        template = re.sub(r"127\.0\.0\.1:(8000|3000|3001)\b",
                          lambda m: f"{HOST}:{ports[m.group(1)]}", template)
        template = template.replace("listen 8080", f"listen {HOST}:{PUBLIC_PORT}")
    # Only the Railway health hostname gets the additional probe route.
    probe = hosting.RAILWAY_PROBE if os.getenv("MODULEX_HOSTING") == "railway" else host
    template = template.replace("__PROBE_HOST__", probe)
    nginx = RUN / "proxy/nginx.conf"
    nginx.write_text(template.replace("__HOST__", host).replace("__SCHEME__", scheme))
    nginx.chmod(0o644)
    start("ingress", ["nginx", "-p", str(RUN / "proxy"), "-e", "/dev/null", "-c", str(nginx), "-g", "daemon off;"], "www-data")
    wait_until(lambda: healthy(PUBLIC_PORT, "/backend/system/health", {"Host": host}))
    announce(f"ready on port {PUBLIC_PORT}")
    if NATIVE:
        from native_control import serve
        return serve(HOME, PUBLIC_PORT, check_processes)
    while True:
        check_processes()
        time.sleep(0.5)


def stop():
    raise SystemExit(0)


def shutdown():
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    for name, proc in reversed(PROCESSES.items()):
        if proc.poll() is not None:
            continue
        with contextlib.suppress(ProcessLookupError):
            proc.send_signal(signal.SIGINT if name == "PostgreSQL" else signal.SIGTERM)
            try:
                proc.wait(timeout=20 if name == "PostgreSQL" else 6)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def main():
    if sys.argv[1:] == ["health"]:
        _, host, _ = origin()
        return int(not (healthy(PUBLIC_PORT, "/backend/system/health", {"Host": host})
                       and healthy(WS_PORT, "/health") and listening(WEB_PORT)))
    signal.signal(signal.SIGTERM, lambda *_: stop())
    signal.signal(signal.SIGINT, lambda *_: stop())
    try:
        with exclusive(DATA):
            try:
                launch()
            finally:
                shutdown()
    except Exception as exc:
        # Child tracebacks and shell arguments may contain plaintext credentials.
        announce(f"failed during {PHASE} ({type(exc).__name__})")
        return 1
    finally:
        if NATIVE:
            shutil.rmtree(RUN, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
