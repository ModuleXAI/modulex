"""Server-minted storage keys (Phase 2).

Keys are ALWAYS minted server-side and are org-prefixed: the prefix is the tenancy anchor that
register/finalize re-validates against the caller's organization, so a client can never smuggle a
key belonging to another tenant.
"""
import re
import uuid
from pathlib import Path
from typing import Any


def sanitize_filename(filename: str) -> str:
    """Blob/filesystem-safe name: strip any path, keep [A-Za-z0-9.-], collapse the rest to '_'."""
    base = Path(filename or "").name
    safe = re.sub(r"[^A-Za-z0-9.\-]", "_", base)
    return safe if safe not in ("", ".", "..") else "file"


def build_file_storage_key(organization_id: Any, file_id: Any, filename: str) -> str:
    """Org-prefixed blob key for an Organization File: ``{org}/{file_id}/{safe_name}``.

    Mirrors the knowledge-base convention (org segment first) so the same
    ``key.startswith(f"{org}/")`` ownership check applies on register.
    """
    return f"{organization_id}/{file_id}/{sanitize_filename(filename)}"


def build_file_revision_key(organization_id: Any, file_id: Any, filename: str) -> str:
    """A FRESH org-prefixed key for a new revision of an existing file.

    A server-side save writes the new bytes to a NEW object and only then swaps the row onto it, so
    the previous object stays readable until the accounting transaction commits — a failed save can
    never leave the row pointing at half-written or already-deleted bytes. That requires a key which
    cannot collide with the current one, which ``build_file_storage_key`` (deterministic in
    ``file_id`` + name) would.

    Keeps the ``{org}/`` prefix, so the same tenancy check and the serve endpoint's ownership test
    apply unchanged.
    """
    return f"{organization_id}/{file_id}/{uuid.uuid4().hex}/{sanitize_filename(filename)}"
