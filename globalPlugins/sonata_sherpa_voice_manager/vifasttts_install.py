"""Verified upstream ViFastTts install using normal staging/completion handling."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile

from .model_updates import promote_model_staging


def contract():
    path = Path(__file__).resolve().parents[2] / "synthDrivers/sonata_sherpa/vifasttts_profile.py"
    spec = importlib.util.spec_from_file_location("sonata_vifasttts_contract", path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def install(item, voices, download, progress=lambda percent: None):
    data = contract()
    model_id = item["id"]
    assets = data.assets_for(model_id)
    voices = Path(voices)
    voices.mkdir(parents=True, exist_ok=True)
    destination = voices / ("catalog-" + model_id)
    staging = Path(tempfile.mkdtemp(prefix=destination.name + "-", suffix="-installing", dir=voices))
    try:
        for index, (name, (size, digest, url)) in enumerate(assets.items()):
            download(url, staging / name, digest)
            if (staging / name).stat().st_size != size:
                raise ValueError("Unexpected ViFastTts asset size: " + name)
            progress(int(90 * (index + 1) / len(assets)))
        data.verify(staging, model_id)
        (staging / "voice.json").write_text(json.dumps(data.profile(model_id), ensure_ascii=False, indent=2), encoding="utf-8")
        promote_model_staging(staging, destination)
        progress(100)
        return destination
    finally:
        if staging.exists():
            shutil.rmtree(staging)
