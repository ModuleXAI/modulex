"""Review the local Git index, including policies that ignore files cannot enforce."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path, PurePosixPath
import hashlib
import io
import posixpath
import re
import subprocess
from urllib.parse import unquote, urlsplit

from static_assets import ICON_HASHES, PUBLIC, THEMES, approved_binary, check_svg

ROOT = Path(__file__).resolve().parents[1]
PRIVATE_DIRS = {
    ".git", ".agents", ".claude", ".codex", ".cache", ".next", ".venv", "node_modules",
    ".secrets", ".local", "__pycache__", "private", "test-results", "artifacts", "coverage",
}
PRIVATE_FILES = re.compile(
    r"(?i)^(?:\.env(?:\..*)?|\.npmrc|\.netrc|\.DS_Store|providers\.json|settings\.json|"
    r"compose\.override\.ya?ml|.*\.(?:pem|pfx|key|p12|age|agekey|dump|bak|sqlite\d*|"
    r"tar(?:\.gz)?|zip|pyc|log|har|tsbuildinfo|backup|local))$"
)
CHECKS = {
    "personal path": re.compile(rb"/(?:Users|home)/[\w.-]+/|/var/(?:folders|mobile)/|[A-Z]:\\Users\\[\w.-]+\\"),
    "private key material": re.compile(rb"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----[\s\\n]+[A-Za-z0-9+/=]{32,}"),
    "connection string with password": re.compile(rb"(?i)(?:postgres(?:ql)?(?:\+asyncpg)?|rediss?|mysql)://[^/\s:@]+:[\w%.-]{12,}@"),
    "hosted application origin": re.compile(rb"(?i)(?:https?|wss?)://(?:[a-z0-9-]+\.)*modulex\.(?:io|app|ai|com|dev|net|xyz|co)\b"),
}
TLS_DISABLED = re.compile(
    rb"(?i)\b(?:verify|rejectUnauthorized|check_hostname)\s*[:=]\s*false\b|\bCERT_NONE\b"
)


def git(*args, data=None):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True, input=data).stdout


def staged() -> Iterator[tuple[str, bytes]]:
    entries = []
    for item in git("ls-files", "--stage", "-z").split(b"\0"):
        if not item:
            continue
        info, raw = item.split(b"\t", 1)
        mode, oid, stage = info.split()
        if stage != b"0" or mode not in (b"100644", b"100755"):
            raise SystemExit("Resolve symlinks, submodules or index conflicts before review")
        entries.append((raw.decode(), oid))
    if not entries:
        raise SystemExit("The Git index is empty")
    batch = io.BytesIO(git("cat-file", "--batch", data=b"".join(oid + b"\n" for _, oid in entries)))
    for path, oid in entries:
        actual, kind, size = batch.readline().split()
        if actual != oid or kind != b"blob":
            raise SystemExit("Could not read a staged file")
        body = batch.read(int(size))
        if batch.read(1) != b"\n":
            raise SystemExit("Incomplete Git object")
        yield path, body


def links(source, content, files):
    """Validate relative Markdown destinations against this exact snapshot."""
    body = re.sub(r"```.*?```", "", content, flags=re.S)
    for item in re.finditer(r"\[[^\]\n]*\]\(([^)\s]+)\)", body):
        href = urlsplit(item[1])
        if href.netloc or href.scheme:
            continue
        name = posixpath.normpath(posixpath.join(posixpath.dirname(source), unquote(href.path))) if href.path else source
        if name not in files:
            if any(path.startswith(name + "/") for path in files):
                continue
            yield f"missing local link in {source}"
        elif href.fragment and name.endswith(".md"):
            headings = re.findall(r"^#+\s+(.+)$", files[name].decode(), re.M)
            anchors = {re.sub(r"[^\w -]", "", line.lower()).replace(" ", "-") for line in headings}
            if unquote(href.fragment) not in anchors:
                yield f"missing heading in {source} linking to {name}"


def review(files):
    for name, data in files.items():
        path = PurePosixPath(name)
        if PRIVATE_DIRS.intersection(path.parts) or PRIVATE_FILES.fullmatch(path.name) or name.startswith(
            ("data/", "web/public/vendor/monaco/", "realtime/dist/")
        ):
            yield f"local or generated file at {name!r}"
        if name.startswith("web/public/") and name.removeprefix("web/public/") not in PUBLIC:
            yield f"unreviewed public asset at {name!r}"
        if path.suffix.lower() == ".svg":
            try:
                check_svg(data, theme=path.name in THEMES)
            except ValueError:
                yield f"unreviewed vector content at {name!r}"
        if approved_binary(name, data):
            continue
        if path.suffix.lower() in {".ico", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4"} or b"\0" in data:
            yield f"unreviewed binary at {name!r}"
            continue
        if re.search(rb"(?i)data:image/[^,;\s]{1,50};base64,[a-z0-9+/]{64}", data):
            yield f"embedded raster or encoded image at {name!r}"
        if name.startswith("web/lib/icons/") and path.suffix == ".json":
            if hashlib.sha256(data).hexdigest() != ICON_HASHES.get(name):
                yield f"review icon collection provenance at {name!r}"
        try:
            content = data.decode()
        except UnicodeDecodeError:
            yield f"unexpected binary at {name!r}"
            continue
        for label, pattern in CHECKS.items():
            if match := pattern.search(data):
                yield f"{label} at {name!r} line {data.count(b'\n', 0, match.start()) + 1}"
        if path.suffix in {".py", ".js", ".ts", ".tsx", ".mjs"} and TLS_DISABLED.search(data):
            yield f"review TLS verification in {name!r}"
        if name.endswith(".md"):
            yield from links(name, content, files)


if __name__ == "__main__":
    snapshot = dict(staged())
    findings = list(review(snapshot))
    if findings:
        for problem in findings:
            print(problem)
        raise SystemExit(f"Review required for {len(findings)} finding(s)")
    print(f"Staged source review passed for {len(snapshot)} files. Run a separate secret scan of the history.")
