"""Offline import of a user-downloaded STEER folder; never fetch/accept terms."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile

from .model_updates import promote_model_staging


def profile_contract():
    path = Path(__file__).resolve().parents[2] / "synthDrivers/sonata_sherpa/steer_profile.py"
    spec = importlib.util.spec_from_file_location("sonata_steer_import_profile", path)
    profile = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(profile)
    return profile


def install(item, source, voices_root, progress=None):
    profile = profile_contract()
    if item.get("id") != profile.MODEL_ID or item.get("model_revision") != profile.MODEL_REVISION:
        raise ValueError("Unsupported STEER catalog identity or revision")
    source = Path(source).resolve()
    voices_root = Path(voices_root).resolve()
    destination = voices_root / profile.MODEL_ID
    resolved_destination = destination.resolve()
    if (source == resolved_destination or source.is_relative_to(resolved_destination)
            or resolved_destination.is_relative_to(source)):
        raise ValueError("Select a separate downloaded STEER folder, not an installed model")
    if resolved_destination.parent != voices_root or destination.is_symlink():
        raise ValueError("STEER installation destination must remain inside the model folder")
    profile.verify_assets(source)
    voices_root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=profile.MODEL_ID + "-", suffix="-installing", dir=voices_root))
    try:
        names = list(dict.fromkeys([*profile.ASSETS, *(a['path'] for a in item.get('files', []))]))
        for index, name in enumerate(names):
            if not (source/name).resolve().is_relative_to(source):
                raise ValueError('STEER model path escapes source')
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, target)
            if progress:
                progress(int(90 * (index + 1) / len(names)))
        data = profile.catalog_profile(staging)  # Rehash the copied files too.
        (staging / "voice.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        promote_model_staging(staging, destination)
    finally:
        # Only this call's fresh, resolved staging directory is ours to clean.
        if staging.exists():
            shutil.rmtree(staging)
    if progress:
        progress(100)
    return destination
