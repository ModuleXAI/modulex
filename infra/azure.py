"""Run the checked-in azd template with local, stable, private installation material."""
from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import warnings
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy"))
from postgres_config import SECRET_NAMES, generate


def settings(home: Path):
    """Keep the database and encryption credentials independent of the app revision."""
    path = home / "installation.json"
    if path.is_symlink():
        raise ValueError("Invalid secrets file")
    if not path.exists():
        if (home / ".azure").exists():
            raise ValueError("Recover the original installation keys before redeploying")
        db = generate("localhost", 5432, "modulex_app", secrets.token_urlsafe(48), "modulex")
        value = {"administratorPassword": secrets.token_urlsafe(48) + "aB3!",
                     "databaseSettings": {k: db[k] for k in (*SECRET_NAMES, "password")}}
        with path.open("x") as out:
            os.fchmod(out.fileno(), 0o600)
            json.dump(value, out)
            out.flush()
            os.fsync(out.fileno())
    info = path.stat()
    if info.st_uid != os.getuid() or not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        raise ValueError("Keep installation.json private")
    value = json.loads(path.read_text())
    if (set(value) != {"administratorPassword", "databaseSettings"}
            or set(value["databaseSettings"]) != {*SECRET_NAMES, "password"}):
        raise ValueError("Invalid installation settings")
    keys = [value["administratorPassword"], *(value["databaseSettings"][k] for k in (*SECRET_NAMES, "password"))]
    if (len(set(keys)) != len(keys) or not re.fullmatch(r"[A-Za-z0-9_-]{64}aB3!", keys[0])
            or not all(re.fullmatch(r"[A-Za-z0-9_-]{64}", k) for k in keys[1:])):
        raise ValueError("Invalid installation keys")
    return value


def workspace(name: str) -> Path:
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,30}[a-z0-9]", name):
        raise ValueError("Invalid environment name")
    home = Path.home() / ".config/modulex/azure" / name
    if home.is_symlink() or home.resolve().is_relative_to(ROOT):
        raise ValueError("Choose a private directory outside the source")
    home.mkdir(parents=True, mode=0o700, exist_ok=True)
    if home.stat().st_uid != os.getuid() or home.stat().st_mode & 0o077:
        raise ValueError("Invalid directory permissions")
    return home


@contextmanager
def project(home, credentials, registry, image):
    # Keep raw secure parameters outside the checkout and away from source packaging.
    if registry and (set(registry) != {"user", "token"}
                     or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", registry["user"])
                     or not re.fullmatch(r"[A-Za-z0-9_]{30,255}", registry["token"])):
        raise ValueError("Invalid read-only registry credentials")
    # azd rejects symlinks to .azure. Leave its state in place and isolate the
    # transient parameters in a separate, owner-only infrastructure directory.
    state = home / ".azure"
    state.mkdir(mode=0o700, exist_ok=True)
    if state.is_symlink() or state.stat().st_uid != os.getuid() or state.stat().st_mode & 0o077:
        raise ValueError("Private azd state required")
    with tempfile.TemporaryDirectory(dir=home, prefix="provision-") as folder:
        infra = Path(folder)
        for file in ("main.bicep", "stack.bicep"):
            shutil.copyfile(ROOT / "infra" / file, infra / file)
        params = json.loads((ROOT / "infra/main.parameters.json").read_text())
        values = {**credentials, "registry": registry}
        if image:
            if not re.fullmatch(r"ghcr\.io/modulexai/modulex@sha256:[0-9a-f]{64}", image):
                raise ValueError("Use a pinned ModuleX digest")
            values["image"] = image
        params["parameters"].update({key: {"value": val} for key, val in values.items()})
        with (infra / "main.parameters.json").open("x") as output:
            os.fchmod(output.fileno(), 0o600)
            json.dump(params, output)
        descriptor = home / "azure.yaml"
        source = (ROOT / "azure.yaml").read_text()
        if source.count("  path: infra\n") != 1:
            raise ValueError("Unexpected infrastructure layout")
        # Exclusive creation also rules out two simultaneous provisions for this environment.
        with descriptor.open("x") as stream:
            try:
                stream.write(source.replace("  path: infra\n", f"  path: {infra.name}\n"))
                stream.flush()
                yield home
            finally:
                descriptor.unlink(missing_ok=True)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("up", "setup"))
    parser.add_argument("name", help="Dedicated azd environment name, 3 to 32 lowercase characters")
    parser.add_argument("--registry-user", help="GitHub username for a private image")
    parser.add_argument("--public-image", action="store_true", help="Allow anonymous pulls after publication")
    parser.add_argument("--image", help="Override the default release with its GHCR index digest")
    parser.add_argument("--legacy", action="store_true", help="Display a setup code for 0.1.0-rc.3 or earlier")
    parser.add_argument("--location")
    parser.add_argument("--subscription")
    args = parser.parse_args()
    home = workspace(args.name)
    if args.action == "setup":
        if not args.legacy:
            print("In the private app console run /opt/modulex/py/.venv/bin/python -B /opt/modulex/deploy/admin.py")
            print("For 0.1.0-rc.3 and earlier only, repeat this command with --legacy.")
            return
        if not sys.stdout.isatty() or not (home / "installation.json").is_file():
            parser.error("Use a private terminal and an existing installation")
        print(settings(home)["databaseSettings"]["SETUP_TOKEN"])
        return
    if not shutil.which("azd"):
        parser.error("Install Azure Developer CLI and run azd auth login")
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error("Use an interactive operator terminal")
    if bool(args.registry_user) == args.public_image:
        parser.error("Select --registry-user USER or --public-image")
    registry = {}
    if args.registry_user:
        warnings.simplefilter("error", getpass.GetPassWarning)
        token = getpass.getpass("GHCR read-only token (hidden) ")
        if not token.strip():
            parser.error("Missing GHCR token")
        registry = {"user": args.registry_user, "token": token}
    print("Azure will bill this subscription for the app, network and managed database.")
    print("Back up the original installation.json privately. Stop active revisions before upgrades.")
    if input("Type the environment name to provision ").strip() != args.name:
        parser.error("Cancelled before provisioning")
    with project(home, settings(home), registry, args.image) as work:
        cmd = ["azd", "up", "--environment", args.name]
        if args.location:
            cmd.extend(["--location", args.location])
        if args.subscription:
            cmd.extend(["--subscription", args.subscription])
        subprocess.run(cmd, cwd=work, check=True)
    print("See docs/hosting.md for administrator setup with your selected image.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("Cancelled")
    except Exception as exc:  # noqa: BLE001 - report only the type
        sys.exit(f"Provisioning unavailable ({type(exc).__name__}). Check the selected environment and private settings.")
