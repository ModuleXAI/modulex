"""Check the independent, offline publication candidate before connecting it to a remote."""
from __future__ import annotations

import argparse
import re

from source_review import git, review, staged


def require(value, message):
    if not value:
        raise SystemExit(message)


def check(expected_tree):
    require(re.fullmatch(r"[0-9a-f]{40,64}", expected_tree), "Supply the reviewed tree object ID")
    require(git("rev-parse", "--is-shallow-repository").strip() == b"false", "Shallow history")
    require(not git("remote").strip(), "Prepare the snapshot without remotes")
    require(git("for-each-ref", "--format=%(refname)").splitlines() == [b"refs/heads/main"],
            "The candidate must contain main alone")
    require(git("rev-list", "--count", "--all").strip() == b"1", "Expected a single root commit")
    require(git("rev-parse", "HEAD^{tree}").decode().strip() == expected_tree, "Unexpected snapshot")
    require(not git("status", "--porcelain", "--ignored", "--untracked-files=all").strip(),
            "Unexpected worktree or index changes")
    require(not git("fsck", "--full", "--strict", "--unreachable", "--no-reflogs").strip(),
            "Unexpected objects outside the root commit")
    require(git("log", "-1", "--format=%ae%n%ce").splitlines() == [b"contributors@modulex.invalid"] * 2,
            "Check author and committer identity")
    snapshot = dict(staged())
    require(not list(review(snapshot)), "Run the source review and resolve outstanding findings")
    print(f"Independent main verified with {len(snapshot)} files. Check history and directory secrets separately.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected_tree", help="git rev-parse HEAD^{tree} in the reviewed source checkout")
    check(parser.parse_args().expected_tree)
