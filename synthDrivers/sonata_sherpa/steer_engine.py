"""STEER native C in the existing helper; shared root speech processing is retained."""
import json
from pathlib import Path

import numpy as np

from _steer.steertts_c import Engine
from piper_hebrew_engine import text_chunks
from steer_profile import local_profile


class SteerEngine:
    sample_rate = 24000

    def __init__(self, config_path):
        self.native = None
        config_path = Path(config_path).resolve()
        config = json.loads(config_path.read_text(encoding="utf-8"))
        if config.get("pipeline") != "steer_native":
            raise ValueError("An explicit STEER native profile is required")
        root = (config_path.parent / config.get("model_dir", ".")).resolve()
        if not root.is_relative_to(config_path.parent):
            raise ValueError("STEER assets must remain inside their installed model folder")
        expected = local_profile(root)  # validates every pinned model/data asset once on load
        for key in ("native_voice_ids", "speakers", "default_speaker", "sample_rate", "model_revision"):
            if config.get(key) != expected[key]:
                raise ValueError("STEER profile does not match its pinned " + key)
        self.voices = {int(k): v for k, v in config["native_voice_ids"].items()}
        self.default_speaker = config["default_speaker"]
        threads = config.get("num_threads", 1)
        if type(threads) is not int or not 1 <= threads <= 4:
            raise ValueError("STEER requires an explicit worker count between one and four")
        try:
            self.native = Engine(root, threads=threads)
            if self.native.model_type != "steer-tts-edge" or set(self.native.voices) != set(self.voices.values()):
                raise ValueError("The native STEER model/voice identity does not match the profile")
        except BaseException:
            self.close()
            raise

    def stream(self, text, cancel_check=None, speaker=None):
        cancelled = cancel_check or (lambda: False)
        if cancelled() or not text.strip():
            return
        selected = self.default_speaker if speaker is None else speaker
        if selected not in self.voices:
            raise ValueError("Unknown STEER speaker ID: " + str(selected))
        for chunk in text_chunks(text, cancel_check=cancelled):
            if cancelled():
                return
            audio = self.native(chunk, voice=self.voices[selected])
            # The C call is bounded but not interruptible. Never publish its stale result.
            if cancelled():
                return
            audio = np.asarray(audio, dtype=np.float32).reshape(-1)
            if not np.isfinite(audio).all():
                raise ValueError("STEER generated nonfinite audio")
            if len(audio):
                yield (np.clip(audio, -1., 1.) * 32767).astype("<i2").tobytes()

    def close(self):
        if self.native is not None:
            self.native.close()
            self.native = None
