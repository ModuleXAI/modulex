"""Initialize the sole administrator from a trusted deployment or host terminal."""
import argparse
import asyncio
import getpass
import os
import sys
import uuid
import warnings

from argon2 import PasswordHasher
from pydantic import EmailStr, TypeAdapter

from operator_db import connect
from volume import data_path


async def provision(data, email="", password="", *, startup=False):
    db = await connect(data)
    try:
        async with db.transaction():
            await db.execute("SELECT pg_advisory_xact_lock(991003)")
            if await db.fetchval("SELECT EXISTS(SELECT FROM users WHERE role='INSTANCE_ADMIN')"):
                return "existing"
            legacy = await db.fetchval("SELECT EXISTS(SELECT FROM users)")
            if legacy:
                # Only upgrade automatically when there is a single, unambiguous owner.
                owners = await db.fetch("""
                    SELECT DISTINCT u.id, u.email, u.password_hash FROM users u
                    JOIN organization_members m ON m.user_id=u.id AND m.is_active
                    WHERE m.role='owner' AND u.is_active
                """)
                if startup:
                    if len(owners) != 1:
                        return "pending"
                    uid = owners[0]["id"]
                else:
                    selected = next((u for u in owners if u["email"] == email.strip().lower()), None)
                    if not selected or not PasswordHasher().verify(selected["password_hash"], password):
                        raise ValueError("An existing owner's credentials are required")
                    uid = selected["id"]
                await db.execute("UPDATE users SET role='INSTANCE_ADMIN' WHERE id=$1", uid)
                # An older owner may have issued these before the installation had a single admin.
                await db.execute("UPDATE organization_invitations SET status='canceled', canceled_at=now() "
                                 "WHERE status='pending'")
                await db.execute("DELETE FROM local_sessions WHERE user_id=$1", uid)
                return "upgraded"
            if startup and not email and not password:
                return "pending"
            email = str(TypeAdapter(EmailStr).validate_python(email)).lower()
            if not 12 <= len(password) <= 512 or not password.strip():
                raise ValueError("Invalid password")
            encoded = PasswordHasher().hash(password)
            await db.execute("""
                INSERT INTO users(id,email,username,password_hash,role,is_active,created_at,updated_at)
                VALUES($1,$2,$3,$4,'INSTANCE_ADMIN',true,now(),now())
            """, uuid.uuid4(), email, email.split("@")[0], encoded)
            return "created"
    finally:
        await db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true")
    parser.add_argument("--startup", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.startup:
        email, password = (os.getenv("MODULEX_ADMIN_" + k, "") for k in ("EMAIL", "PASSWORD"))
    else:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            parser.error("Use a private interactive terminal")
        warnings.simplefilter("error", getpass.GetPassWarning)
        email = getpass.getpass("Administrator email (hidden): ")
        password = getpass.getpass("Password (12 to 512 characters, or existing owner's password): ")
        if password != getpass.getpass("Confirm password: "):
            raise SystemExit("Passwords do not match.")
    try:
        result = asyncio.run(provision(data_path(args.native), email, password, startup=args.startup))
    except Exception:
        raise SystemExit("Admin setup failed. Check the database and account details.") from None
    if not args.startup:
        if result == "existing":
            raise SystemExit("An administrator already exists. Use account recovery if needed.")
        print("Administrator ready. Sign in to ModuleX.")


if __name__ == "__main__":
    main()
