"""Install verified WebAssembly interpreters at build time, never on a request."""
from __future__ import annotations

import hashlib
import io
from pathlib import Path
import sys
import time
from urllib.request import urlopen
from zipfile import ZipFile

PYTHON = (
    "https://github.com/brettcannon/cpython-wasi-build/releases/download/v3.15.2/python-3.15.2-wasi_sdk-33.zip",
    15528008, "b8a63559c56760bbdc310dedb74fd69d10bcbafae26b705bea0ad353ad256888",
)
JAVASCRIPT = (
    "https://github.com/quickjs-ng/quickjs/releases/download/v0.18.0/qjs-wasi.wasm",
    1571399, "2c218412cb8b17e46ee91bea7556ec38f5b9b6bd6312fddd3ceeed14aa71eaaa",
)
JS_LICENSE = (
    "https://raw.githubusercontent.com/quickjs-ng/quickjs/v0.18.0/LICENSE",
    1212, "96f73f9d2a16c21a36b418f06073be26e7d6d5e7c1bc99756b21a4f2c74ef171",
)


def verified(asset):
    url, size, digest = asset
    for attempt in range(3):
        try:
            with urlopen(url, timeout=120) as response:
                body = response.read(size + 1)
            if len(body) != size or hashlib.sha256(body).hexdigest() != digest:
                raise ValueError("Interpreter checksum mismatch")
            return body
        except OSError:
            if attempt == 2:
                raise RuntimeError("Failed to download the Code interpreters") from None
            time.sleep(2 ** attempt)


def install(target):
    target.mkdir(exist_ok=True, parents=True)
    with ZipFile(io.BytesIO(verified(PYTHON))) as archive:
        for entry in archive.infolist():
            if entry.is_dir():
                continue
            if entry.filename not in {"LICENSE", "python.wasm"} and not entry.filename.startswith("lib/"):
                raise ValueError("Unexpected interpreter file")
            path = (target / entry.filename).resolve()
            if not path.is_relative_to(target.resolve()):
                raise ValueError("Invalid interpreter path")
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(archive.read(entry))
    (target / "lib/python3.15/lib-dynload").mkdir(exist_ok=True)
    (target / "qjs.wasm").write_bytes(verified(JAVASCRIPT))
    (target / "LICENSE.quickjs").write_bytes(verified(JS_LICENSE))


if __name__ == "__main__":
    install(Path(sys.argv[1]))
