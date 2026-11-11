"""SupraTTS 1.0 through the existing helper: fixed English voice, no Torch."""
import hashlib
import json
from pathlib import Path

import numpy as np

from _supra.bounded import BoundedSupra
from piper_hebrew_engine import text_chunks

DATA_HASHES = {
    'oov_bart_en_us.npz': 'f14370fca67996500724d2ecfb73c5ef170ff3bbc5814d613943f75730270ff2',
    # Shared sanoTTS dictionary includes the reviewed upstream "lived" entry.
    'us_gold.json': 'd36a8527899db66d8b76cd6e15d539c3bc132a20aa19ccb8684f843d80adf75d',
    'us_silver.json': 'a7d8629ff02614cd37837f44c41f0085f55bed4f0eb2c169964f0077bb102d6b',
}


class SupraEngine:
    sample_rate = 24000

    def __init__(self, config_path):
        self.runtime = None
        path = Path(config_path).resolve()
        config = json.loads(path.read_text(encoding='utf-8'))
        if config.get('pipeline') != 'supra_onnx':
            raise ValueError('Supra requires its explicit pipeline')
        data = Path(__file__).resolve().parents[2]/'libs'/'sanotts'/'g2p_data'
        for name, expected in DATA_HASHES.items():
            with (data/name).open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                    raise ValueError('Supra pronunciation data checksum mismatch: '+name)
        self.runtime = BoundedSupra(path.parent, config, data)

    def stream(self, text, cancel_check=None, speaker=None):
        if speaker is not None and int(speaker) != 0:
            raise ValueError('Supra has one fixed voice')
        cancelled = cancel_check or (lambda: False)
        for audio in self.runtime.stream(text, chunker=lambda value: text_chunks(value, cancel_check=cancelled), cancel_check=cancelled):
            if cancelled():
                return
            # Same RMS target as native Supra, applied per bounded acoustic block.
            # No gain carried between requests or modification of global volume.
            audio = self.runtime.normalize(audio)
            if not np.isfinite(audio).all():
                raise ValueError('Supra returned nonfinite audio')
            if audio.size:
                yield (np.clip(audio, -1, 1)*32767).astype('<i2').tobytes()

    def close(self):
        if self.runtime is not None:
            self.runtime.sessions.clear()
            self.runtime.fallback.cache.clear()
            self.runtime = None
