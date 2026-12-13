"""One trusted interpreter per process. Only the WebAssembly guest runs user code."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

import wasmtime as wasm

LIMIT = 1024 * 1024
MARKER = b"\x1eMODULEX_RESULT:"

# These programs run inside CPython/WASI and QuickJS/WASI. The host passes the
# request over a private pipe and never evaluates or imports user source.
PYTHON_GUEST = r"""
import ast, json, sys
request = json.load(sys.stdin)
scope = dict(request["variables"], __name__="__main__")
tree = ast.parse(request["code"], filename="<code>")
if tree.body and isinstance(tree.body[-1], ast.Expr):
    node = tree.body[-1]
    tree.body[-1] = ast.copy_location(
        ast.Assign(targets=[ast.Name(id="__mx_result", ctx=ast.Store())], value=node.value), node
    )
    ast.fix_missing_locations(tree)
exec(compile(tree, "<code>", "exec"), scope)
value = scope.get("__mx_result", scope.get("result"))
print("\x1eMODULEX_RESULT:" + json.dumps(value, default=str, allow_nan=False))
"""
JS_GUEST = r"""
(() => {
  const input = JSON.parse(std.in.readAsString());
  for (const [name, value] of Object.entries(input.variables)) {
    Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
  }
  const result = (0, eval)(input.code);
  Promise.resolve(result).then(value => {
    print("\x1eMODULEX_RESULT:" + JSON.stringify(value ?? null));
  });
})();
"""


def main(base: Path, language: str):
    config = wasm.Config()
    config.cranelift_opt_level = "none"
    config.consume_fuel = True
    engine = wasm.Engine(config)
    store = wasm.Store(engine)
    store.set_limits(memory_size=128 * 1024 * 1024, instances=1, memories=1)
    store.set_fuel(50_000_000_000)
    wasi = wasm.WasiConfig()
    wasi.inherit_stdin()
    stdout, stderr = bytearray(), bytearray()

    def receive(buffer, data):
        if len(stdout) + len(stderr) + len(data) > LIMIT:
            os._exit(72)
        buffer.extend(data)

    wasi.stdout_custom = lambda data: receive(stdout, data)
    wasi.stderr_custom = lambda data: receive(stderr, data)
    if language == "python":
        # Only the standard library is visible and its contents are immutable.
        wasi.preopen_dir(str(base / "lib"), "/lib", fs_mutable=False)
        wasi.env = [("PYTHONHOME", "/"), ("PYTHONUTF8", "1")]
        wasi.argv = ["python", "-B", "-S", "-c", PYTHON_GUEST]
        binary = "python.wasm"
    elif language == "javascript":
        wasi.argv = ["qjs", "--std", "-e", JS_GUEST]
        binary = "qjs.wasm"
    else:
        raise ValueError("Unsupported language")
    store.set_wasi(wasi)
    linker = wasm.Linker(engine)
    linker.define_wasi()
    module = wasm.Module.from_file(engine, str(base / binary))
    instance = linker.instantiate(store, module)
    error = None
    result = None
    try:
        instance.exports(store)["_start"](store)
    except wasm.ExitTrap as exc:
        if exc.code:
            error = "The program exited with an error."
    except wasm.Trap:
        error = "The program stopped or exceeded its execution budget."
    output, marker, tail = stdout.rpartition(MARKER)
    if not marker:
        output = stdout
        error = error or "The program ended without a result."
    elif not error:
        try:
            result = json.loads(tail)
            json.dumps(result, allow_nan=False)
        except (ValueError, RecursionError):
            error = "The program returned invalid JSON."
            result = None
    details = stderr.decode(errors="replace").strip()
    if details and error:
        error = details[-2048:]
    payload = dict(ok=not error, result=result, stdout=output.decode(errors="replace"),
                   stderr=details, error=error)
    sys.stdout.write(json.dumps(payload, allow_nan=False))
    sys.stdout.flush()
    # Finish the WASI callbacks while the Python runtime still owns their buffers.
    store.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
    # This one-shot child has flushed its response and closed the store.
    # Wasmtime may still finalize output callbacks on a worker thread.
    # Avoid racing those callbacks with CPython interpreter shutdown.
    os._exit(0)
