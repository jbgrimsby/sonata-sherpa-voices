# coding: utf-8
"""Transactional, Torch-free external Resemble restoration controller."""
import contextlib
import hashlib
import json
import os
from pathlib import Path

# Load the one pure download module without importing a synthesizer or UI package.
import importlib.util as _https_importlib
import sys as _https_sys
_https_path = Path(__file__).resolve().parents[2] / "libs/sonata_https.py"
network = _https_sys.modules.get("_sonata_https")
if network is None:
    _https_spec = _https_importlib.spec_from_file_location("_sonata_https", _https_path)
    network = _https_importlib.module_from_spec(_https_spec)
    _https_sys.modules[_https_spec.name] = network
    _https_spec.loader.exec_module(network)
elif Path(network.__file__).resolve() != _https_path.resolve():
    raise ImportError("A different Sonata download module is loaded; restart required")
import shutil
import stat
import subprocess
import tempfile
import urllib.request
import uuid
import zipfile
import globalVars

PIPELINE_VERSION = 20
ADDON_ROOT = Path(__file__).resolve().parents[2]
PYTHON_EXE = ADDON_ROOT / "speechRuntime" / "python.exe"
RUNTIME_ROOT = Path(os.environ.get("LOCALAPPDATA", globalVars.appArgs.configPath)) / "SonataSherpaVoices" / "restoration"
STATE_FILE = RUNTIME_ROOT / "onnx-install-state.json"
HELPER_SOURCE_DIR = Path(__file__).resolve().parent / "restorationRuntime"


def _assets():
    return json.loads((HELPER_SOURCE_DIR / "assets.json").read_text(encoding="utf-8"))


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _generation(state):
    name = state["generation"]
    if not isinstance(name, str) or not name.startswith("onnx-") or Path(name).name != name or ":" in name or "\\" in name or "/" in name:
        raise ValueError("Invalid restoration generation")
    target = RUNTIME_ROOT / name
    if target.is_symlink() or target.resolve().parent != RUNTIME_ROOT.resolve() or getattr(target, "is_junction", lambda: False)():
        raise ValueError("Restoration generation escapes its managed directory")
    return target


def _state():
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        assets = _assets()
        if not (state.get("complete") and state.get("pipelineVersion") == PIPELINE_VERSION and state.get("bundle") == assets["bundle"] and PYTHON_EXE.is_file()):
            return None
        folder = _generation(state)
        if not (folder / "deps" / "scipy" / "__init__.py").is_file() or not (folder / "deps" / "numpy" / "__init__.py").is_file():
            return None
        for item in assets["models"]:
            file = folder / "models" / item["file"]
            if file.is_symlink() or file.stat().st_size != item["bytes"]:
                return None
        return state
    except (OSError, ValueError, KeyError, TypeError):
        return None


def isInstalled():
    return _state() is not None


def _run(args, timeout=None, env=None, cwd=None):
    environment = dict(os.environ if env is None else env)
    environment.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2")
    completed = subprocess.run([os.fspath(a) for a in args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, errors="replace", timeout=timeout, env=environment,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), cwd=cwd)
    if completed.returncode:
        raise RuntimeError((completed.stdout or "Restoration worker failed.")[-8000:])
    return completed.stdout


