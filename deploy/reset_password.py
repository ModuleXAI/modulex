"""Reset a local login from a trusted terminal on the running installation."""
import argparse
import asyncio
import getpass
import json
import ssl
import os
from pathlib import Path
import pwd
import sys
import warnings

from argon2 import PasswordHasher
import asyncpg

from volume import data_path


async def reset(data: Path, email: str, password: str):
    if not email or not 12 <= len(password) <= 512:
        raise ValueError("Invalid email or password length")
    encoded = PasswordHasher().hash(password)
    if path := os.getenv("MODULEX_DATABASE_CONFIG"):
        from postgres_config import connection
        config = json.loads(Path(path).read_text())
        connection(config)
        tls = ssl.create_default_context(cafile=os.getenv("MODULEX_CA_FILE"))
        options = {key: config[key] for key in ("host", "port", "database", "user", "password")}
        options["ssl"] = tls
    else:
        options = {
            "host": "127.0.0.1",
            "port": int((data / "postgres/postmaster.pid").read_text().splitlines()[3]),
            "database": "modulex",
            "user": "modulex_app" if pwd.getpwuid(os.getuid()).pw_name == "modulex" else "modulex",
            "password": (data / "private/POSTGRES_PASSWORD").read_text().strip(),
        }
    db = await asyncpg.connect(**options, timeout=5, command_timeout=10)
    try:
        async with db.transaction():
            uid = await db.fetchval(
                "UPDATE users SET password_hash=$1, updated_at=now() AT TIME ZONE 'UTC' "
                "WHERE email=$2 AND is_active RETURNING id", encoded, email.strip().lower(),
            )
            if not uid:
                raise ValueError("No active account")
            await db.execute("DELETE FROM local_sessions WHERE user_id=$1", uid)
    finally:
        await db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true", help="Use the native data directory")
    args = parser.parse_args()
    if not sys.stdin.isatty():
        parser.error("Run interactively from the installation terminal")
    warnings.simplefilter("error", getpass.GetPassWarning)
    email = getpass.getpass("Account email (hidden): ")
    password = getpass.getpass("New password (12 to 512 characters): ")
    if password != getpass.getpass("Confirm password: "):
        raise SystemExit("Passwords do not match.")
    try:
        asyncio.run(reset(data_path(args.native), email, password))
    except Exception:
        raise SystemExit("Reset failed. Check the active account, password length and running installation.") from None
    print("Password reset. Existing login sessions have been revoked.")


if __name__ == "__main__":
    main()
