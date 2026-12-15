"""Manage a local, single-container ModuleX installation using Docker Compose."""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text().strip()
WAIT = 300
SETTINGS = (
    "MODULEX_MODEL_BASE_URLS", "HTTP_EGRESS_ALLOWLIST", "LOCAL_MODEL_ID", "LOCAL_MODEL_BASE_URL",
    "PROJECTS_BASE_DOMAIN", "PROJECTS_CUSTOM_DOMAIN_CNAME_TARGET",
    "PROJECTS_CUSTOM_DOMAIN_VERIFICATION_ID", "MODULEX_CODE_PROVIDER",
)
PROJECT = re.compile(r"[a-z0-9][a-z0-9_-]{0,51}")
IMAGE = re.compile(r"(?:modulex:[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,126}|ghcr\.io/modulexai/modulex"
                   r"(?:@sha256:[a-f0-9]{64}|:v?[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.-]+)?))")
LIFECYCLE = re.compile(
    r"ModuleX \| (?:ready on port 8080|(?:failed during )?(?:checking PUBLIC_URL|opening installation volume|"
    r"starting PostgreSQL and pgvector|starting Valkey|preparing API and local schema|"
    r"starting workers and collaboration|starting ingress|initialization|"
    r"(?:API|worker|realtime|web|PostgreSQL|Valkey|ingress) stopped unexpectedly)(?: \([A-Za-z]+Error\))?)"
)


class Problem(Exception):
    """Safe, actionable diagnostic. Never echo Docker environment or command output."""


def docker(*args, data=None, env=None, timeout=45, optional=False):
    try:
        result = subprocess.run(["docker", *args], input=data, capture_output=True, check=False,
                                timeout=timeout, env=env, text=True, cwd=ROOT)
    except (FileNotFoundError, PermissionError):
        raise Problem("Install Docker with Compose v2 and start the Docker engine.") from None
    except subprocess.TimeoutExpired:
        raise Problem("Docker timed out. Check the engine and run modulex status.") from None
    if result.returncode:
        if optional:
            return None
        raise Problem(f"Docker {args[0]} failed. Check the active Docker context and permissions.")
    return result.stdout.strip()


def check_engine():
    endpoint = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    if not endpoint.startswith(("unix://", "npipe://")):
        raise Problem("Use a local Docker context. For a remote server, run the CLI on that host.")
    if docker("info", "--format", "{{.OSType}}", optional=True) != "linux":
        raise Problem("Start Docker with Linux containers and check your active context.")
    version = docker("compose", "version", "--short", optional=True)
    match = re.match(r"v?(\d+)\.(\d+)", version or "")
    if not match or tuple(map(int, match.groups())) < (2, 20):
        raise Problem("Install Docker Compose 2.20 or later.")
    return version


def project_name(explicit):
    if explicit:
        if not PROJECT.fullmatch(explicit):
            raise Problem("Use a short lowercase project name with letters, digits, hyphens or underscores.")
        return explicit
    # Avoid opening a second empty installation after a directory or product rename.
    names = set(docker("volume", "ls", "-q", "--filter",
                       "label=com.docker.compose.volume=modulex-data").splitlines())
    known = {p for p in ("modulex", "modulex-community") if p + "_modulex-data" in names}
    if len(known) > 1 or (names and not known):
        raise Problem("Select an existing installation explicitly with --project NAME. Check docker volume ls.")
    return next(iter(known), "modulex")


def instance(project):
    ids = docker("ps", "-aq", "--no-trunc", "--filter", "label=com.docker.compose.project=" + project,
                 "--filter", "label=com.docker.compose.service=modulex",
                 "--filter", "label=com.docker.compose.oneoff=False").splitlines()
    if not ids:
        return None
    if len(ids) != 1:
        raise Problem("Multiple service containers found. Check the project before continuing.")
    cid = ids[0]
    # Inspect only non-secret fields. Never retrieve a complete container configuration.
    query = ('{{.State.Status}} {{.Image}} {{index .Config.Labels "io.modulex.cli"}}|'
             '{{json .HostConfig.PortBindings}}|{{range .Mounts}}{{if eq .Destination "/data"}}'
             '{{.Name}}{{end}}{{end}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}|'
             '{{index .Config.Labels "io.modulex.restore"}}')
    fields, bindings, volume, health, restore = docker("inspect", "-f", query, cid).split("|")
    parts = fields.split()
    ports = json.loads(bindings) or {}
    binding = ports.get("8080/tcp", [])
    if (volume != project + "_modulex-data" or len(binding) != 1
            or binding[0]["HostIp"] != "127.0.0.1" or not binding[0]["HostPort"].isdigit()):
        raise Problem("This service has custom storage or networking. Use its original Compose configuration.")
    return {"cid": cid, "state": parts[0], "image": parts[1], "managed": parts[2:] == ["1"],
                "volume": volume, "port": int(binding[0]["HostPort"]), "health": health, "restore": restore == "1"}


