"""Runs Python inside WebAssembly: no network, no other programs, no writing files.

Only a temporary folder holding the files under test is visible, read-only.
"""
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

WASM = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent / ".venv")) / "sandbox" / "python.wasm"
SECONDS = 10
MEMORY = 256 * 1024 * 1024
OUTPUT = 4000
_lock = threading.Lock()  # one run at a time, so the timer only stops its own run
_runtime = None


def _load():
    global _runtime
    if _runtime is None:
        import wasmtime
        config = wasmtime.Config()
        config.epoch_interruption = True
        engine = wasmtime.Engine(config)
        _runtime = wasmtime, engine, wasmtime.Module.from_file(engine, str(WASM))
    return _runtime


def run(code: str, files: dict[str, str] | None = None) -> str:
    if not WASM.exists():
        return "Could not run: the Python sandbox is missing. Reinstall Eshu."
    output = bytearray()

    def capture(data):
        output.extend(data[:max(0, OUTPUT - len(output))])
        return len(data)

    with _lock, tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name, text in (files or {}).items():
            target = (work / name).resolve()
            if not target.is_relative_to(work.resolve()):
                target = work / os.path.basename(name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        if files:  # code checks need pyflakes inside the sandbox
            import pyflakes
            shutil.copytree(Path(pyflakes.__file__).parent, work / "pyflakes",
                            ignore=shutil.ignore_patterns("__pycache__", "test"))
        wasmtime, engine, module = _load()
        wasi = wasmtime.WasiConfig()
        wasi.argv = ["python", "-B", "-c", code]
        wasi.stdout_custom = wasi.stderr_custom = capture
        wasi.preopen_dir(str(work), "/work", False)
        store = wasmtime.Store(engine)
        store.set_wasi(wasi)
        store.set_limits(memory_size=MEMORY)
        store.set_epoch_deadline(1)
        linker = wasmtime.Linker(engine)
        linker.define_wasi()
        note = ""
        timer = threading.Timer(SECONDS, engine.increment_epoch)
        try:
            timer.start()
            linker.instantiate(store, module).exports(store)["_start"](store)
        except wasmtime.ExitTrap:
            pass
        except (wasmtime.Trap, wasmtime.WasmtimeError):
            note = ("\n[stopped after 10 seconds]" if not timer.is_alive()
                    else "\n[stopped: the code exceeded the sandbox limits]")
        finally:
            timer.cancel()
            timer.join()
    return output.decode(errors="replace") + note
