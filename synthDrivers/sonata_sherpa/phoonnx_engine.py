"""Helper-side bridge for Phoonnx models with non-Sherpa frontends."""
import json
import os
import sys
from pathlib import Path

import numpy as np


class PhoonnxEngine:
    def __init__(self, config_path):
        self.root = Path(config_path).parent
        self.config = json.loads(Path(config_path).read_text(encoding="utf-8"))
        runtime = Path(__file__).resolve().parents[2] / "libs" / "phoonnx_runtime"
        if os.fspath(runtime) not in sys.path:
            sys.path.insert(0, os.fspath(runtime))
        from phoonnx.voice import TTSVoice
        from phoonnx.config import get_phonemizer
        engine_params = {}
        if self.config.get("style"):
            engine_params["style_path"] = os.fspath(self.root / self.config["style"])
        self.voice = TTSVoice.load(
            model_path=self.root / self.config["model"],
            config_path=self.root / self.config["model_config"],
            lang_code=self.config.get("language"),
            phoneme_type_str=self.config.get("phoneme_type"),
            alphabet_str=self.config.get("alphabet"),
            engine_params=engine_params or None,
            providers=["CPUExecutionProvider"],
        )
        frontend = self.config.get("stress_model") or self.config.get("dictionary")
        if frontend:
            frontend = os.fspath(self.root / frontend)
            self.voice.config.phonemizer_model = frontend
            self.voice.phonemizer = get_phonemizer(
                self.voice.config.phoneme_type,
                alphabet=self.voice.config.alphabet,
                model=frontend,
            )
        self.sample_rate = int(self.voice.config.sample_rate)

    def stream(self, text, cancel_check=None):
        # Several Unicode-fronted Phoonnx voices publish only lowercase symbols.
        # Apply this only when the catalog explicitly marks that model; doing it
        # globally would incorrectly alter frontends which preserve case.
        if self.config.get("lowercase_text"):
            text = text.lower()
        for chunk in self.voice.synthesize(text):
            if cancel_check and cancel_check():
                return
            pcm = getattr(chunk, "audio_int16_bytes", None)
            if pcm is None:
                audio = np.asarray(chunk.audio, dtype=np.float32).reshape(-1)
                pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()
            if pcm:
                yield pcm

    def close(self):
        self.voice = None
