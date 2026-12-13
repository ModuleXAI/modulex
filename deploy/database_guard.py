"""Hold the single-installation lease for the lifetime of an external database deployment."""
import hmac
import os
from pathlib import Path
import time

import psycopg

# The application relies on instance-local pub/sub. Never run two instances against one database.
LEASE = 723499810264


def hold_lease():
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10, autocommit=True,
                         options="-c statement_timeout=15000") as db:
        if not db.execute("SELECT pg_try_advisory_lock(%s)", (LEASE,)).fetchone()[0]:
            raise RuntimeError("Installation already running")
        if not db.execute("SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()").fetchone()[0]:
            raise RuntimeError("Database encryption required")
        extensions = db.execute(
            "SELECT count(*) FROM pg_extension WHERE extname IN ('vector','pg_trgm')"
        ).fetchone()[0]
        if extensions != 2:
            raise RuntimeError("Preinstall the required extensions")
        with db.transaction():
            db.execute("""
                CREATE TABLE IF NOT EXISTS modulex_installation (
                    singleton boolean PRIMARY KEY DEFAULT TRUE CHECK (singleton),
                    key_digest text NOT NULL
                )
            """)
            fingerprint = os.environ["INSTALLATION_DIGEST"]
            row = db.execute("SELECT key_digest FROM modulex_installation").fetchone()
            if row is None:
                if db.execute("SELECT to_regclass('public.users') IS NOT NULL").fetchone()[0]:
                    raise RuntimeError("Use a new database or a full database restore")
                db.execute("INSERT INTO modulex_installation(key_digest) VALUES (%s)", (fingerprint,))
            elif not hmac.compare_digest(fingerprint, row[0]):
                raise RuntimeError("Use the installation's original keys")
            db.execute("""
                CREATE TABLE IF NOT EXISTS modulex_objects (
                    bucket text NOT NULL CHECK (bucket IN ('files','knowledge')),
                    object_key text NOT NULL,
                    body bytea NOT NULL,
                    media_type text,
                    PRIMARY KEY (bucket, object_key)
                )
            """)
        Path(os.environ["HOME"], "database-ready").touch(mode=0o600)
        while True:
            time.sleep(5)
            db.execute("SELECT 1")


if __name__ == "__main__":
    try:
        hold_lease()
    except Exception:
        raise SystemExit(1) from None
