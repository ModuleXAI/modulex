"""Prepare a dedicated managed database in an init container with a separate admin secret."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import psycopg
from postgres_config import connection
from psycopg import sql


def prepare(settings: dict, admin: dict, ca: str):
    # Validate the full runtime configuration before touching a remote database.
    dsn = connection(settings)
    role = settings["user"]
    if role != "modulex_app" or settings["database"] != "modulex":
        raise ValueError("Expected a dedicated ModuleX database")
    with psycopg.connect(host=settings["host"], port=settings["port"], dbname=settings["database"],
                         user=admin["user"], password=admin["password"], sslmode="verify-full",
                         sslrootcert=ca, connect_timeout=10, options="-c statement_timeout=30000") as db:
        db.execute("SELECT pg_advisory_xact_lock(723499810265)")
        db.execute("CREATE EXTENSION IF NOT EXISTS vector")
        db.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        record = db.execute(
            "SELECT rolcanlogin, rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls "
            "FROM pg_roles WHERE rolname = %s", (role,),
        ).fetchone()
        if not record:
            # Use libpq so the SQL command never contains the cleartext password.
            verifier = db.pgconn.encrypt_password(settings["password"].encode(), role.encode(),
                                                  b"scram-sha-256").decode()
            db.execute(sql.SQL("CREATE ROLE modulex_app LOGIN PASSWORD {}").format(sql.Literal(verifier)))
        elif record != (True, False, False, False, False, False):
            raise RuntimeError("Unsafe existing application role")
        db.execute("GRANT CONNECT ON DATABASE modulex TO modulex_app")
        db.execute("GRANT USAGE, CREATE ON SCHEMA public TO modulex_app")
    # Never reset the password of an existing installation on a failed login.
    with psycopg.connect(dsn, sslrootcert=ca, connect_timeout=10) as app:
        app.execute("SELECT 1")


def main():
    settings = json.loads(Path(os.environ["MODULEX_DATABASE_CONFIG"]).read_text())
    admin = json.loads(Path(os.environ["MODULEX_DATABASE_ADMIN"]).read_text())
    ca = os.getenv("MODULEX_CA_FILE", "/etc/ssl/certs/ca-certificates.crt")
    for attempt in range(12):
        try:
            prepare(settings, admin, ca)
            print("ModuleX | managed database initialized", flush=True)
            return
        except psycopg.OperationalError:
            if attempt == 11:
                raise
            time.sleep(5)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - keep private diagnostics out of logs
        raise SystemExit("ModuleX | database initialization failed. Check networking, TLS and database roles.") from None
