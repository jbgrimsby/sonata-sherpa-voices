"""Install all English sizes transactionally, preserving one bank library."""
import importlib.util
import json
from pathlib import Path
import shutil


def fastdec(addon):
    spec = importlib.util.spec_from_file_location('sonata_manager_fastdec', Path(addon)/'libs/sonata_pocket_fastdec.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def definitions(addon):
    spec = importlib.util.spec_from_file_location("sonata_pocket_size_definitions", Path(addon)/"synthDrivers/sonata_sherpa/pocket_variants.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def install_sizes(addon, staging, config, download, standard=None, reuse_roots=()):
    addon, staging = Path(addon), Path(staging)
    shared = definitions(addon)
    decoder = fastdec(addon)
    entries = {"big": {"config": "voice.json"}}
    if standard:
        folder = staging / "standard-onnx"
        folder.mkdir(parents=True)
        for name, asset in standard["files"].items():
            if not decoder.reuse_file(reuse_roots, 'standard-onnx/'+name, folder/name, asset['sha256'], asset['bytes']):
                download(standard["repo_url"] + "/" + name, folder/name, asset["sha256"])
            if (folder/name).stat().st_size != asset["bytes"]:
                raise ValueError("Pocket Big standard asset size mismatch: " + name)
        variant = dict(config)
        variant.update(pocket_size="big-standard", pocket_runtime="cpp",
                       model_dir="standard-onnx", tokenizer="standard-onnx/tokenizer.model",
                       quality="Big standard INT8", source=standard["source"],
                       model_revision=standard["revision"], license=config.get("license", standard["license"]))
        (staging/"voice-big-standard.json").write_text(json.dumps(variant, indent=2), encoding="utf-8")
        # The original 'big' key remains Fast to preserve all existing profile
        # and per-variant bank choices. Only the new standard has a new identity.
        entries = {"big-standard": {"config": "voice-big-standard.json"}, **entries}
    for size, item in shared.SMALL_VARIANTS.items():
        folder = staging / "small" / size
        folder.mkdir(parents=True)
        base = "https://huggingface.co/kyutai/pocket-tts-without-voice-cloning/resolve/"
        if not decoder.reuse_file(reuse_roots, 'small/'+size+'/model.safetensors', folder/'model.safetensors', item['sha256'], item['bytes']):
            download(f"{base}{shared.PUBLIC_REVISION}/languages/{item['bundle']}/model.safetensors", folder/"model.safetensors", item["sha256"])
        if (folder/"model.safetensors").stat().st_size != item["bytes"]:
            raise ValueError("Pocket small checkpoint size mismatch")
        if not decoder.reuse_file(reuse_roots, 'small/'+size+'/tokenizer.model', folder/'tokenizer.model', shared.TOKENIZER_SHA256):
            download(f"{base}{shared.TOKENIZER_REVISION}/languages/{item['bundle']}/tokenizer.model", folder/"tokenizer.model", shared.TOKENIZER_SHA256)
        shutil.copy2(addon/"resources/pocket_small"/(size+".json"), folder/"config.json")
        variant = dict(config)
        variant.update(pocket_size=size, pocket_runtime="rust", pocket_bundle=item["bundle"],
                       model_dir=f"small/{size}", tokenizer=f"small/{size}/tokenizer.model",
                       quality=item["name"], name="Pocket English")
        filename = "voice-"+size+".json"
        (staging/filename).write_text(json.dumps(variant, indent=2), encoding="utf-8")
        entries[size] = {"config": filename}
    version = 3 if standard else 1
    config.update(english_sizes=version, components={**config.get("components", {}), "english_sizes": version}, pocket_size="big", variants=entries, name="Pocket English")
    return decoder.finish_new_install(addon, staging, config)
