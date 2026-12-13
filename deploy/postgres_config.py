"""Prepare a private settings file for an operator-managed PostgreSQL installation."""
from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import sys
from urllib.parse import quote
import warnings

SECRET_NAMES = ("ENCRYPTION_KEY", "JWT_SIGNING_KEY", "API_KEY_PEPPER", "INTERNAL_API_SECRET", "SETUP_TOKEN")
ROOT = Path(__file__).resolve().parents[1]


def connection(config):
    host, port = config["host"], config["port"]
    user, password, database = (config[key] for key in ("user", "password", "database"))
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", host)
            or type(port) is not int or not 1 <= port <= 65535
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,63}", database)
            or not all(isinstance(s, str) and s and "\x00" not in s for s in (password, user))):
        raise ValueError("Invalid database configuration")
    for name in SECRET_NAMES:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{43,128}", config[name]):
            raise ValueError("Incomplete installation keys")
    if len({config[k] for k in SECRET_NAMES}) != len(SECRET_NAMES):
        raise ValueError("Duplicate installation keys")
    credentials = quote(user, safe="") + ":" + quote(password, safe="")
    return f"postgresql://{credentials}@{host}:{port}/{database}?sslmode=verify-full"


def generate(host, port, user, password, database):
    config = dict(host=host, port=port, user=user, password=password, database=database)
    config.update({key: secrets.token_urlsafe(48) for key in SECRET_NAMES})
    connection(config)
    return config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int, default=5432)
    args = parser.parse_args()
    if not sys.stdin.isatty() or args.output.resolve().is_relative_to(ROOT):
        parser.error("Use a trusted interactive terminal and an output path outside the checkout")
    os.umask(0o077)
    warnings.simplefilter("error", getpass.GetPassWarning)
    config = generate(input("Database host: ").strip(), args.port, input("Role: ").strip(),
                      getpass.getpass("Database password: "), input("Database name: ").strip())
    with args.output.open("x") as output:
        os.fchmod(output.fileno(), 0o600)
        json.dump(config, output)
    print("Private settings created. Keep an encrypted copy with your recovery materials.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Cannot create settings. Check inputs and choose a new private file.") from None