def existing_settings(current):
    # Never substitute the current operator's shell settings during an upgrade.
    allowed = " ".join(json.dumps(key) for key in SETTINGS)
    query = ('{{range .Config.Env}}{{if eq (index (split . "=") 0) ' + allowed
             + '}}{{println (json .)}}{{end}}{{end}}')
    values = docker("inspect", "-f", query, current["cid"])
    # Docker also returns bare names for intentionally unset variables.
    entries = (json.loads(line) for line in values.splitlines())
    return dict(item.split("=", 1) for item in entries if "=" in item)


def check_volume(project):
    name = project + "_modulex-data"
    if name not in docker("volume", "ls", "-q").splitlines():
        return False
    labels = docker("volume", "inspect", "-f",
                    '{{index .Labels "com.docker.compose.project"}}|{{index .Labels "com.docker.compose.volume"}}',
                    name)
    if labels != project + "|modulex-data":
        raise Problem("Volume name in use by another installation. Choose a different --project.")
    return True


def check_port(port):
    if not 1024 <= port <= 65535:
        raise Problem("Choose a port between 1024 and 65535.")
    with socket.socket() as listener:
        try:
            listener.bind(("127.0.0.1", port))
        except OSError:
            raise Problem(f"Port {port} is busy. Stop the other service or use --port with a free port.") from None


def check_model():
    if bool(os.environ.get("LOCAL_MODEL_ID")) != bool(os.environ.get("LOCAL_MODEL_BASE_URL")):
        raise Problem("Set both LOCAL_MODEL_ID and LOCAL_MODEL_BASE_URL or leave both unset.")


def select_image(requested, build):
    pinned = ROOT / "IMAGE"
    if not requested and not build and pinned.exists():
        requested = pinned.read_text().strip()
    if requested:
        if not IMAGE.fullmatch(requested):
            raise Problem("Choose an official version or digest on ghcr.io/modulexai/modulex, or a local modulex:TAG.")
        if docker("image", "inspect", "-f", "{{.Id}}", requested, optional=True) is None:
            if not requested.startswith("ghcr.io/"):
                raise Problem("Local image missing. Load the image or use --build in a source checkout.")
            print("Downloading the ModuleX image…", flush=True)
            if docker("pull", requested, optional=True, timeout=1800) is None:
                raise Problem("Image download failed. Check the image version and your connection to ghcr.io.")
    else:
        if not (ROOT / "Dockerfile").is_file():
            raise Problem("Build from the full source checkout or supply an image.")
        requested = "modulex:source-" + secrets.token_hex(6)
        print("Building ModuleX locally. The first build can take several minutes.", flush=True)
        if docker("build", "-t", requested, "--build-arg", "MODULEX_VERSION=" + VERSION, ".",
                  optional=True, timeout=7200) is None:
            raise Problem("Build failed. Check disk space, memory and network access. See docs/deployment.md.")
    if docker("image", "inspect", "-f", '{{index .Config.Labels "org.opencontainers.image.title"}}',
              requested) != "ModuleX":
        raise Problem("The image is missing the ModuleX release label.")
    return requested


def provision(project, port, image, *, create_only=False, settings=None):
    # The explicit base and override ignore unrelated Compose files in the caller's directory.
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
    if settings is not None:
        for key in SETTINGS:
            env.pop(key, None)
        env.update(settings)
    env.update(MODULEX_PORT=str(port), PUBLIC_URL=f"http://localhost:{port}")
    labels = {"io.modulex.cli": "1"}
    if create_only:
        labels["io.modulex.restore"] = "1"
    override = {"services": {"modulex": {"image": image, "labels": labels}}}
    action = (["create"] if create_only else ["up", "-d", "--wait", "--wait-timeout", str(WAIT)])
    command = ["compose", "--project-name", project, "--env-file", os.devnull,
               "-f", str(ROOT / "compose.yaml"), "-f", "-", *action, "--no-build", "--pull", "never"]
    if docker(*command, env=env, data=json.dumps(override), optional=True, timeout=WAIT + 120) is None:
        raise Problem("ModuleX could not be prepared. Check modulex status and modulex logs. Keep the data volume.")


def start_existing(project, current):
    if current["state"] in {"exited", "created"}:
        check_port(current["port"])
        docker("start", current["cid"])
    for _ in range(WAIT):
        status = instance(project)
        if not status or status["state"] != "running" or status["health"] == "unhealthy":
            raise Problem("Startup failed. Run modulex logs and check the installation.")
        if status["health"] == "healthy":
            return
        time.sleep(1)
    raise Problem("Still starting. Check modulex status.")


def stopped(current):
    if current["state"] not in {"created", "exited"}:
        raise Problem("Stop ModuleX before a cold backup or restore.")


