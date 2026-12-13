"""Build and launch a loopback-only installation without system services."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

import native_control
from native_tools import use_private_tools
from volume import exclusive

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.getenv("MODULEX_HOME", "~/.local/share/modulex-community")).expanduser().resolve()
ASSETS = HOME / "runtime"


def require(commands):
    missing = [tool for tool in commands if shutil.which(tool) is None]
    if missing:
        raise SystemExit("Install the missing tools first: " + ", ".join(missing))


def check_runtime():
    require(["node", "postgres", "pg_config", "psql", "initdb", "valkey-server", "nginx"])
    share = Path(subprocess.check_output(["pg_config", "--sharedir"], text=True).strip())
    for extension in ["vector", "pg_trgm"]:
        if not (share / "extension" / f"{extension}.control").is_file():
            raise SystemExit(f"Install {extension} for the PostgreSQL version on PATH")
    if os.geteuid() == 0:
        raise SystemExit("Use an unprivileged account to run ModuleX locally")


def prepare():
    require(["uv", "bun", "npm"])
    os.umask(0o077)
    ASSETS.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Build with the same dependency locks as the Docker image. Never persist a user's
    # model credentials in Next's bundle or in the working tree.
    env = {k: os.environ[k] for k in (
        "PATH", "HOME", "LANG", "TMPDIR", "SSL_CERT_FILE", "XDG_CACHE_HOME", "NODE_EXTRA_CA_CERTS",
    ) if k in os.environ}
    if sys.platform == "darwin" and Path("/etc/ssl/cert.pem").is_file():
        env.setdefault("SSL_CERT_FILE", "/etc/ssl/cert.pem")
    env.update(NEXT_TELEMETRY_DISABLED="1", TIKTOKEN_CACHE_DIR=str(ASSETS / "encodings"))

    def step(folder, *command):
        subprocess.run(command, cwd=ROOT / folder, check=True, env=env)

    step("py", "uv", "sync", "--frozen", "--no-dev", "--no-install-project", "--inexact", "--python", "3.12")
    step("py", ".venv/bin/python", "-c", "import tiktoken; tiktoken.get_encoding('cl100k_base')")
    step("deploy", sys.executable, "download_model.py", str(ASSETS / "model"))
    step("deploy", sys.executable, "download_wasi.py", str(ASSETS / "wasi"))
    step("realtime", "npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund")
    step("realtime", "npm", "run", "build")
    step("web", "bun", "install", "--frozen-lockfile", "--ignore-scripts")
    step("web", "node", "node_modules/next/dist/bin/next", "build")
    step("web", "node", "dependency-notices.mjs")
    web = ROOT / "web"
    for path in ("public", ".next/static"):
        shutil.copytree(web / path, web / ".next/standalone" / path, dirs_exist_ok=True)
    print("Ready. Run python3 deploy/native.py start")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "start", "up", "status", "stop"))
    args = parser.parse_args()
    if HOME.is_relative_to(ROOT):
        parser.error("Choose a private MODULEX_HOME outside the source checkout")
    if args.action == "status":
        if port := native_control.request(HOME):
            native_control.show(port)
            return
        raise SystemExit("ModuleX is not ready or is stopped.")
    if args.action == "stop":
        native_control.stop(HOME)
        return
    use_private_tools()
    check_runtime()
    if args.action == "up":
        native_control.background(HOME)
        return
    if args.action == "prepare":
        # Next.js also reads dotenv files without any inherited shell variables.
        if any((ROOT / "web" / name).exists() for name in (
            ".env", ".env.local", ".env.production", ".env.production.local",
        )):
            parser.error("Move web dotenv files outside this checkout before preparing the native build")
        os.umask(0o077)
        try:
            with exclusive(HOME / "data"):
                prepare()
        except RuntimeError:
            parser.error("Stop the active installation before preparing this build")
        return
    for path in (ROOT / "py/.venv/bin/python", ROOT / "web/.next/standalone/server.js",
                 ROOT / "realtime/dist/index.js", ASSETS / "model/model.onnx",
                 ASSETS / "wasi/python.wasm", ASSETS / "wasi/qjs.wasm"):
        if not path.is_file():
            raise SystemExit("Run python3 deploy/native.py prepare before starting ModuleX")
    port = int(os.getenv("MODULEX_PORT", "8080"))
    if not 1024 <= port <= 65535:
        raise SystemExit("Choose MODULEX_PORT between 1024 and 65535")
    os.environ["PUBLIC_URL"] = f"http://localhost:{port}"
    os.execv(sys.executable, [sys.executable, str(ROOT / "deploy/runtime.py"), "native"])


if __name__ == "__main__":
    main()
