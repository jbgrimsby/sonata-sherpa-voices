"""Pure, pinned ViFastTts catalog/install/runtime contract; no model imports."""
import hashlib
from pathlib import Path

MODEL_ID = "vifasttts-ngochuyen-small-vi"
MODEL_REVISION = "vifasttts-8148ae3c-front-c146d7b-v1"
BASE = "https://huggingface.co/dvchd/vifasttts-ngochuyen-small/resolve/8148ae3c2108df87184015f7579675dfd088cb24"
ASSETS = {
    "acoustic.onnx": (31626536, "df61599a15984dccbf61c37d616258d22fc1af79abc681926e74142de7a376a3", BASE + "/onnx/acoustic.onnx"),
    "vocoder.onnx": (54158691, "b3eb09cf5c3baac334b1c0bbea070d02e33e55572e3755865b986cd05cf6b03f", BASE + "/onnx/vocoder.onnx"),
    "MODEL-LICENSE.md": (2261, "01de6cea709500813315fedf296410ae110f7f9eafc92701fc3d9f5a1c9eb678", BASE + "/LICENSE.md"),
    "MODEL-CARD.md": (4515, "0270b6bacc9a528a80384d409283821a8382ca5b55894b2b3ff19095969fc393", BASE + "/README.md"),
}
BASE_MODEL_ID = "vifasttts-ngochuyen-base-vi"
BASE_MODEL_REVISION = "vifasttts-caccf1df-front-c146d7b-v1"
BASE_REPO = "https://huggingface.co/dvchd/vifasttts-ngochuyen-base/resolve/caccf1dfe9b277ba8600153ea233dc5b0b029490"
BASE_ASSETS = {
    "acoustic.onnx": (73058606, "efdd4d8c9344b68af40d1791a55dbe8e32d871bb1cb49bc912cde1f7afa60abe", BASE_REPO + "/onnx/acoustic.onnx"),
    "vocoder.onnx": (54158691, "b3eb09cf5c3baac334b1c0bbea070d02e33e55572e3755865b986cd05cf6b03f", BASE_REPO + "/onnx/vocoder.onnx"),
    "MODEL-LICENSE.md": (2261, "01de6cea709500813315fedf296410ae110f7f9eafc92701fc3d9f5a1c9eb678", BASE_REPO + "/LICENSE.md"),
    "MODEL-CARD.md": (3084, "9c584ca838340cf1bd8c8ea2bf33da8193a4f7fcd44ee928a8b58933c9fe5ec3", BASE_REPO + "/README.md"),
}
TERMS = (
    "Acoustic model: CC BY-NC 4.0; noncommercial use only. Attribution: dvchd/ViFastTts; "
    "training dataset pnnbao-ump/ngochuyen_voice; voice Ngọc Huyền. "
    "The author's additional notice labels this a research release: do not use as a "
    "production system, for customers, or for unreviewed broadcasts. Commercial use "
    "requires separate dataset/voice rights. No impersonation, fraud, harassment, "
    "political or harmful use. Installation does not grant rights beyond the upstream "
    "terms. Read the complete downloaded MODEL-LICENSE.md and MODEL-CARD.md. "
    "Vocos pretrained vocoder: MIT. Frontend/DSP code: MIT. No speaker endorsement implied."
)


def assets_for(model_id=MODEL_ID):
    if model_id == MODEL_ID:
        return ASSETS
    if model_id == BASE_MODEL_ID:
        return BASE_ASSETS
    raise ValueError("Unsupported ViFastTts catalog identity")


def profile(model_id=MODEL_ID):
    assets_for(model_id)
    is_base = model_id == BASE_MODEL_ID
    return {"id": model_id, "catalog_id": model_id, "catalog_engine": "ViFastTts",
            "engine": "phoonnx", "pipeline": "vifasttts_onnx", "model": "acoustic.onnx",
            "name": "ViFastTts Ngọc Huyền BASE" if is_base else "ViFastTts Ngọc Huyền", "language": "vi_VN", "languages": ["vi_VN"],
            "display_language": "Vietnamese (Vietnam)", "quality": "BASE FP32" if is_base else "Small FP32",
            "sample_rate": 24000, "speakers": {"0": "Ngọc Huyền"}, "default_speaker": 0,
            "model_revision": BASE_MODEL_REVISION if is_base else MODEL_REVISION, "components": {"vifasttts_onnx": 1},
            "license": TERMS, "source": "ViFastTts by dvchd and contributors; Ngọc Huyền dataset by pnnbao-ump; Vocos by charactr/gemelo-ai"}


def catalog_entry(model_id=MODEL_ID):
    data = profile(model_id)
    assets = assets_for(model_id)
    data.update(engine="ViFastTts", language="Vietnamese (Vietnam)", lang="vi-vn",
                speakers=1, speaker_names=["Ngọc Huyền"], vifasttts_native=True,
                url="https://huggingface.co/dvchd/vifasttts-ngochuyen-base" if model_id == BASE_MODEL_ID else "https://huggingface.co/dvchd/vifasttts-ngochuyen-small",
                required_components={"vifasttts_onnx": 1},
                required_files={name: size for name, (size, _, _) in assets.items()},
                download_size=sum(size for size, _, _ in assets.values()))
    return data


def verify(root, model_id=MODEL_ID):
    root = Path(root).resolve()
    for name, (size, expected, _) in assets_for(model_id).items():
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size != size:
            raise ValueError("Missing or invalid ViFastTts asset: " + name)
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("ViFastTts asset checksum mismatch: " + name)
