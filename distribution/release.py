"""Prepare reproducible, private ModuleX launcher and Compose release assets."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import re
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text().strip()
TAG = "v" + VERSION
REGISTRY = "ghcr.io/modulexai/modulex"
ARCHES = ("amd64", "arm64")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
PREFIX = "modulex-" + VERSION
if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+-rc\.[1-9][0-9]*", VERSION):
    raise ValueError("Private test releases require a numbered release candidate")


def archive_name(arch):
    return f"{PREFIX}-linux-{arch}.tar"


def local_tag(arch):
    return f"modulex:{VERSION}-{arch}"


def checksum(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def reference(digest):
    if not DIGEST.fullmatch(digest):
        raise ValueError("Expected the verified SHA-256 digest of the image index")
    return f"{REGISTRY}@{digest}"


def compose(digest):
    template = (ROOT / "distribution/compose.yaml.in").read_text()
    if template.count("__MODULEX_IMAGE__") != 1:
        raise ValueError("Review the Compose template")
    return template.replace("__MODULEX_IMAGE__", reference(digest))


def launcher(destination, digest):
    """Include only the standalone Docker launcher. Do not pack the working directory."""
    files = {name: (ROOT / name).read_bytes() for name in (
        "VERSION", "LICENSE", "bin/modulex", "cli/modulex.py", "deploy/backup.py", "compose.yaml",
    )}
    files["IMAGE"] = (reference(digest) + "\n").encode()
    files["README.txt"] = (
        f"ModuleX {VERSION}\n\n"
        "Use Python 3.11 or later, Docker with Compose 2.20 or newer and age for backups.\n"
        "For a private image, authenticate to ghcr.io or load the reviewed archive for your CPU.\n"
        "Run bin/modulex doctor, bin/modulex start and bin/modulex setup on a private terminal.\n"
        "The default address is http://localhost:8080. Never share the setup code or the data volume.\n"
        "See https://github.com/ModuleXAI/modulex/blob/" + TAG + "/docs/install.md for installation and recovery.\n"
    ).encode()
    with (
        destination.open("xb") as raw,
        gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as output,
        tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as archive,
    ):
        for name, content in sorted(files.items()):
            item = tarfile.TarInfo(PREFIX + "/" + name)
            item.size = len(content)
            item.mode = 0o755 if name == "bin/modulex" else 0o644
            archive.addfile(item, io.BytesIO(content))


def formula(archive):
    return ((ROOT / "distribution/modulex.rb.in").read_text()
            .replace("__VERSION__", VERSION).replace("__SHA256__", checksum(archive)))


def assets(output, digest):
    if output.resolve().is_relative_to(ROOT):
        raise ValueError("Use a private destination outside the checkout")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("Choose an empty output directory")
    (output / "compose.yaml").write_text(compose(digest))
    archive = output / (PREFIX + "-cli.tar.gz")
    launcher(archive, digest)
    (output / "modulex.rb").write_text(formula(archive))
    print("Prepared CLI archive, Homebrew formula and pinned Compose file")


def checksums(output):
    names = ["compose.yaml", "modulex.rb", PREFIX + "-cli.tar.gz"]
    for arch in ARCHES:
        names.extend([archive_name(arch), f"{PREFIX}-linux-{arch}.cdx.json"])
    items = [output / name for name in names]
    if any(p.is_symlink() or not p.is_file() for p in items):
        raise ValueError("Missing release asset")
    with (output / "SHA256SUMS").open("x") as manifest:
        for path in sorted(items):
            print(checksum(path), path.name, sep="  ", file=manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="command", required=True)
    build = actions.add_parser("assets")
    build.add_argument("output", type=Path)
    build.add_argument("digest")
    actions.add_parser("checksums").add_argument("output", type=Path)
    opts = parser.parse_args()
    if opts.command == "assets":
        assets(opts.output, opts.digest)
    else:
        checksums(opts.output)