def incomplete_restore(current):
    if not current or not current["restore"] or current["state"] != "created":
        return False
    # A bad identity or interrupted decryption leaves the service unstarted.
    # Starting it would silently create an unrelated new owner and encryption keys.
    check = ("from pathlib import Path; import sys; "
             "sys.exit(not all(Path('/data', p).is_file() for p in "
             "('private/POSTGRES_PASSWORD', 'postgres/PG_VERSION', 'private/SETUP_TOKEN')))")
    return docker("run", "--rm", "--network", "none", "--pull", "never", "--no-healthcheck",
                  "--mount", f"type=volume,source={current['volume']},target=/data,readonly",
                  "--entrypoint", "python", current["image"], "-IB", "-c", check, optional=True) is None


def archive(current, options, *, restore=False):
    from argparse import Namespace

    sys.path.insert(0, str(ROOT / "deploy"))
    import backup

    stopped(current)
    path = options.path.expanduser().absolute()
    if path.suffix != ".age" or path.resolve().is_relative_to(ROOT):
        raise Problem("Choose a .age path outside the installation files.")
    if not shutil.which("age"):
        raise Problem("Install age for encrypted backups.")
    if restore and not path.is_file():
        raise Problem("Backup file missing.")
    if not restore and path.exists():
        raise Problem("Use a new backup file. Existing files are never overwritten.")

    def worker(command):
        return ["docker", "run", "-i", "--rm", "--network", "none", "--pull", "never",
                "--security-opt", "no-new-privileges:true", "--no-healthcheck",
                "--mount", f"type=volume,source={current['volume']},target=/data",
                "--entrypoint", "python", current["image"], "/opt/modulex/deploy/backup.py", command]

    try:
        if restore:
            backup.restore(Namespace(path=path, identity=options.identity), worker)
        else:
            backup.create(Namespace(path=path, recipient=options.recipient), worker)
    except Exception:  # noqa: BLE001 - keep private diagnostics out of logs
        raise Problem("Backup operation failed. Verify the age key, disk space, shutdown and image compatibility.") from None


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--version", action="version", version="ModuleX " + VERSION)
    commands = root.add_subparsers(dest="action", required=True)
    for name, desc in [
        ("version", "Print the CLI version"),
        ("doctor", "Check Docker, Compose and the local port"),
        ("start", "Start the existing installation or create one"),
        ("stop", "Stop services without removing the volume"),
        ("restart", "Restart the existing container"),
        ("status", "Show address and health"),
        ("open", "Open the workspace in a browser"),
        ("setup", "Show the unclaimed setup code on a private terminal"),
        ("logs", "Show recent lifecycle events only"),
        ("backup", "Back up a stopped installation to an encrypted .age file"),
        ("restore", "Restore into a new, explicitly named project"),
        ("upgrade", "Prepare the image, stop, back up and replace a CLI-managed container"),
    ]:
        cmd = commands.add_parser(name, help=desc, description=desc)
        if name == "version":
            continue
        cmd.add_argument("--project", required=name == "restore", help="Compose project name")
        if name in {"doctor", "start", "restore"}:
            cmd.add_argument("--port", type=int, help="Local port for a new installation (default 8080)")
        if name in {"start", "upgrade", "restore"}:
            selection = cmd.add_mutually_exclusive_group()
            selection.add_argument("--image", help="Versioned GHCR image or previously loaded modulex:TAG")
            selection.add_argument("--build", action="store_true", help="Build from the full checkout")
        if name in {"backup", "restore"}:
            cmd.add_argument("path", type=Path)
        if name in {"backup", "upgrade"}:
            cmd.add_argument("--recipient", help="Public age recipient, otherwise prompt for a passphrase")
        if name == "upgrade":
            cmd.add_argument("--backup", dest="path", required=True, type=Path, help="New .age backup path")
        if name == "restore":
            cmd.add_argument("--identity", type=Path, help="Private age identity file")
    return root


def show_code(current):
    if not sys.stdout.isatty():
        raise Problem("Open a private terminal. The setup code cannot be redirected.")
    # Only the container can read its setup file. Do not put the code in a URL or a log.
    program = """
import http.client, json, os
from urllib.parse import urlsplit
from pathlib import Path
host = urlsplit(os.environ["PUBLIC_URL"]).hostname
conn = http.client.HTTPConnection("127.0.0.1", 8080, timeout=5)
conn.request("GET", "/backend/local/status", headers={"Host":host})
response = conn.getresponse()
if response.status == 200 and json.load(response).get("needsSetup") is True:
    print(Path("/data/private/SETUP_TOKEN").read_text().strip())
"""
    value = docker("exec", current["cid"], "python", "-IB", "-c", program)
    if not re.fullmatch(r"[a-zA-Z0-9_+/-]{43,128}={0,2}", value):
        raise Problem("An owner already exists or the installation is unavailable.")
    print(value)


