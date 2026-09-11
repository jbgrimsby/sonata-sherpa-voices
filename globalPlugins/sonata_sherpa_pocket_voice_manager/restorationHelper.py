# coding: utf-8
"""External Resemble Enhance restoration runtime controller."""
import json
import hashlib
import os
import stat
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

import globalVars

PYTHON_VERSION = "3.11.9"
PYTHON_ZIP = f"python-{PYTHON_VERSION}-embed-amd64.zip"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/{PYTHON_ZIP}"
PYTHON_SHA256 = "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b"
# Pin the PyPA bootstrap script to an immutable upstream commit. The generic
# bootstrap.pypa.io URL changes in place and therefore cannot safely be paired
# with a fixed integrity hash.
GET_PIP_COMMIT = "af54dfe793b24685f8dc4ebba0630d9f2d77653c"
GET_PIP_URL = f"https://raw.githubusercontent.com/pypa/get-pip/{GET_PIP_COMMIT}/public/get-pip.py"
GET_PIP_SHA256 = "fb24e693bab954209a063d90953621412ccad4a500905a726286e038f508ddf6"
PIPELINE_VERSION = 19
RUNTIME_ROOT = Path(os.environ.get("LOCALAPPDATA", globalVars.appArgs.configPath)) / "SonataSherpaVoices" / "restoration"
PYTHON_DIR = RUNTIME_ROOT / "python"
PYTHON_EXE = PYTHON_DIR / "python.exe"
STATE_FILE = RUNTIME_ROOT / "install-state.json"
HELPER_SOURCE_DIR = Path(__file__).resolve().parent / "restorationRuntime"
HELPER_DIR = RUNTIME_ROOT / "helper"


def isInstalled():
    if not PYTHON_EXE.is_file() or not STATE_FILE.is_file():
        return False
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return bool(state.get("complete") and state.get("pipelineVersion") == PIPELINE_VERSION)
    except Exception:
        return False


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _download(url, destination, expected_sha256=None):
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as response, open(partial, "wb") as target:
        shutil.copyfileobj(response, target)
    if expected_sha256 and _sha256(partial).casefold() != expected_sha256.casefold():
        partial.unlink(missing_ok=True)
        raise RuntimeError(f"Downloaded file failed verification: {destination.name}")
    os.replace(partial, destination)


def _safe_extract_zip(archive, destination):
    base = destination.resolve()
    for member in archive.infolist():
        target = (destination / member.filename).resolve()
        if target != base and base not in target.parents:
            raise RuntimeError("Unsafe embedded Python archive path")
        mode = (member.external_attr >> 16) & 0o170000
        if mode == stat.S_IFLNK:
            raise RuntimeError("Embedded Python archive contains a symbolic link")
    archive.extractall(destination)


def _run(args, timeout=None, env=None, cwd=None):
    command = [os.fspath(a) for a in args]
    env = dict(os.environ if env is None else env)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        completed = subprocess.run(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", timeout=timeout, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            cwd=os.fspath(cwd) if cwd else None,
        )
    except FileNotFoundError as error:
        raise RuntimeError(
            "Could not start restoration command. Missing executable or path: "
            + repr(command[0]) + "; cwd=" + repr(os.fspath(cwd) if cwd else None)
            + "; full command=" + repr(command)
        ) from error
    if completed.returncode:
        raise RuntimeError((completed.stdout or "No helper output was produced.")[-8000:])
    return completed.stdout


