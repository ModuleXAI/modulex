"""Hosting contracts for one web service. Never trust an inbound Host as configuration."""
from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urlsplit

BUNDLED = {"railway", "render"}
RAILWAY_PROBE = "healthcheck.railway.app"


def public_origin(port: int, native: bool) -> tuple[str, str, str]:
    platform = os.getenv("MODULEX_HOSTING", "")
    if platform and (native or platform not in BUNDLED | {"azure"}):
        raise ValueError("Invalid container host")
    configured = os.getenv("PUBLIC_URL")
    if not configured and platform:
        key = {"railway": "RAILWAY_PUBLIC_DOMAIN", "render": "RENDER_EXTERNAL_HOSTNAME"}.get(platform)
        domain = os.getenv(key, "") if key else ""
        if not domain or not re.fullmatch(r"[a-zA-Z0-9.-]+", domain):
            raise ValueError("Configure an HTTPS domain before starting ModuleX")
        configured = f"https://{domain}"
    raw = configured or f"http://localhost:{port}"
    if re.search(r"[\s\x00-\x1f\x7f]", raw):
        raise ValueError("Invalid public origin")
    url = urlsplit(raw.rstrip("/"))
    host = url.hostname or ""
    local = host in {"localhost", "127.0.0.1"}
    if (url.path or "?" in raw or "#" in raw or url.username is not None or url.password is not None
            or len(host) > 253 or url.netloc.endswith(":")
            or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in host.split("."))
            or url.scheme not in {"http", "https"}
            or (url.scheme == "http" and not local) or url.port == 0
            or (platform and (local or host == RAILWAY_PROBE or "." not in host))):
        raise ValueError("Set PUBLIC_URL to a loopback HTTP or public HTTPS origin")
    default = 443 if url.scheme == "https" else 80
    suffix = f":{url.port}" if url.port and url.port != default else ""
    return f"{url.scheme}://{host}{suffix}", host, url.scheme


def check_storage(data: Path, external: bool):
    """Reject a platform misconfiguration before generating any installation keys."""
    platform = os.getenv("MODULEX_HOSTING")
    if platform == "azure" and not external:
        raise ValueError("Azure requires a mounted database configuration")
    if platform in BUNDLED:
        if external:
            raise ValueError("This template needs the bundled database")
        if platform == "railway" and os.getenv("RAILWAY_VOLUME_MOUNT_PATH") != str(data):
            raise ValueError("Attach a Railway volume at /data")
        # A disk can be a bind mount on the same filesystem. ismount() can miss it.
        with Path("/proc/self/mountinfo").open() as mounts:
            if not any(line.split()[4] == str(data) for line in mounts):
                raise ValueError("Attach the persistent data disk")
    if not (data / "private").is_dir():
        for entry in data.iterdir():
            if (platform in BUNDLED and entry.name == "lost+found"
                    and not entry.is_symlink() and entry.is_dir() and not any(entry.iterdir())):
                continue
            raise ValueError("Choose an empty application directory")


def initial_code() -> str | None:
    """An operator can claim a new hosted instance with a platform-generated code."""
    code = os.getenv("MODULEX_INITIAL_SETUP_CODE")
    if code is None:
        return None
    if os.getenv("MODULEX_HOSTING") not in BUNDLED or not valid_code(code):
        raise ValueError("Invalid initial setup code")
    return code


def valid_code(code: str) -> bool:
    # Render uses standard base64. Railway and local installs use URL-safe characters.
    return re.fullmatch(r"[a-zA-Z0-9_+/-]{43,128}={0,2}", code) is not None
