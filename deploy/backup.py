"""Create or restore an encrypted cold backup of a stopped installation."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DIRECTORIES = {"private": "root", "postgres": "postgres", "files": "modulex", "knowledge": "modulex"}
CHUNK = 1024 * 1024


def metadata(native: bool) -> bytes:
    import pwd

    major = subprocess.check_output(["postgres", "--version"], text=True).split()[2].split(".")[0]
    value = dict(format=1, system=platform.system(), arch=platform.machine(), major=major,
                 account=pwd.getpwuid(os.getuid()).pw_name if native else None)
    return json.dumps(value, sort_keys=True).encode()


def validate(data: Path):
    for path in DIRECTORIES:
        if not (data / path).is_dir() or (data / path).is_symlink():
            raise ValueError("Incomplete data volume")
    for key in ("API_KEY_PEPPER", "ENCRYPTION_KEY", "INTERNAL_API_SECRET", "JWT_SIGNING_KEY",
                "POSTGRES_PASSWORD", "SETUP_TOKEN"):
        if not (data / "private" / key).is_file():
            raise ValueError("Missing installation secret")
    if not (data / "postgres/PG_VERSION").is_file() or (data / "postgres/postmaster.pid").exists():
        raise ValueError("PostgreSQL must have finished a clean shutdown")


def pack(data: Path, native: bool, output):
    validate(data)
    header = metadata(native)

    def check(info):
        if not (info.isdir() or info.isfile()):
            raise ValueError("Only regular files and directories can be backed up")
        info.uname = info.gname = ""
        return info

    with tarfile.open(fileobj=output, mode="w|gz", bufsize=CHUNK) as archive:
        info = tarfile.TarInfo("modulex.json")
        info.size = len(header)
        archive.addfile(info, io.BytesIO(header))
        for name in DIRECTORIES:
            archive.add(data / name, arcname=name, filter=check)
        archive.addfile(tarfile.TarInfo("complete"))


class VerifiedStream(io.RawIOBase):
    """EOF is valid only after the host has confirmed age authenticated the final block."""

    def __init__(self, pipe):
        self.pipe = pipe
        self.remaining = 0
        self.verified = False

    def readable(self):
        return True

    def readinto(self, buf):
        if self.verified or not buf:
            return 0
        if not self.remaining:
            header = self.pipe.read(4)
            if len(header) != 4:
                raise EOFError("Decryption incomplete")
            self.remaining = int.from_bytes(header, "big")
            if not self.remaining:
                self.verified = True
                return 0
            if self.remaining > CHUNK:
                raise ValueError("Invalid block length")
        read = self.pipe.readinto(memoryview(buf)[:self.remaining])
        if not read:
            raise EOFError("Incomplete data")
        self.remaining -= read
        return read


def unpack(data: Path, native: bool, pipe):
    import pwd

    if any(data.iterdir()):
        raise ValueError("Restore requires an empty volume")
    stream = VerifiedStream(pipe)
    with tempfile.TemporaryDirectory(dir=data, prefix=".restore-") as tmp:
        staging = Path(tmp)
        complete = False
        with tarfile.open(fileobj=stream, mode="r|gz", bufsize=CHUNK) as archive:
            first = archive.next()
            if not first or first.name != "modulex.json" or not first.isfile() or first.size > 4096:
                raise ValueError("Missing version information")
            if archive.extractfile(first).read() != metadata(native):
                raise ValueError("Use the original platform, database major version and install mode")
            while (item := archive.next()) is not None:
                if complete:
                    raise ValueError("Unexpected extra data")
                if item.name == "complete" and item.isfile() and item.size == 0:
                    complete = True
                    continue
                name = PurePosixPath(item.name)
                if (not name.parts or name.parts[0] not in DIRECTORIES or ".." in name.parts
                        or name.as_posix() != item.name or item.size < 0 or item.issparse()):
                    raise ValueError("Invalid backup entry")
                dest = staging / name
                if item.isdir():
                    dest.mkdir(mode=0o700)
                elif item.isfile():
                    with dest.open("xb") as file:
                        shutil.copyfileobj(archive.extractfile(item), file, CHUNK)
                else:
                    raise ValueError("Invalid file type")
                if not native:
                    owner = pwd.getpwnam(DIRECTORIES[name.parts[0]])
                    os.chown(dest, owner.pw_uid, owner.pw_gid)
        while stream.read(CHUNK):
            pass
        if not (complete and stream.verified):
            raise ValueError("Incomplete backup")
        validate(staging)
        # Publish private/ last. An interrupted restore must never initialize new keys.
        for name in ("postgres", "files", "knowledge", "private"):
            (staging / name).rename(data / name)


def worker(command, native):
    from volume import data_path, exclusive

    data = data_path(native)
    with exclusive(data):
        if command == "_pack":
            if sys.stdout.isatty():
                raise ValueError("Refusing plaintext terminal output")
            pack(data, native, sys.stdout.buffer)
        else:
            unpack(data, native, sys.stdin.buffer)


def create(args, run):
    enc = ["age", "-r", args.recipient] if args.recipient else ["age", "-p"]
    with args.path.open("xb") as out:
        try:
            with subprocess.Popen(run("_pack"), stdout=subprocess.PIPE, cwd=ROOT) as source:
                try:
                    subprocess.run(enc, stdin=source.stdout, stdout=out, check=True)
                finally:
                    source.stdout.close()
                if source.wait():
                    raise RuntimeError("Could not read a stopped volume")
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            args.path.unlink(missing_ok=True)
            raise


def restore(args, run):
    dec = ["age", "-d"]
    if args.identity:
        dec += ["-i", str(args.identity)]
    with args.path.open("rb") as backup:
        with subprocess.Popen(dec, stdin=backup, stdout=subprocess.PIPE) as source:
            try:
                with subprocess.Popen(run("_restore"), stdin=subprocess.PIPE, cwd=ROOT) as target:
                    with target.stdin as pipe:
                        while block := source.stdout.read(CHUNK):
                            pipe.write(len(block).to_bytes(4, "big"))
                            pipe.write(block)
                        if source.wait():
                            raise ValueError("Decryption failed")
                        pipe.write(bytes(4))
                    if target.wait():
                        raise ValueError("Could not restore the volume")
            finally:
                source.stdout.close()


def main():
    if os.geteuid() != 0:
        from native_tools import use_private_tools
        use_private_tools()
    os.umask(0o077)
    if sys.argv[1:2] in (["_pack"], ["_restore"]):
        worker(sys.argv[1], "--native" in sys.argv)
        return
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for action in ("create", "restore"):
        child = sub.add_parser(action)
        child.add_argument("path", type=Path, help="Encrypted .age file outside the checkout")
        child.add_argument("--native", action="store_true", help="Use MODULEX_HOME instead of Compose")
        if action == "create":
            child.add_argument("--recipient", help="Public age recipient. Omit for a passphrase prompt.")
        else:
            child.add_argument("--identity", type=Path, help="Private identity file for recipient encryption")
    args = parser.parse_args()
    if not shutil.which("age"):
        parser.error("Install age on the host first")
    if args.path.suffix != ".age" or args.path.resolve().is_relative_to(ROOT):
        parser.error("Choose a .age file outside the source checkout")
    if args.native:
        from volume import data_path
        if args.path.resolve().is_relative_to(data_path(True)):
            parser.error("Choose a location outside the installation volume")

    def run(command):
        if args.native:
            return [sys.executable, str(Path(__file__).resolve()), command, "--native"]
        return ["docker", "compose", "run", "--rm", "--no-deps", "-T", "--entrypoint",
                "python", "modulex", "/opt/modulex/deploy/backup.py", command]

    if args.command == "create":
        create(args, run)
        print("Encrypted backup created.")
    else:
        restore(args, run)
        print("Data restored. Start ModuleX and verify the installation.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Do not leak any database, filesystem or account details on error.
        print(f"Backup operation failed ({type(exc).__name__}). Check the key, installation version, "
              "available space and volume state. Stop ModuleX first and restore to an empty volume.",
              file=sys.stderr)
        sys.exit(1)
