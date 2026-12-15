"""Inspect every layer of a single-platform docker image save without extracting it."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import PurePosixPath
import tarfile

from static_assets import PUBLIC, THEMES, approved_binary, check_svg

PUBLIC_ROOT = "opt/modulex/web/public/"
EXPECTED = {PUBLIC_ROOT + name for name in PUBLIC} | {
    "opt/modulex/LICENSE", "opt/modulex/THIRD_PARTY.md", "opt/modulex/web/LICENSE",
    "opt/modulex/web/NOTICE", "opt/modulex/web/notices/web-packages.json",
    "opt/modulex/web/notices/web-licenses.txt", "opt/modulex/model/model.onnx",
    "opt/modulex/wasi/python.wasm", "opt/modulex/wasi/qjs.wasm",
    "opt/pgsql/share/licenses/POSTGRESQL", "opt/pgsql/share/licenses/PGVECTOR",
    "usr/local/share/licenses/NODE", "usr/bin/cat",
}
READ_ONLY_SOURCES = {
    "opt/modulex/py/app/main.py", "opt/modulex/py/data/ai_knowledge/static_knowledge.json",
    "opt/modulex/py/integrations/pyproject.toml", "opt/modulex/deploy/runtime.py",
    "opt/modulex/web/public/modulex-logo.svg", "opt/modulex/web/server.js",
    "opt/modulex/realtime/package.json", "opt/modulex/realtime/dist/index.js",
}
SOURCE_DIRS = {str(parent) for name in READ_ONLY_SOURCES for parent in PurePosixPath(name).parents
               if str(parent).startswith("opt/modulex")}
PRIVATE = {
    ".git", ".secrets", ".aws", ".ssh", ".claude", ".codex", ".onnxruntime", ".ses",
    ".DS_Store", ".npmrc", ".netrc", ".env", "PG_VERSION", "postmaster.pid", "SETUP_TOKEN",
    "POSTGRES_PASSWORD", "ENCRYPTION_KEY", "API_KEY_PEPPER", "JWT_SIGNING_KEY", "INTERNAL_API_SECRET",
}
CA_BUNDLES = {
    "opt/modulex/py/.venv/lib/python3.12/site-packages/botocore/cacert.pem",
    "opt/modulex/py/.venv/lib/python3.12/site-packages/certifi/cacert.pem",
    "usr/lib/ssl/cert.pem",
}


def check_config(config):
    env = dict(line.split("=", 1) for line in config["Env"])
    if set(env) != {"PATH", "LANG", "PYTHONDONTWRITEBYTECODE", "NEXT_TELEMETRY_DISABLED", "ORT_DISABLE_TELEMETRY"}:
        raise SystemExit("Review changed environment variable names in the image")
    if env["NEXT_TELEMETRY_DISABLED"] != "1" or env["ORT_DISABLE_TELEMETRY"] != "1":
        raise SystemExit("Telemetry must be off before runtime initialization")
    if set(config["ExposedPorts"]) != {"8080/tcp"} or set(config["Volumes"]) != {"/data"}:
        raise SystemExit("Review changed network or storage configuration")


def inspect_entry(layer, entry, needed):
    path = PurePosixPath(entry.name)
    if str(path).startswith(PUBLIC_ROOT) and not entry.isdir():
        name = str(path).removeprefix(PUBLIC_ROOT)
        if not name.startswith("vendor/monaco/"):
            if name not in PUBLIC or not entry.isfile() or entry.size > 2 * 1024 * 1024:
                raise SystemExit("Review public image asset")
            try:
                data = layer.extractfile(entry).read()
                if not approved_binary("web/public/" + name, data):
                    check_svg(data, theme=name in THEMES)
            except ValueError:
                raise SystemExit("Review embedded content in public assets") from None
    needed.discard(str(path))
    # Do not log file paths. Names can contain local identifiers.
    if (path.is_absolute() or ".." in path.parts or PRIVATE.intersection(path.parts)
            or path.name.startswith((".env.", ".wh.")) or path.name.endswith(".local.json")
            or path.name in {"providers.json", "settings.json"}
            or path.suffix.lower() in {".p12", ".key", ".age", ".pfx", ".db", ".sqlite", ".dump", ".log", ".zip"}
            or str(path).startswith(("root/", "home/", "Users/", "tmp/", "data/", "opt/modulex/private/"))):
        raise SystemExit("Review unexpected local artifacts, state or deletions in a layer")
    if str(path) in READ_ONLY_SOURCES or str(path) in SOURCE_DIRS:
        # Root owns the application. Service accounts can read files and traverse
        # directories even when the operator built from a private source tree.
        directory = str(path) in SOURCE_DIRS
        required = 0o055 if directory else 0o044
        if (entry.uid != 0 or entry.mode & 0o022 or entry.mode & required != required
                or not (entry.isdir() if directory else entry.isfile())):
            raise SystemExit(f"Review service access for {path} (uid={entry.uid}, mode={entry.mode:o})")
    if path.suffix == ".pem":
        if str(path) not in CA_BUNDLES:
            raise SystemExit("Review a new certificate bundle")
        if entry.isfile():
            contents = layer.extractfile(entry).read()
            if b"BEGIN CERTIFICATE" not in contents or b"PRIVATE KEY" in contents:
                raise SystemExit("Unexpected certificate contents")
    if str(path) == "opt/modulex/web/notices/web-packages.json":
        packages = json.load(layer.extractfile(entry))
        if not packages or any(not (p.get("notices") or p.get("supplement")) for p in packages):
            raise SystemExit("Review missing web package notices")
        print(f"Web notice inventory includes {len(packages)} packages")


def review(path):
    needed = EXPECTED | READ_ONLY_SOURCES
    with tarfile.open(path) as archive:
        images = json.load(archive.extractfile("manifest.json"))
        if len(images) != 1:
            raise SystemExit("Save a single image for each architecture")
        image = images[0]
        meta = json.load(archive.extractfile(image["Config"]))
        check_config(meta["config"])
        for item in archive:
            if item.isfile() and item.name.startswith("blobs/sha256/"):
                digest = hashlib.file_digest(archive.extractfile(item), "sha256").hexdigest()
                if item.name != "blobs/sha256/" + digest:
                    raise SystemExit("Image blob digest mismatch")
        layers = image["Layers"]
        if not layers:
            raise SystemExit("Image has no layers")
        for index, name in enumerate(layers, 1):
            try:
                with tarfile.open(fileobj=archive.extractfile(name), mode="r|*") as layer:
                    for entry in layer:
                        inspect_entry(layer, entry, needed)
            except SystemExit as exc:
                raise SystemExit(f"Layer {index} of {len(layers)}. {exc}") from None
        if needed:
            raise SystemExit("Required assets or notices missing")
        print(f"Reviewed {len(layers)} layers for {meta['os']}/{meta['architecture']}. Scan secrets and advisories separately.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    review(parser.parse_args().archive)
