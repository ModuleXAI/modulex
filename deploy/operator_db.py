"""Database connection for operator commands on the installation host."""
import json
import os
from pathlib import Path
import pwd
import ssl

import asyncpg

from postgres_config import connection


async def connect(data: Path):
    """Use the same private settings as the running installation."""
    if path := os.getenv("MODULEX_DATABASE_CONFIG"):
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
    return await asyncpg.connect(**options, timeout=5, command_timeout=10)
