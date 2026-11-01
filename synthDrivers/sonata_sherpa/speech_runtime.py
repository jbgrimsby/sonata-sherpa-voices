"""Private helper CRT verification. This module must remain stdlib-only.

The NVDA process checks files only; native libraries are loaded exclusively in
the isolated helper. No change is made to the system-wide DLL search path.
"""
import hashlib
import json
import os
from pathlib import Path

NAMES = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_1.dll")
_handles = []
_directories = []
runtime_info = None


def verify(runtime):
    runtime = Path(runtime).resolve()
    try:
        manifest = json.loads((runtime / "MSVC-RUNTIME.json").read_text(encoding="utf-8"))
        if (manifest["schema"] != 1 or manifest["architecture"] != "x64"
                or set(manifest["files"]) != set(NAMES)):
            raise ValueError("Invalid runtime manifest")
        for name in NAMES:
            path = runtime / name
            expected = manifest["files"][name]
            try:
                if path.stat().st_size != expected["bytes"]:
                    raise ValueError("Incorrect file size")
                with path.open("rb") as stream:
                    actual = hashlib.file_digest(stream, "sha256").hexdigest()
                if actual != expected["sha256"]:
                    raise ValueError("Incorrect checksum")
            except (OSError, ValueError) as error:
                raise RuntimeError("Sonata's private runtime file is missing or damaged: "
                                   + name + ". Reinstall the add-on.") from error
    except RuntimeError:
        raise
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise RuntimeError("Sonata's private runtime manifest is missing or damaged. "
                           "Reinstall the add-on.") from error
    return manifest


def initialize(runtime):
    """Preload signed, hash-pinned CRTs and prove the loaded module identities."""
    global runtime_info
    runtime = Path(runtime).resolve()
    manifest = verify(runtime)
    import ctypes
    from ctypes import wintypes
    _directories.append(os.add_dll_directory(os.fspath(runtime)))
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetModuleFileNameW.argtypes = (wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD)
    kernel.GetModuleFileNameW.restype = wintypes.DWORD
    paths = {}
    for name in NAMES:
        expected = runtime / name
        module = ctypes.WinDLL(os.fspath(expected))
        _handles.append(module)
        buffer = ctypes.create_unicode_buffer(32768)
        length = kernel.GetModuleFileNameW(module._handle, buffer, len(buffer))
        if not length or length >= len(buffer):
            raise ctypes.WinError(ctypes.get_last_error())
        actual = Path(buffer.value).resolve()
        if os.path.normcase(str(actual)) != os.path.normcase(str(expected)):
            raise RuntimeError("Sonata loaded the wrong private runtime library: " + name)
        paths[name] = str(actual)
    runtime_info = dict(version=manifest["version"], architecture="x64", private=True,
                        paths=paths, files=manifest["files"])
    return runtime_info