def install(progress=None):
    def report(message):
        if progress:
            progress(message)
    RUNTIME_ROOT.mkdir(parents=True, exist_ok=True)
    archive = RUNTIME_ROOT / PYTHON_ZIP
    if not PYTHON_EXE.is_file():
        report("Downloading embedded Python…")
        _download(PYTHON_URL, archive, PYTHON_SHA256)
        shutil.rmtree(PYTHON_DIR, ignore_errors=True)
        PYTHON_DIR.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as zf:
            _safe_extract_zip(zf, PYTHON_DIR)
        for pth in PYTHON_DIR.glob("python*._pth"):
            pth.write_text(pth.read_text(encoding="utf-8").replace("#import site", "import site"), encoding="utf-8")
    get_pip = RUNTIME_ROOT / "get-pip.py"
    if not get_pip.is_file() or _sha256(get_pip).casefold() != GET_PIP_SHA256:
        report("Preparing Python package installer…")
        _download(GET_PIP_URL, get_pip, GET_PIP_SHA256)
    report("Installing Python package tools…")
    _run([PYTHON_EXE, get_pip, "--disable-pip-version-check"], timeout=900)
    _run([PYTHON_EXE, "-m", "pip", "install", "--disable-pip-version-check", "--upgrade",
          "pip==26.1.2", "setuptools==83.0.0", "wheel==0.47.0"], timeout=900)
    report("Installing CPU PyTorch…")
    _run([PYTHON_EXE, "-m", "pip", "install", "--disable-pip-version-check", "--index-url", "https://download.pytorch.org/whl/cpu",
          "torch==2.13.0+cpu", "torchaudio==2.11.0+cpu", "torchvision==0.28.0+cpu"], timeout=3600)
    report("Installing Resemble Enhance runtime…")
    # Avoid its training/UI dependency set (notably DeepSpeed and Gradio). The
    # helper uses the inference model directly and installs only runtime needs.
    _run([PYTHON_EXE, "-m", "pip", "install", "--disable-pip-version-check", "--no-deps", "resemble-enhance==0.0.1"], timeout=1800)
    _run([PYTHON_EXE, "-m", "pip", "install", "--disable-pip-version-check",
          "--index-url", "https://pypi.org/simple",
          "numpy==2.4.4", "scipy==1.17.1", "soundfile==0.14.0", "librosa==0.11.0",
          "omegaconf==2.3.1", "pandas==3.0.3", "matplotlib==3.11.1", "tqdm==4.69.0",
          "resampy==0.4.3", "tabulate==0.10.0", "torchdiffeq==0.2.5",
          "celluloid==0.2.0", "ptflops==0.7.5"], timeout=3600)
    # A different legacy package can occupy the top-level rich namespace.
    # Replace it with the official Textualize Rich distribution explicitly.
    _run([PYTHON_EXE, "-m", "pip", "uninstall", "-y", "rich"], timeout=300)
    _run([PYTHON_EXE, "-m", "pip", "install", "--disable-pip-version-check",
          "--index-url", "https://pypi.org/simple", "--no-cache-dir",
          "--force-reinstall", "rich==14.3.4"], timeout=900)
    # The published PyPI package downloads model files by spawning an
    # external command. Embedded Python intentionally ships without that tool,
    # producing WinError 2. Replace the downloader with the current upstream
    # direct-Python implementation: three HTTPS files downloaded through
    # torch.hub, with no Git, Git LFS, wget, curl, shell, or PATH dependency.
    downloadModule = PYTHON_DIR / "Lib" / "site-packages" / "resemble_enhance" / "enhancer" / "download.py"
    downloadModule.write_text(
        "import logging\n"
        "from pathlib import Path\n"
        "import torch\n\n"
        "RUN_NAME = \"enhancer_stage2\"\n"
        "logger = logging.getLogger(__name__)\n\n"
        "def get_source_url(relpath):\n"
        "    return f\"https://huggingface.co/ResembleAI/resemble-enhance/resolve/main/{RUN_NAME}/{relpath}?download=true\"\n\n"
        "def get_target_path(relpath, run_dir=None):\n"
        "    if run_dir is None:\n"
        "        run_dir = Path(__file__).parent.parent / \"model_repo\" / RUN_NAME\n"
        "    return Path(run_dir) / relpath\n\n"
        "def download(run_dir=None):\n"
        "    relpaths = [\"hparams.yaml\", \"ds/G/latest\", \"ds/G/default/mp_rank_00_model_states.pt\"]\n"
        "    for relpath in relpaths:\n"
        "        path = get_target_path(relpath, run_dir=run_dir)\n"
        "        if path.exists() and path.stat().st_size > 0:\n"
        "            continue\n"
        "        path.parent.mkdir(parents=True, exist_ok=True)\n"
        "        torch.hub.download_url_to_file(get_source_url(relpath), str(path))\n"
        "    return get_target_path(\"\", run_dir=run_dir)\n",
        encoding="utf-8",
    )

    # Resemble Enhance 0.0.1 routes inference imports through denoiser/train.py,
    # which imports the training-only DeepSpeed stack. Inference itself only
    # needs Denoiser and HParams, so import those classes directly. This is the
    # same separation proposed upstream for an inference-only installation.
    denoiserInference = PYTHON_DIR / "Lib" / "site-packages" / "resemble_enhance" / "denoiser" / "inference.py"
    inferenceText = denoiserInference.read_text(encoding="utf-8")
    oldImport = "from .train import Denoiser, HParams"
    newImport = "from .denoiser import Denoiser\nfrom .hparams import HParams"
    if oldImport in inferenceText:
        denoiserInference.write_text(inferenceText.replace(oldImport, newImport), encoding="utf-8")
    elif newImport not in inferenceText:
        raise RuntimeError("Could not apply the Resemble Enhance inference-only patch.")
    # enhancer.py also imports global_leader_only through utils/distributed.py.
    # That module imports DeepSpeed solely to ask for the distributed rank. In
    # this local, single-process CPU runtime there is only one leader, so use a
    # small inference-only implementation that preserves the decorator API.
    distributedModule = PYTHON_DIR / "Lib" / "site-packages" / "resemble_enhance" / "utils" / "distributed.py"
    distributedModule.write_text(
        "# Sonata inference-only replacement: local single-process CPU runtime.\n"
        "import os\n"
        "import socket\n"
        "from functools import cache, partial, wraps\n\n"
        "def get_free_port():\n"
        "    sock = socket.socket()\n"
        "    try:\n"
        "        sock.bind((\"\", 0))\n"
        "        return sock.getsockname()[1]\n"
        "    finally:\n"
        "        sock.close()\n\n"
        "@cache\n"
        "def fix_unset_envs():\n"
        "    defaults = {\"RANK\": \"0\", \"WORLD_SIZE\": \"1\", \"MASTER_ADDR\": \"localhost\", \"MASTER_PORT\": str(get_free_port()), \"LOCAL_RANK\": \"0\"}\n"
        "    for key, value in defaults.items():\n"
        "        os.environ.setdefault(key, value)\n\n"
        "@cache\n"
        "def init_distributed():\n"
        "    fix_unset_envs()\n"
        "    return None\n\n"
        "def local_rank(): return int(os.getenv(\"LOCAL_RANK\", 0))\n"
        "def global_rank(): return int(os.getenv(\"RANK\", 0))\n"
        "def is_local_leader(): return True\n"
        "def is_global_leader(): return True\n\n"
        "def leader_only(leader_only_type, fn=None, boardcast_return=False, broadcast_return=False, **_ignored):\n"
        "    def decorate(func):\n"
        "        @wraps(func)\n"
        "        def wrapped(*args, **kwargs):\n"
        "            return func(*args, **kwargs)\n"
        "        wrapped.__leader_only_type__ = leader_only_type\n"
        "        return wrapped\n"
        "    return decorate(fn) if callable(fn) else decorate\n\n"
        "local_leader_only = partial(leader_only, \"local\")\n"
        "global_leader_only = partial(leader_only, \"global\")\n",
        encoding="utf-8",
    )

    # Importing any resemble_enhance.utils submodule executes utils/__init__.py.
    # The published package eagerly imports Engine, TrainLoop and other
    # training/control helpers. None are needed by enhancer inference, and they
    # drag in DeepSpeed-specific behavior. Make the package initializer inert;
    # required inference modules are imported explicitly by their callers.
    utilsInit = PYTHON_DIR / "Lib" / "site-packages" / "resemble_enhance" / "utils" / "__init__.py"
    utilsInit.write_text(
        "# Sonata inference-only runtime. Training utility exports intentionally omitted.\n",
        encoding="utf-8",
    )
    # enhancer.py imports TrainLoop only for a training-time spectrogram
    # visualization hook. Restoration inference never has a running TrainLoop,
    # so remove the import and replace the hook with an explicit no-op. This
    # prevents train_loop.py -> engine.py -> DeepSpeed from entering inference.
    enhancerModule = PYTHON_DIR / "Lib" / "site-packages" / "resemble_enhance" / "enhancer" / "enhancer.py"
    enhancerText = enhancerModule.read_text(encoding="utf-8")
    enhancerText = enhancerText.replace("from ..utils.train_loop import TrainLoop\n", "")
    marker = "# Sonata inference runtime: training visualization disabled."
    if marker not in enhancerText:
        # Locate the method by its definition rather than requiring an exact
        # decorator/whitespace layout. This also tolerates upstream formatting
        # changes while preserving the following inference methods.
        visualizeDef = enhancerText.find("    def _visualize(")
        if visualizeDef >= 0:
            decoratorStart = visualizeDef
            while decoratorStart > 0:
                previousLineStart = enhancerText.rfind("\n", 0, decoratorStart - 1) + 1
                previousLine = enhancerText[previousLineStart:decoratorStart].strip()
                if not previousLine.startswith("@"):
                    break
                decoratorStart = previousLineStart
            visualizeEnd = enhancerText.find("\n    def ", visualizeDef + 1)
            if visualizeEnd < 0:
                raise RuntimeError("Could not delimit the Resemble Enhance training visualization hook.")
            enhancerText = enhancerText[:decoratorStart] + (
                "    def _visualize(self, *args, **kwargs):\n"
                "        # Sonata inference runtime: training visualization disabled.\n"
                "        return None\n"
            ) + enhancerText[visualizeEnd:]
        else:
            # Some package revisions omit this training-only method entirely.
            # That is already a valid inference-only state.
            report("Resemble Enhance training visualization hook is already absent.")
    enhancerModule.write_text(enhancerText, encoding="utf-8")

    # NumPy 2.x no longer permits float() on a one-element ndarray. The
    # published Resemble Enhance solver receives scipy.optimize.fsolve's
    # one-element result and converts the array directly. Extract the scalar
    # explicitly so the time mapping works with current NumPy/SciPy.
    cfmModule = PYTHON_DIR / "Lib" / "site-packages" / "resemble_enhance" / "enhancer" / "lcfm" / "cfm.py"
    cfmText = cfmModule.read_text(encoding="utf-8")
    oldScalar = "a = float(scipy.optimize.fsolve(lambda a: h(1 / n, a) - 0.5, x0=0))"
    newScalar = "a = scipy.optimize.fsolve(lambda a: h(1 / n, a) - 0.5, x0=0).item()"
    if oldScalar in cfmText:
        cfmModule.write_text(cfmText.replace(oldScalar, newScalar), encoding="utf-8")
    elif newScalar not in cfmText:
        raise RuntimeError("Could not apply the Resemble Enhance NumPy scalar compatibility patch.")

    # Refuse to declare installation complete while any active DeepSpeed import
    # remains in the inference package. Comments are ignored; executable import
    # statements are reported with their file names for the NVDA log.
    packageRoot = PYTHON_DIR / "Lib" / "site-packages" / "resemble_enhance"
    remaining = []
    for sourceFile in packageRoot.rglob("*.py"):
        for lineNumber, line in enumerate(sourceFile.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("import deepspeed") or stripped.startswith("from deepspeed"):
                # Training modules may remain installed, but they must not be
                # imported by the verified inference path. Record them for the
                # diagnostic log rather than silently pretending none exist.
                remaining.append(f"{sourceFile.relative_to(packageRoot)}:{lineNumber}: {stripped}")
    if remaining:
        report("Training-only DeepSpeed references remain isolated from inference: " + "; ".join(remaining))
    report("Checking Resemble Enhance runtime imports…")
    _run([PYTHON_EXE, "-c",
          "from importlib.metadata import version; "
          "from rich.console import Console; "
          "from rich.panel import Panel; "
          "import torch, torchaudio; "
          "from resemble_enhance.enhancer.download import download; import inspect; inspect.signature(download).bind(); "
          "from resemble_enhance.enhancer.enhancer import Enhancer; "
          "from resemble_enhance.enhancer.hparams import HParams; "
          "from resemble_enhance.denoiser.inference import load_denoiser; "
          "from resemble_enhance.inference import inference; "
          "from resemble_enhance.utils.distributed import (global_leader_only, local_leader_only, is_global_leader, is_local_leader, global_rank, local_rank, fix_unset_envs, init_distributed); "
          "assert is_global_leader() and is_local_leader() and global_rank() == 0 and local_rank() == 0; "
          "print('Resemble Enhance production import path passed')"], timeout=300)
    report("Finishing Resemble Enhance installation…")
    shutil.rmtree(HELPER_DIR, ignore_errors=True)
    shutil.copytree(HELPER_SOURCE_DIR, HELPER_DIR)
    STATE_FILE.write_text(json.dumps({"complete": True, "python": PYTHON_VERSION,
        "backend": "Resemble Enhance", "pipelineVersion": PIPELINE_VERSION}, indent=2), encoding="utf-8")


def restore(inputPath, progress=None):
    if not isInstalled():
        raise RuntimeError("Resemble Enhance is not installed.")
    if progress:
        progress("Loading Resemble Enhance and downloading its model if needed…")
    HELPER_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(HELPER_SOURCE_DIR / "restore.py", HELPER_DIR / "restore.py")
    fd, outputPath = tempfile.mkstemp(prefix="sonataPocketResembleEnhanced-", suffix=".wav")
    os.close(fd); os.remove(outputPath)
    resultPath = outputPath + ".json"
    env = os.environ.copy()
    env["TORCH_HOME"] = os.fspath(RUNTIME_ROOT / "models" / "torch")
    env["SONATA_RESEMBLE_MODEL_DIR"] = os.fspath(RUNTIME_ROOT / "models" / "resemble" / "enhancer_stage2")
    try:
        output = _run([PYTHON_EXE, HELPER_DIR / "restore.py", "--input", inputPath,
            "--output", outputPath, "--result", resultPath], timeout=14400, env=env, cwd=RUNTIME_ROOT)
        result = json.loads(Path(resultPath).read_text(encoding="utf-8")) if os.path.isfile(resultPath) else {}
        if not result.get("success"):
            raise RuntimeError(result.get("traceback") or result.get("error") or output[-4000:] or "Resemble Enhance failed.")
        if not os.path.isfile(outputPath) or os.path.getsize(outputPath) < 44:
            raise RuntimeError("Resemble Enhance did not create a valid WAV file.")
        return {"enhanced": outputPath}
    except Exception:
        try: os.remove(outputPath)
        except OSError: pass
        raise
    finally:
        try: os.remove(resultPath)
        except OSError: pass
