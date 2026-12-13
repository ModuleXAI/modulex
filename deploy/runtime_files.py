"""Assemble the runtime filesystem during the Docker build, including package records."""

from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path("/export")
LIBRARIES = (
    "libc6", "libgcc-s1", "libstdc++6", "libcrypt1", "libbz2-1.0", "liblzma5", "libzstd1",
    "zlib1g", "libdb5.3t64", "libgdbm6t64", "libffi8", "libssl3t64", "libpcre2-8-0",
)
PACKAGES = (
    *LIBRARIES, "base-files", "base-passwd", "ca-certificates", "coreutils", "dash",
    "libc-bin", "netbase", "openssl", "tzdata", "tini", "passwd",
)


def copy(source, *, ignore=None):
    src = Path(source)
    target = ROOT / src.relative_to("/")
    target.parent.mkdir(parents=True, exist_ok=True)
    if src.is_symlink():
        target.symlink_to(src.readlink())
    elif src.is_dir():
        shutil.copytree(src, target, symlinks=True, ignore=ignore)
    else:
        shutil.copy2(src, target)


def build():
    if ROOT.exists() or sys.prefix != "/usr/local":
        raise SystemExit("Run only from the Docker build stage")
    ROOT.mkdir()
    for entry in ("/bin", "/sbin", "/lib", "/lib64"):
        if Path(entry).is_symlink():
            copy(entry)
    for path in (
        "/etc/passwd", "/etc/group", "/etc/nsswitch.conf", "/etc/services", "/etc/protocols",
        "/etc/debian_version", "/etc/os-release", "/usr/lib/os-release", "/etc/localtime",
        "/usr/share/zoneinfo", "/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/openssl.cnf",
        "/usr/lib/ssl/cert.pem", "/usr/lib/ssl/certs", "/usr/lib/ssl/openssl.cnf",
        "/etc/ld.so.conf", "/etc/ld.so.conf.d", "/usr/lib/locale/C.utf8", "/usr/sbin/ldconfig",
        "/usr/bin/tini", "/usr/bin/dash", "/usr/bin/sh", "/usr/bin/cat", "/usr/bin/test",
        "/usr/local/bin/nginx", "/usr/local/bin/node", "/usr/local/bin/valkey-server",
        "/usr/local/bin/python", "/usr/local/bin/python3", "/usr/local/bin/python3.12",
        "/usr/share/common-licenses", "/usr/local/share/licenses", "/opt/pgsql",
    ):
        copy(path)

    # Keep Debian's dynamic loader and the multiarch library paths on both supported CPUs.
    paths = subprocess.check_output(["dpkg-query", "-L", *LIBRARIES], text=True).splitlines()
    for name in sorted(set(paths)):
        if name.startswith(("/usr/lib/", "/usr/lib64/")) and (Path(name).is_symlink() or Path(name).is_file()):
            copy(name)
    for lib in Path("/usr/local/lib").glob("lib*.so*"):
        copy(lib)
    # This server has no GUI or interactive shell clients. uuid uses Python's OS entropy fallback.
    copy("/usr/local/lib/python3.12", ignore=shutil.ignore_patterns(
        "__pycache__", "ensurepip", "idlelib", "tkinter", "_tkinter.*", "_curses*",
        "readline.*", "_uuid.*",
    ))
    # Retain attribution and installed package versions for offline inventory and security scans.
    db = ROOT / "var/lib/dpkg"
    db.mkdir(parents=True)
    with (db / "status").open("wb") as status:
        for package in sorted(PACKAGES):
            status.write(subprocess.check_output(["dpkg-query", "-s", package]).rstrip() + b"\n\n")
            copy(f"/usr/share/doc/{package}/copyright")

    for name, mode in (("run", 0o755), ("tmp", 0o1777), ("opt/modulex/private", 0o700)):
        path = ROOT / name
        path.mkdir(parents=True)
        path.chmod(mode)
    subprocess.run(["ldconfig", "-r", str(ROOT)], check=True)


if __name__ == "__main__":
    build()
