"""Add optional, owner-only tools for an unprivileged native installation."""
import os

from volume import native_home


def use_private_tools():
    root = native_home()
    tools = root / "tools"
    if not tools.exists():
        return
    for directory in (root, tools, tools / "bin"):
        if directory.is_symlink() or directory.stat().st_uid != os.geteuid() or directory.stat().st_mode & 0o022:
            raise SystemExit("Use a private installation directory owned by this account.")
    os.environ["PATH"] = str((tools / "bin").resolve()) + os.pathsep + os.environ["PATH"]
