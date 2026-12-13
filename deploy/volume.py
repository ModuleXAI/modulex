"""Mutual exclusion for startup, backups and restores on the same POSIX volume."""
import contextlib
import fcntl
import os
from pathlib import Path


def native_home() -> Path:
    """Keep earlier installations on their existing data and private keys."""
    if home := os.getenv("MODULEX_HOME"):
        return Path(home).expanduser()
    base = Path.home() / ".local" / "share"
    current = base / "modulex"
    previous = base / "modulex-community"
    if not current.exists() and previous.is_dir():
        return previous
    return current


def data_path(native: bool) -> Path:
    if not native:
        return Path("/data")
    return native_home().resolve() / "data"


@contextlib.contextmanager
def exclusive(data: Path):
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(data, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.fstat(fd).st_uid != os.geteuid():
            raise PermissionError("Use a volume owned by the installation account")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Installation is busy. Stop ModuleX before copying its data.") from exc
        yield
    finally:
        os.close(fd)
