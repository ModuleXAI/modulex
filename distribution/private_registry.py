"""Promote the reviewed release archives without running their contents on a privileged runner."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tarfile
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from release import (
    ARCHES,
    DIGEST,
    REGISTRY,
    TAG,
    VERSION,
    archive_name,
    checksum,
    compose,
    local_tag,
    reference,
)

REPO = "ModuleXAI/modulex"
REPO_ID = 1494938363
OWNER_ID = 216482259
PACKAGE_ID = 17919259
PACKAGE = "orgs/ModuleXAI/packages/container/modulex"
IMAGE_TAG = REGISTRY + ":" + VERSION
COMPOSE_TAG = REGISTRY + ":compose-" + VERSION


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def api(path):
    request = urllib.request.Request("https://api.github.com/" + path, headers={
        "Authorization": "Bearer " + os.environ["GH_TOKEN"],
        "Accept": "application/vnd.github+json",
    })
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"Cannot verify GitHub metadata (HTTP {exc.code}).") from None


def check_identity(visibility):
    repo = api("repos/" + REPO)
    require(repo["id"] == REPO_ID and repo["private"] == (visibility == "private")
            and repo["visibility"] == visibility, "Unexpected release repository")
    # GHCR can omit repository metadata. Pin the exact organization and package,
    # reject replacements, and verify both the source labels and remote configs.
    package = api(PACKAGE)
    require(package and package["visibility"] == visibility and package["package_type"] == "container"
            and package["name"] == "modulex" and package["id"] == PACKAGE_ID
            and package["owner"]["id"] == OWNER_ID, "Unexpected package identity or visibility")
    source = package.get("repository")
    require(source is None or source.get("id") == REPO_ID, "Package points to another repository")
    return package


def guard():
    return check_identity("private")


def verify_anonymous_denied():
    url = "https://ghcr.io/token?service=ghcr.io&scope=repository:modulexai/modulex:pull"
    try:
        with urllib.request.urlopen(url, timeout=30):
            raise SystemExit("Registry allows anonymous access. Stop before uploading images.")
    except urllib.error.HTTPError as exc:
        require(exc.code in (401, 403), "Unable to verify registry access")


def release_revision(head):
    release = api(f"repos/{REPO}/releases/tags/{TAG}")
    require(release["prerelease"] and not release["draft"], "Expected the private test release")
    revision = api(f"repos/{REPO}/commits/{TAG}")["sha"]
    require(revision == release["target_commitish"], "Release target differs from the version tag")
    if revision != head:
        # A maintainer may repair the packaging workflow without rebuilding or retagging the release.
        diff = api(f"repos/{REPO}/compare/{revision}...{head}")
        files = diff["files"]
        def tooling(path):
            return path in ("README.md", "SECURITY.md") or path.startswith(
                (".github/workflows/", "distribution/", "Formula/", "docs/", "tests/")
            )

        require(diff["status"] == "ahead" and 0 < len(files) < 300
                and all(tooling(p["filename"]) and tooling(p.get("previous_filename", p["filename"])) for p in files),
                "Main has application changes since this release")
    return revision


def docker(*args, data=None):
    env = {k: v for k, v in os.environ.items() if k != "GH_TOKEN" and not k.startswith("COMPOSE_")}
    return subprocess.run(["docker", *args], env=env, input=data, text=True, check=True,
                          stdout=subprocess.PIPE, timeout=900).stdout.strip()


def config_digest(path):
    # Classic Docker and containerd expose different IDs. Hash the original
    # config bytes referenced by the reviewed archive, independent of the engine.
    with tarfile.open(path) as archive:
        image, = json.load(archive.extractfile("manifest.json"))
        config = archive.extractfile(image["Config"])
        return "sha256:" + hashlib.file_digest(config, "sha256").hexdigest()


def load_images(work, revision, *, download=True):
    configs = {}
    for arch in ARCHES:
        expected = os.environ[arch.upper() + "_SHA256"]
        require(re.fullmatch(r"[a-f0-9]{64}", expected), "Provide both reviewed archive hashes")
        path = work / archive_name(arch)
        if download:
            subprocess.run(["gh", "release", "download", TAG, "--repo", REPO, "--dir", str(work),
                            "--pattern", path.name], check=True, timeout=600)
        require(checksum(path) == expected, f"Archive checksum mismatch for {arch}")
        configs[arch] = config_digest(path)
        docker("image", "load", "--input", str(path))
        item, = json.loads(docker("image", "inspect", local_tag(arch)))
        labels = item["Config"]["Labels"]
        require(item["Os"] == "linux" and item["Architecture"] == arch, "Wrong platform")
        for key, value in (("title", "ModuleX"), ("source", "https://github.com/" + REPO),
                           ("version", VERSION), ("revision", revision)):
            require(labels.get("org.opencontainers.image." + key) == value, f"Wrong {key} label")
        print(f"Verified {arch} archive, platform, version and source revision", flush=True)
    return configs


def descriptor(name):
    details = docker("buildx", "imagetools", "inspect", name)
    match = re.search(r"^Digest:\s+(sha256:[a-f0-9]{64})\s*$", details, re.MULTILINE)
    require(match, "Registry did not return a content digest")
    return match[1]


def promote(revision, configs, *, check=guard, existing=()):
    parts = []
    for arch in ARCHES:
        temporary = f"{REGISTRY}:sha-{revision}-{arch}"
        if temporary not in existing:
            docker("tag", local_tag(arch), temporary)
            digest = docker("push", temporary)
            pushed = re.search(r"digest: (sha256:[a-f0-9]{64})", digest)
            require(pushed and descriptor(temporary) == pushed[1], "Pushed image is inconsistent")
        parts.append(reference(descriptor(temporary)))
        remote = json.loads(docker("buildx", "imagetools", "inspect", "--raw", parts[-1]))
        require(remote["config"]["digest"] == configs[arch], "Published config differs from the reviewed image")
        check()
        print(f"Package verified for linux/{arch}", flush=True)
    if IMAGE_TAG not in existing:
        docker("buildx", "imagetools", "create", "--tag", IMAGE_TAG, *parts)
    digest = descriptor(IMAGE_TAG)
    raw = json.loads(docker("buildx", "imagetools", "inspect", "--raw", reference(digest)))
    images = raw["manifests"]
    require(len(images) == len(ARCHES), "Unexpected platform count")
    targets = {(item["platform"]["os"], item["platform"]["architecture"]): reference(item["digest"])
               for item in images}
    require(targets == {("linux", key): value for key, value in zip(ARCHES, parts, strict=True)},
            "Invalid multi-platform index")
    return digest


def publish_compose(work, digest, *, existing=()):
    source = work / "compose.yaml"
    source.write_text(compose(digest))
    common = ["compose", "--env-file", os.devnull, "-p", "modulex", "-f"]
    if COMPOSE_TAG not in existing:
        docker(*common, str(source), "publish", "--yes", COMPOSE_TAG)
    model = json.loads(docker(*common, "oci://" + COMPOSE_TAG, "config", "--format", "json"))
    service = model["services"]["modulex"]
    require(service["image"] == reference(digest) and "build" not in service, "Wrong OCI image")
    require(service["ports"][0]["host_ip"] == "127.0.0.1" and service["volumes"][0]["target"] == "/data",
            "Review OCI network and storage settings")


def main():
    require(os.environ["GITHUB_REPOSITORY"] == REPO and os.environ["GITHUB_REF"] == "refs/heads/main",
            "Run from the canonical main branch")
    guard()
    verify_anonymous_denied()
    revision = release_revision(os.environ["GITHUB_SHA"])
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        os.environ["DOCKER_CONFIG"] = str(work / "auth")
        configs = load_images(work, revision)
        guard()
        docker("login", "ghcr.io", "--username", os.environ["GITHUB_ACTOR"], "--password-stdin",
               data=os.environ["GH_TOKEN"] + "\n")
        digest = promote(revision, configs)
        require(DIGEST.fullmatch(digest), "Unexpected index digest")
        publish_compose(work, digest)
        guard()
        verify_anonymous_denied()
        print("Verified private ModuleX image and Compose package")
        print("MODULEX_IMAGE=" + reference(digest))
        print("MODULEX_COMPOSE=oci://" + COMPOSE_TAG)


if __name__ == "__main__":
    main()
