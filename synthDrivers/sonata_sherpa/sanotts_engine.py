"""Small NumPy-only sanoTTS voice host for Sonata's helper process."""

import json
from pathlib import Path

import numpy as np
from sanotts import Synthesizer


class SanoTTSEngine:
    def __init__(self, config_path):
        config_path = Path(config_path)
        config = json.loads(config_path.read_text(encoding="utf-8"))
        voice_dir = (config_path.parent / config.get("voice_dir", ".")).resolve()
        self._synth = Synthesizer(
            voice=str(config.get("sano_voice") or config.get("id") or voice_dir.name),
            voice_dir=voice_dir,
            piperlite_g2p="lexicon",
        )
        self.sample_rate = int(self._synth.sample_rate)

    def generate(self, text, volume=100):
        result = self._synth.synthesize(str(text))
        gain = max(0.0, min(2.0, float(volume) / 100.0))
        audio = np.asarray(result.audio, dtype=np.float32) * gain
        return (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()

    def close(self):
        self._synth = None
