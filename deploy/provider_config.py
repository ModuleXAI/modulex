"""Create a private configuration file for installation-wide service credentials."""
from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path
import re
import sys
import warnings

ROOT = Path(__file__).resolve().parents[1]


def allowed(name):
    return name == "E2B_API_KEY" or re.fullmatch(r"[A-Z0-9_]+_OAUTH2?_CLIENT_(ID|SECRET)", name)


def read_providers(path: Path):
    if not path.is_absolute() or path.resolve().is_relative_to(ROOT) and not path.is_relative_to(ROOT / "private"):
        raise ValueError("Choose an absolute private path outside the source checkout")
    values = json.loads(path.read_text())
    if not isinstance(values, dict) or not values or not all(
        allowed(k) and isinstance(v, str) and 0 < len(v) <= 8192 and "\x00" not in v
        for k, v in values.items()
    ):
        raise ValueError("Invalid provider settings")
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("providers", nargs="+", help="Integration names, such as github, gmail or e2b")
    args = parser.parse_args()
    if not sys.stdin.isatty() or args.output.resolve().is_relative_to(ROOT):
        parser.error("Use a trusted interactive terminal and a path outside the checkout")
    os.umask(0o077)
    warnings.simplefilter("error", getpass.GetPassWarning)
    values = {}
    for name in args.providers:
        if not re.fullmatch(r"[a-z0-9_]+", name):
            parser.error("Use lowercase integration names")
        fields = ["E2B_API_KEY"] if name == "e2b" else [
            name.upper() + "_OAUTH2_CLIENT_ID", name.upper() + "_OAUTH2_CLIENT_SECRET",
        ]
        for field in fields:
            value = getpass.getpass(field + " (hidden): ").strip()
            if not value:
                parser.error("Provider credentials cannot be empty")
            values[field] = value
    with args.output.open("x") as output:
        os.fchmod(output.fileno(), 0o600)
        json.dump(values, output)
    print("Created private provider settings.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Choose a new private file and check the supplied settings.") from None