def main():
    os.umask(0o077)
    args = parser().parse_args()
    action = args.action
    if action == "version":
        print("ModuleX", VERSION)
        return
    version = check_engine()
    project = project_name(args.project or os.getenv("COMPOSE_PROJECT_NAME"))
    current = instance(project)
    existing = check_volume(project)
    if current and not existing:
        raise Problem("Installation volume missing. Restore from a backup before starting.")
    port = current["port"] if current else (8080 if getattr(args, "port", None) is None else args.port)
    if current and getattr(args, "port", None) not in (None, port):
        raise Problem(f"This installation already uses port {port}. Choose a different --project for a new one.")
    url = f"http://localhost:{port}"
    pending = incomplete_restore(current)
    if pending and action not in ("restore", "status", "doctor"):
        raise Problem("Restore incomplete. Retry restore with the same project and the correct age key.")
    if action == "doctor":
        if not current:
            check_model()
        if not current or current["state"] != "running":
            check_port(port)
        print(f"Docker Linux engine and Compose {version} ready. Project {project}, port {port}.")
        print("Encrypted backups available." if shutil.which("age") else "Install age for backup and upgrade.")
        if existing and not current:
            print("A volume exists without a service. Confirm the original image before starting.")
        return
    if action == "status":
        if pending:
            print(project, "has an incomplete restore")
        elif current:
            print(project, current["state"], current["health"], url)
        else:
            print(project, "has a detached volume" if existing else "is not installed")
        return
    if action == "restore":
        if (current or existing) and not pending:
            raise Problem("Restore requires a new --project and an empty volume.")
        if not args.path.is_file() or args.path.suffix != ".age" or not shutil.which("age"):
            raise Problem("Install age and specify an existing encrypted .age file.")
        check_port(port)
        if pending:
            if args.build or args.image:
                raise Problem("Retry restore without image flags to keep the original image.")
        else:
            check_model()
            image = select_image(args.image, args.build)
            provision(project, port, image, create_only=True)
        archive(instance(project), args, restore=True)
        print(f"Restored. Verify with modulex start --project {project}")
        return
    if action == "start":
        if current:
            if args.image or args.build:
                raise Problem("An installation already exists. Start it without image flags or use upgrade.")
            start_existing(project, current)
        else:
            if existing and not (args.project and args.image):
                raise Problem("Detached volume. Specify its original --project and matching --image to reuse it.")
            check_model()
            check_port(port)
            provision(project, port, select_image(args.image, args.build))
        print(f"ModuleX is ready at {url} (project {project}).")
        print(f"For the first account, run modulex setup --project {project} in a private terminal.")
        return
    if not current:
        raise Problem("No installation found. Run modulex start or select a different --project.")
    cid = current["cid"]
    if action == "logs":
        result = subprocess.run(["docker", "logs", "--tail", "150", cid], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=30, check=True)
        for line in result.stdout.splitlines():
            if LIFECYCLE.fullmatch(line):
                print(line)
    elif action == "stop":
        docker("stop", "-t", "60", cid, timeout=90)
        print(f"Stopped {project}. The data volume is intact.")
    elif action == "restart":
        docker("restart", "-t", "60", cid, timeout=90)
        start_existing(project, instance(project))
        print("ModuleX is ready at", url)
    elif action == "open":
        if current["health"] != "healthy" or current["state"] != "running":
            raise Problem("Start the installation first.")
        if not webbrowser.open(url):
            print("Open", url)
    elif action == "setup":
        show_code(current)
    elif action == "backup":
        archive(current, args)
        print("Encrypted backup created.")
    elif action == "upgrade":
        if not current["managed"]:
            raise Problem("This installation is maintained outside the CLI. Use its existing upgrade instructions.")
        if not shutil.which("age") or args.path.suffix != ".age" or args.path.exists():
            raise Problem("Install age and supply an unused .age backup path.")
        if args.path.resolve().is_relative_to(ROOT) or not args.path.parent.is_dir():
            raise Problem("Choose an existing backup directory outside the installation files.")
        settings = existing_settings(current)
        image = select_image(args.image, args.build)
        was_running = current["state"] == "running"
        if was_running:
            docker("stop", "-t", "60", cid, timeout=90)
        try:
            archive(instance(project), args)
        except BaseException:
            if was_running:
                docker("start", cid)
            raise
        print("Encrypted backup complete. Replacing the service…", flush=True)
        provision(project, port, image, settings=settings)
        print("ModuleX is ready at", url)


if __name__ == "__main__":
    try:
        main()
    except Problem as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        sys.exit("Interrupted. Check modulex status before continuing.")
    except Exception as error:  # noqa: BLE001 - report only the type
        sys.exit(f"ModuleX command failed ({type(error).__name__}). Run modulex doctor.")
