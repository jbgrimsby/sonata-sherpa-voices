"""Torch-free Aurora acoustic ONNX with a compact, independently noticed front."""
import hashlib
import json
from pathlib import Path
import numpy as np

from _aurora.runtime import AuroraOnnx
from _aurora.frontend import NativeFrontend
from piper_hebrew_engine import text_chunks


class AuroraEngine:
    sample_rate = 22050

    def __init__(self, config_path):
        path = Path(config_path).resolve()
        config = json.loads(path.read_text('utf-8'))
        if config.get('pipeline') != 'aurora_onnx':
            raise ValueError('Aurora requires its explicit pipeline')
        for asset in config['aurora_files']:
            target = (path.parent / asset['path']).resolve()
            if not target.is_relative_to(path.parent):
                raise ValueError('Aurora model path escapes storage')
            with target.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != asset['sha256']:
                    raise ValueError('Aurora model checksum mismatch')
        self.runtime = AuroraOnnx(path.parent)
        try:
            self.runtime.g2p = NativeFrontend(Path(__file__).with_name('_aurora') / 'aurora-front.dll', path.parent / 'front')
        except BaseException:
            self.close()
            raise

    def stream(self, text, cancel_check=None, speaker=None):
        if speaker is not None and int(speaker) != 0:
            raise ValueError('Aurora has one fixed voice')
        cancelled = cancel_check or (lambda: False)
        # Existing root normalization and shared lexical chunking remain in force.
        # Do not deliver a completed native block if it was cancelled meanwhile.
        for chunk in text_chunks(text, cancel_check=cancelled):
            if cancelled():
                return
            audio, _ = self.runtime.synthesize(chunk)
            if cancelled():
                return
            if not np.isfinite(audio).all():
                raise ValueError('Aurora returned nonfinite samples')
            if audio.size:
                yield (np.clip(audio, -1, 1) * 32767).astype('<i2').tobytes()

    def close(self):
        runtime = getattr(self, 'runtime', None)
        if runtime is not None:
            if runtime.g2p is not None:
                runtime.g2p.close()
                runtime.g2p = None
            runtime.encoder = runtime.decoder = None
        self.runtime = None