def _download(urls, destination, expected_sha256, expected_bytes):
    """Join split assets directly; verify before making the final file usable."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".part")
    try:
        total = 0
        digest = hashlib.sha256()
        with partial.open("wb") as target:
            for url in urls:
                if not url.startswith("https://"):
                    raise ValueError("Restoration downloads require HTTPS")
                request = urllib.request.Request(url, headers={"User-Agent": "SonataSherpaVoices"})
                with network.urlopen(request, timeout=120) as response:
                    if not response.geturl().startswith("https://"):
                        raise ValueError("Insecure restoration redirect")
                    while block := response.read(1024 * 1024):
                        total += len(block)
                        if total > expected_bytes:
                            raise ValueError("Restoration download is larger than expected")
                        digest.update(block)
                        target.write(block)
        if total != expected_bytes or digest.hexdigest() != expected_sha256:
            raise ValueError("Restoration download failed size/SHA-256 verification: " + destination.name)
        os.replace(partial, destination)
    finally:
        partial.unlink(missing_ok=True)


def _safe_extract_zip(archive, destination):
    base = destination.resolve()
    seen = set()
    total = 0
    for member in archive.infolist():
        name = member.filename.replace("\\", "/")
        target = (destination / name).resolve()
        total += member.file_size
        mode = (member.external_attr >> 16) & 0o170000
        if (name.startswith("/") or ":" in name or ".." in Path(name).parts or target == base or base not in target.parents
                or mode == stat.S_IFLNK or name.casefold() in seen or total > 1024 ** 3):
            raise ValueError("Unsafe restoration dependency archive")
        seen.add(name.casefold())
    archive.extractall(destination)


def _worker(folder, *args, timeout=14400):
    return _run([PYTHON_EXE, "-I", "-B", HELPER_SOURCE_DIR / "restore.py", "--addon", ADDON_ROOT,
                 "--runtime", folder, *args], timeout=timeout, cwd=RUNTIME_ROOT)


@contextlib.contextmanager
def _install_lock():
    import msvcrt
    RUNTIME_ROOT.mkdir(parents=True, exist_ok=True)
    with (RUNTIME_ROOT / "onnx-install.lock").open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise RuntimeError("Another restoration installation is in progress.") from error
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def install(progress=None):
    report = progress or (lambda message: None)
    with _install_lock():
        if isInstalled():
            return
        assets = _assets()
        required = sum(item["bytes"] for item in assets["models"]) + 800 * 1024 ** 2
        if shutil.disk_usage(RUNTIME_ROOT).free < required * 1.25:
            raise RuntimeError("Not enough free disk space to safely install AI restoration.")
        folder = RUNTIME_ROOT / ("onnx-" + uuid.uuid4().hex[:12])
        folder.mkdir()
        committed = False
        try:
            report("Downloading checked AI restoration components…")
            deps = folder / "deps"
            deps.mkdir()
            for item in assets["wheels"]:
                wheel = folder / item["file"]
                _download([item["url"]], wheel, item["sha256"], item["bytes"])
                with zipfile.ZipFile(wheel) as archive:
                    _safe_extract_zip(archive, deps)
                wheel.unlink()
            for item in assets["models"]:
                report("Downloading AI restoration model: " + item["file"])
                _download(item["urls"], folder / "models" / item["file"], item["sha256"], item["bytes"])
            report("Verifying the ONNX restoration runtime…")
            _worker(folder, "--probe", timeout=900)
            state = {"complete": True, "pipelineVersion": PIPELINE_VERSION, "backend": "Resemble Enhance ONNX CPU",
                     "bundle": assets["bundle"], "generation": folder.name, "pendingLegacyRetirement": True}
            if STATE_FILE.is_file():
                try:
                    previous = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                    if previous.get("backend") == "Resemble Enhance ONNX CPU":
                        state["previousGeneration"] = _generation(previous).name
                except (OSError, ValueError, KeyError, TypeError):
                    pass  # A damaged completion marker must be repairable.
            partial = STATE_FILE.with_suffix(".json.part")
            partial.write_text(json.dumps(state, indent=2), encoding="utf-8")
            os.replace(partial, STATE_FILE)
            committed = True
        finally:
            if not committed and _generation({"generation": folder.name}) == folder:
                shutil.rmtree(folder)


def _retire_legacy(state):
    """Remove only the known legacy managed stack, after real restoration success."""
    if not state.get("pendingLegacyRetirement"):
        return
    legacy_state = RUNTIME_ROOT / "install-state.json"
    if legacy_state.exists():
        old = json.loads(legacy_state.read_text(encoding="utf-8"))
        if old.get("backend") != "Resemble Enhance" or not isinstance(old.get("pipelineVersion"), int) or not 1 <= old["pipelineVersion"] <= 19:
            return
        targets = [RUNTIME_ROOT / "python", RUNTIME_ROOT / "helper", RUNTIME_ROOT / "models" / "resemble", RUNTIME_ROOT / "models" / "torch"]
        for target in targets:
            if target.exists() and (target.resolve() != target.absolute() or target.is_symlink() or getattr(target, "is_junction", lambda: False)()):
                return
        for target in targets:
            if target.is_dir():
                shutil.rmtree(target)
        for name in ["python-3.11.9-embed-amd64.zip", "get-pip.py", "install-state.json"]:
            file = RUNTIME_ROOT / name
            if file.is_file() and not file.is_symlink():
                file.unlink()
    previous = state.get("previousGeneration")
    if previous and previous != state["generation"]:
        old_folder = _generation({"generation": previous})
        if old_folder.is_dir():
            shutil.rmtree(old_folder)
        state.pop("previousGeneration", None)
    state["pendingLegacyRetirement"] = False
    temporary = STATE_FILE.with_suffix(".json.part")
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(temporary, STATE_FILE)


def restore(inputPath, progress=None):
    state = _state()
    if state is None:
        raise RuntimeError("AI restoration must be installed or upgraded before use.")
    folder = _generation(state)
    if progress:
        progress("Restoring recording with Resemble Enhance ONNX…")
    fd, output = tempfile.mkstemp(prefix="sonataPocketResembleEnhanced-", suffix=".wav")
    os.close(fd)
    Path(output).unlink()
    result_path = Path(output + ".json")
    try:
        _worker(folder, "--input", inputPath, "--output", output, "--result", result_path)
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if not result.get("success") or not Path(output).is_file() or Path(output).stat().st_size < 44:
            raise RuntimeError(result.get("error") or "AI restoration did not produce a valid WAV file.")
        try:
            _retire_legacy(state)
        except (OSError, ValueError):
            from logHandler import log
            log.warning("ONNX restoration succeeded; legacy retirement remains pending", exc_info=True)
        return {"enhanced": output}
    except Exception:
        Path(output).unlink(missing_ok=True)
        raise
    finally:
        result_path.unlink(missing_ok=True)
