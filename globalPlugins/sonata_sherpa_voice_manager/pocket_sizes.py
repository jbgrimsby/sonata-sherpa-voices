"""Install all English sizes transactionally, preserving one bank library."""
import importlib.util
import json
from pathlib import Path
import shutil


def definitions(addon):
    spec = importlib.util.spec_from_file_location("sonata_pocket_size_definitions", Path(addon)/"synthDrivers/sonata_sherpa/pocket_variants.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def install_sizes(addon, staging, config, download):
    addon, staging = Path(addon), Path(staging)
    shared = definitions(addon)
    entries = {"big": {"config": "voice.json"}}
    for size, item in shared.SMALL_VARIANTS.items():
        folder = staging / "small" / size
        folder.mkdir(parents=True)
        base = "https://huggingface.co/kyutai/pocket-tts-without-voice-cloning/resolve/"
        download(f"{base}{shared.PUBLIC_REVISION}/languages/{item['bundle']}/model.safetensors", folder/"model.safetensors", item["sha256"])
        if (folder/"model.safetensors").stat().st_size != item["bytes"]:
            raise ValueError("Pocket small checkpoint size mismatch")
        download(f"{base}{shared.TOKENIZER_REVISION}/languages/{item['bundle']}/tokenizer.model", folder/"tokenizer.model", shared.TOKENIZER_SHA256)
        shutil.copy2(addon/"resources/pocket_small"/(size+".json"), folder/"config.json")
        variant = dict(config)
        variant.update(pocket_size=size, pocket_runtime="rust", pocket_bundle=item["bundle"],
                       model_dir=f"small/{size}", tokenizer=f"small/{size}/tokenizer.model",
                       quality=item["name"], name="Pocket English")
        filename = "voice-"+size+".json"
        (staging/filename).write_text(json.dumps(variant, indent=2), encoding="utf-8")
        entries[size] = {"config": filename}
    config.update(english_sizes=1, components={**config.get("components", {}), "english_sizes": 1}, pocket_size="big", variants=entries, name="Pocket English")
    return config
