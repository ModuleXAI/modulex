"""Send a public test script to a disposable container, independent of the checkout umask."""
from __future__ import annotations

import io
from pathlib import Path
import subprocess
import sys
import tarfile

SCRIPTS = {"database_fixture.py", "installation.py", "local_provider.py", "services.py"}


def send(container, *names, env=None):
    if not names or not set(names) <= SCRIPTS:
        raise ValueError("Expected a bundled Python test script")
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for name in names:
            path = Path(__file__).with_name(name)
            if path.is_symlink():
                raise ValueError("Test script must be a regular file")
            content = path.read_bytes()
            entry = tarfile.TarInfo(name)
            entry.size = len(content)
            entry.mode = 0o644
            archive.addfile(entry, io.BytesIO(content))
    subprocess.run(["docker", "cp", "-", container + ":/tmp/"], input=stream.getvalue(),
                   check=True, capture_output=True, timeout=60, env=env)


if __name__ == "__main__":
    send(*sys.argv[1:])
