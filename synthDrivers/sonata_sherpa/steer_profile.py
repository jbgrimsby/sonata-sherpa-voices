"""Pinned STEER profile and manual-download catalog contract; no network code."""
import hashlib
import json
from pathlib import Path

MODEL_ID = "steertts-edge-local"
MODEL_NAME = "STEER Edge English"
MODEL_REVISION = "d5d222b382a405d3f3b38cd302c870b3f4772f47"
MODEL_URL = "https://huggingface.co/WhissleAI/steer-tts-edge"
MODEL_LICENSE = "CC BY-NC 4.0; noncommercial model; MIT runtime"
MODEL_SOURCE = "WhissleAI SteerTTS Edge; native C runtime adapted for Sonata Sherpa Voices"
ASSETS = {
    "acoustic.safetensors": (6645054, "4334b177e943e740ebf91b773881862b2d3f925432d5e2187a222777e51366d4"),
    "vocoder.safetensors": (3862640, "9df4ed83ff1003fcdd650b64b45ee66e59e999add6af90c9f58a77645f4bafe2"),
    "voices.safetensors": (30544, "a6f22f5b552d85c127664d2a3bc2ef463151f208342de44245c1308fad416978"),
    "config.json": (1170, "2f80669c353aebb15ecdf170c6f8c18b92608c92ae9bfb776ade2dc39c4da44b"),
    "voices.json": (19720, "cf143e0133edec5207f9d2e700b3ee88b501c7040919b3c002796da096360713"),
    "native/front/gru.bin": (741772, "0cd8b8c3baf1a5000680190e8db4d1a2d3e092377182c41876b106a85a52aa49"),
    "native/front/lexicon.bin": (1709144, "7a493737376cfc027622cc611380762ed544a11d83eaf222924b54ffbc742d6a"),
    "native/front/oov.bin": (27885, "3165504f8c154690b2ade69e7ff26489a95cfa7449809d826c6411b83051b317"),
    "native/front/unicode.bin": (10166, "11ebc8a63194e71576e7cf199d81b2d12474bbdf8c62a07b31c79cd4f6a0e48b"),
    "native/front/SYMBOLS.txt": (637, "3f49524bdab6adf98e51c1021d754f6e4198c853b18a982bf854a3e0bd918c31"),
    "native/front/hetero.tsv": (69007, "16ee9cd00f5c9de4fbe7d561c71f338d397f40b5973fe6116ffa16b23bcbcdc9"),
    "LICENSE.md": (1978, "189cf21d8695041d5cdb5244a24ea2d2f399c6969dbe0c617a35fd9807c13fbc"),
    "NOTICE": (1941, "59523da6121790db8427d092af09b2761ad4d00b78be8e3aadb869277aeec6b4"),
}


def verify_assets(root):
    root = Path(root).resolve()
    for name, (size, digest) in ASSETS.items():
        asset = (root / name).resolve()
        if not asset.is_relative_to(root) or not asset.is_file() or asset.stat().st_size != size:
            raise ValueError("STEER model asset is missing, misplaced or has wrong size: " + name)
        with asset.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError("STEER model asset checksum mismatch: " + name)
    return root


def local_profile(root):
    """The sole local provisioning contract, used by live and isolated testing."""
    root = verify_assets(root)
    voices = json.loads((root / "voices.json").read_text(encoding="utf-8"))["voices"]
    ids = {str(i): voice["name"] for i, voice in enumerate(voices)}
    labels = {str(i): "Voice " + voice["name"].removeprefix("voice_") + " - "
              + voice["gender"].title() + ", " + voice["pitch_register"] + " pitch, " + voice["pace"]
              for i, voice in enumerate(voices)}
    default = next(int(i) for i, name in ids.items() if name == "voice_1688")
    return {"id": MODEL_ID, "name": "STEER English (local test)", "engine": "phoonnx",
            "pipeline": "steer_native", "language": "en_US", "languages": ["en_US"],
            "quality": "Edge native C", "model_dir": ".", "sample_rate": 24000,
            "model_revision": MODEL_REVISION,
            "num_threads": 1, "speakers": labels, "native_voice_ids": ids,
            "default_speaker": default, "license": MODEL_LICENSE,
            "description": "Local STEER English test, 200 fixed voices. No public download is offered."}


def catalog_entry():
    return {"id": MODEL_ID, "name": MODEL_NAME, "language": "English (United States)",
            "lang": "en-us", "engine": "STEER", "quality": "Edge native C, 200 fixed voices",
            "speakers": 200, "steer_manual": True, "model_revision": MODEL_REVISION,
            "required_files": {name: size for name, (size, digest) in ASSETS.items()},
            "url": MODEL_URL, "manual_download_url": MODEL_URL + "/tree/" + MODEL_REVISION,
            "source": MODEL_SOURCE,
            "license": MODEL_LICENSE + "; gated download and personal terms acceptance required"}


def catalog_profile(root):
    data = local_profile(root)
    data.update(name=MODEL_NAME, catalog_id=MODEL_ID, catalog_engine="STEER",
                display_language="English (United States)", source=MODEL_SOURCE,
                description="200 fixed English voices under the original noncommercial model terms; no cloning.")
    return data
