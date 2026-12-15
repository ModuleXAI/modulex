"""Publish a reviewed main build to the public ModuleX package."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import private_registry as registry
from release import ARCHES, PREFIX, REGISTRY, VERSION, archive_name, reference

require = registry.require
LATEST = REGISTRY + ":latest"
REPO = "repos/" + registry.REPO


def public_package():
    return registry.check_identity("public")


def verify_run(run, main):
    sha = run["head_sha"]
    require(run["repository"]["id"] == run["head_repository"]["id"] == registry.REPO_ID
            and run["path"] == ".github/workflows/build-images.yml"
            and run["head_branch"] == "main" and run["event"] in ("push", "workflow_dispatch")
            and run["conclusion"] == "success" and re.fullmatch("[a-f0-9]{40}", sha),
            "Use a successful native build from the canonical main branch")
    subprocess.run(["git", "merge-base", "--is-ancestor", sha, main], check=True)
    # Publishing tools can change after a build. Reject app, build, CLI and version drift.
    changed = subprocess.check_output(["git", "diff", "--name-only", "--no-renames", "-z", sha, main])
    for path in changed.decode().split("\0"):
        require(not path or path.startswith(("docs/", "tests/", "Formula/"))
                or path in ("README.md", "CHANGELOG.md", "SECURITY.md", ".github/workflows/publish-images.yml",
                            "distribution/private_registry.py", "distribution/public_registry.py",
                            "distribution/install-homebrew.sh"), "Build again after changing release inputs")
    return sha


def preflight():
    public_package()
    run_id = os.environ["BUILD_RUN"]
    require(re.fullmatch(r"[1-9][0-9]*", run_id), "A numeric build run ID is required")
    head = os.environ["GITHUB_SHA"]
    require(os.environ["GITHUB_REPOSITORY"] == registry.REPO and os.environ["GITHUB_REF"] == "refs/heads/main"
            and registry.api(REPO + "/commits/main")["sha"] == head, "Use the current main branch")
    sha = verify_run(registry.api(REPO + "/actions/runs/" + run_id), head)
    checks = registry.api(REPO + "/actions/workflows/checks.yml/runs?event=push&branch=main&head_sha=" + sha)
    require(any(run["head_sha"] == sha and run["conclusion"] == "success" for run in checks["workflow_runs"]),
            "Wait for the main checks on the build revision")
    print(f"Approved build {run_id} of {sha} for {VERSION}", flush=True)
    return sha


def current_tags():
    tags = set()
    page = 1
    while True:
        versions = registry.api(f"{registry.PACKAGE}/versions?per_page=100&page={page}")
        for version in versions:
            tags.update(REGISTRY + ":" + tag for tag in version["metadata"]["container"]["tags"])
        if len(versions) < 100:
            return tags
        page += 1


def publish(work):
    revision = preflight()
    expected = {archive_name(cpu) for cpu in ARCHES} | {f"{PREFIX}-linux-{cpu}.cdx.json" for cpu in ARCHES}
    require({p.name for p in work.iterdir()} == expected and all(
        p.is_file() and not p.is_symlink() for p in work.iterdir()), "Unexpected build artifact")
    with tempfile.TemporaryDirectory() as temp:
        os.environ["DOCKER_CONFIG"] = str(Path(temp) / "auth")
        configs = registry.load_images(work, revision, download=False)
        tags = current_tags()
        registry.docker("login", "ghcr.io", "--username", os.environ["GITHUB_ACTOR"],
                        "--password-stdin", data=os.environ["GH_TOKEN"] + "\n")
        digest = registry.promote(revision, configs, check=public_package, existing=tags)
        registry.publish_compose(Path(temp), digest, existing=tags)
        public_package()
        registry.docker("buildx", "imagetools", "create", "--tag", LATEST, reference(digest))
        os.environ["DOCKER_CONFIG"] = str(Path(temp) / "anonymous")
        require(registry.descriptor(LATEST) == registry.descriptor(registry.IMAGE_TAG) == digest,
                "Anonymous latest and release digests must match")
        model = json.loads(registry.docker("compose", "--env-file", os.devnull, "-p", "modulex",
                                          "-f", "oci://" + registry.COMPOSE_TAG, "config", "--format", "json"))
        require(model["services"]["modulex"]["image"] == reference(digest), "Anonymous Compose mismatch")
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("digest=" + digest, file=out)
        print("MODULEX_IMAGE=" + reference(digest))


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        preflight()
    elif sys.argv[1:] == ["publish"]:
        publish(Path(os.environ["RUNNER_TEMP"]) / "images")
    else:
        raise SystemExit("Choose check or publish")
