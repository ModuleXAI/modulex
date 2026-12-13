"""Activate one verified Project hostname after the operator has configured routing and TLS."""
import argparse
import asyncio
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import UUID

from operator_db import connect
from volume import data_path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py/app/services/projects"))
from custom_domain import check_domain  # noqa: E402


async def activate(data: Path, project_id: UUID, domain: str):
    target = os.getenv("PROJECTS_CUSTOM_DOMAIN_CNAME_TARGET", "").strip()
    verification = os.getenv("PROJECTS_CUSTOM_DOMAIN_VERIFICATION_ID", "").strip()
    apex = os.getenv("PROJECTS_BASE_DOMAIN", "").strip().strip(".").lower()
    workspace = urlsplit(os.getenv("PUBLIC_URL", "")).hostname
    domain = domain.strip().rstrip(".").lower()
    if not target or not verification or not domain or domain in {workspace, "localhost"}:
        raise ValueError("Check custom domain settings")
    # The resolver reserves direct children of the base domain for generated labels.
    if apex and domain.partition(".")[2] == apex:
        raise ValueError("Reserved project address")

    db = await connect(data)
    try:
        # Match the immutable project ID as well as the hostname. Avoid holding a
        # database lock during DNS lookup. Claim edits invalidate this approval.
        version = await db.fetchval(
            "SELECT version FROM projects WHERE id=$1 AND custom_domain=$2 "
            "AND custom_domain_status='verifying' AND deleted_at IS NULL", project_id, domain,
        )
        if version is None:
            raise ValueError("Expected a verified project domain")
        records = await check_domain(domain, cname_target=target, verification_id=verification)
        if not records.ok:
            raise ValueError("DNS records no longer match")
        activated = await db.fetchval(
            "UPDATE projects SET custom_domain_status='active', updated_at=now(), version=version+1 "
            "WHERE id=$1 AND custom_domain=$2 AND version=$3 AND deleted_at IS NULL "
            "AND custom_domain_status='verifying' RETURNING id", project_id, domain, version,
        )
        if not activated:
            raise ValueError("Project changed during activation")
    finally:
        await db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_id", type=UUID, help="Project ID from the project page URL")
    parser.add_argument("domain", help="Exact hostname already bound to this installation")
    parser.add_argument("--native", action="store_true", help="Use the native data directory")
    args = parser.parse_args()
    try:
        asyncio.run(activate(data_path(args.native), args.project_id, args.domain))
    except Exception:
        raise SystemExit("Activation failed. Check the project ID, verified domain, DNS records "
                         "and installation settings.") from None
    print("Project domain activated. Allow up to 30 seconds for routing caches to refresh.")


if __name__ == "__main__":
    main()
