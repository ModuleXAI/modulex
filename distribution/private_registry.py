"""Promote the reviewed release archives without running their contents on a privileged runner."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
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
PACKAGE = "orgs/ModuleXAI/packages/container/modulex"
IMAGE_TAG = REGISTRY + ":" + VERSION
COMPOSE_TAG = REGISTRY + ":compose-" + VERSION


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def api(path, *, missing_ok=False):
    request = urllib.request.Request("https://api.github.com/" + path, headers={
        "Authorization": "Bearer " + os.environ["GH_TOKEN"],
        "Accept": "application/vnd.github+json",
    })
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        if missing_ok and exc.code == 404:
            return None
        raise SystemExit(f"Cannot verify private GitHub metadata (HTTP {exc.code}).") from None


def guard(*, allow_missing):
    repo = api("repos/" + REPO)
    require(repo["id"] == REPO_ID and repo["private"] and repo["visibility"] == "private",
            "Private release repository required")
    package = api(PACKAGE, missing_ok=allow_missing)
    if package is not None:
        require(package["visibility"] == "private" and (package.get("repository") or {}).get("id") == REPO_ID,
                "Expected a private package linked to the release repository")
    else:
        # A registry package can exist even when the workflow cannot read its metadata.
        # An anonymous pull token would make it unsafe to publish the reviewed images.
        url = "https://ghcr.io/token?service=ghcr.io&scope=repository:modulexai/modulex:pull"
        try:
            with urllib.request.urlopen(url, timeout=30):
                raise SystemExit("Registry allows anonymous access. Stop before uploading images.")
        except urllib.error.HTTPError as exc:
            require(exc.code in (401, 403, 404), "Unable to verify registry access")
    return package


def docker(*args, data=None):
    env = {k: v for k, v in os.environ.items() if k != "GH_TOKEN" and not k.startswith("COMPOSE_")}
    return subprocess.run(["docker", *args], env=env, input=data, text=True, check=True,
                          stdout=subprocess.PIPE, timeout=900).stdout.strip()


def load_images(work, revision):
    for arch in ARCHES:
        expected = os.environ[arch.upper() + "_SHA256"]
        require(re.fullmatch(r"[a-f0-9]{64}", expected), "Provide both reviewed archive hashes")
        path = work / archive_name(arch)
        subprocess.run(["gh", "release", "download", TAG, "--repo", REPO, "--dir", str(work),
                        "--pattern", path.name], check=True, timeout=600)
        require(checksum(path) == expected, f"Archive checksum mismatch for {arch}")
        docker("image", "load", "--input", str(path))
        item, = json.loads(docker("image", "inspect", local_tag(arch)))
        labels = item["Config"]["Labels"]
        require(item["Os"] == "linux" and item["Architecture"] == arch, "Wrong platform")
        for key, value in (("title", "ModuleX"), ("source", "https://github.com/" + REPO),
                           ("version", VERSION), ("revision", revision)):
            require(labels.get("org.opencontainers.image." + key) == value, f"Wrong {key} label")
        print(f"Verified {arch} archive, platform, version and source revision", flush=True)


def descriptor(name):
    details = docker("buildx", "imagetools", "inspect", name)
    match = re.search(r"^Digest:\s+(sha256:[a-f0-9]{64})\s*$", details, re.MULTILINE)
    require(match, "Registry did not return a content digest")
    return match[1]


def promote(revision):
    parts = []
    for arch in ARCHES:
        temporary = f"{REGISTRY}:sha-{revision}-{arch}"
        docker("tag", local_tag(arch), temporary)
        digest = docker("push", temporary)
        pushed = re.search(r"digest: (sha256:[a-f0-9]{64})", digest)
        require(pushed and descriptor(temporary) == pushed[1], "Pushed image is inconsistent")
        parts.append(reference(pushed[1]))
        for attempt in range(6):
            package = api(PACKAGE, missing_ok=True)
            if package:
                break
            time.sleep(2)
        guard(allow_missing=False)
        print(f"Private package verified for linux/{arch}", flush=True)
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


def publish_compose(work, digest):
    source = work / "compose.yaml"
    source.write_text(compose(digest))
    common = ["compose", "--env-file", os.devnull, "-p", "modulex", "-f"]
    docker(*common, str(source), "publish", "--yes", COMPOSE_TAG)
    model = json.loads(docker(*common, "oci://" + COMPOSE_TAG, "config", "--format", "json"))
    service = model["services"]["modulex"]
    require(service["image"] == reference(digest) and "build" not in service, "Wrong OCI image")
    require(service["ports"][0]["host_ip"] == "127.0.0.1" and service["volumes"][0]["target"] == "/data",
            "Review OCI network and storage settings")


def main():
    revision = os.environ["GITHUB_SHA"]
    require(os.environ["GITHUB_REPOSITORY"] == REPO and os.environ["GITHUB_REF"] == "refs/heads/main",
            "Run from the canonical main branch")
    guard(allow_missing=True)
    release = api(f"repos/{REPO}/releases/tags/{TAG}")
    require(release["prerelease"] and not release["draft"], "Expected the private test release")
    require(api(f"repos/{REPO}/commits/{TAG}")["sha"] == revision, "Tag must match this release commit")
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        os.environ["DOCKER_CONFIG"] = str(work / "auth")
        load_images(work, revision)
        guard(allow_missing=True)
        docker("login", "ghcr.io", "--username", os.environ["GITHUB_ACTOR"], "--password-stdin",
               data=os.environ["GH_TOKEN"] + "\n")
        digest = promote(revision)
        require(DIGEST.fullmatch(digest), "Unexpected index digest")
        publish_compose(work, digest)
        guard(allow_missing=False)
        print("Verified private ModuleX image and Compose package")
        print("MODULEX_IMAGE=" + reference(digest))
        print("MODULEX_COMPOSE=oci://" + COMPOSE_TAG)


if __name__ == "__main__":
    main()
