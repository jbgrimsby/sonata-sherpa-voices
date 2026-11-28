"""Tiny-Voca's tested ONNX contract; upstream code/assets download on request."""
import hashlib
import importlib
import json
from pathlib import Path
import re
import sys
import types
import unicodedata

import numpy as np
import onnxruntime as ort


class TinyVocaEngine:
    def __init__(self, config_path):
        root = Path(config_path).resolve().parent
        addon = Path(__file__).resolve().parents[2]
        config = json.loads(Path(config_path).read_text('utf8'))
        offer = json.loads((addon/'resources/tiny-voca-models.json').read_text('utf8'))[0]
        if (config.get('pipeline') != 'tiny_voca_onnx' or config.get('model_revision') != offer['model_revision']):
            raise ValueError('Unknown Tiny-Voca profile revision')
        for asset in offer['files']:
            path = (root/asset['path']).resolve()
            if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size != asset['size']:
                raise ValueError('Missing/outside Tiny-Voca file: '+asset['path'])
            with path.open('rb') as source:
                if hashlib.file_digest(source, 'sha256').hexdigest() != asset['sha256']:
                    raise ValueError('Tiny-Voca file checksum mismatch: '+asset['path'])
        upstream = json.loads((root/'model.json').read_text('utf8'))
        self.sample_rate = int(upstream['sample_rate'])
        if self.sample_rate != 24000 or upstream['voices'] != ['F2', 'M2']:
            raise ValueError('Unsupported Tiny-Voca speaker/audio contract')
        # Do not import upstream's Torch-only package initializer. This namespace
        # contains only the exact reviewed, hash-verified text and Luganda files.
        name = '_sonata_tiny_voca_'+upstream['frontend_fingerprint'][:24]
        if name not in sys.modules:
            package = types.ModuleType(name)
            package.__path__ = [str(root/'frontend')]
            sys.modules[name] = package
        self.text = importlib.import_module(name+'.text')
        self.text.set_frontend('lug')
        if (self.text.frontend_fingerprint() != upstream['frontend_fingerprint'] or
                list(self.text.SYMBOLS) != upstream['symbols']):
            raise ValueError('Tiny-Voca frontend fingerprint/symbol mismatch')
        self.max_tokens = int(upstream['max_tokens'])
        manifest = json.loads((addon/'resources/pocket_fixed_digits/lug/manifest.json').read_text('utf8'))
        self.digits = {key: value['word'] for key, value in manifest['digits'].items()}
        if set(self.digits) != set('0123456789'):
            raise ValueError('Incomplete sourced Luganda digits')
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(str(root/'model.onnx'), options, providers=['CPUExecutionProvider'])
        if [value.name for value in self.session.get_inputs()] != upstream['inputs']:
            raise ValueError('Tiny-Voca ONNX input mismatch')

    def stream(self, text, cancel_check=None, speaker=None):
        stopped = cancel_check or (lambda: False)
        if stopped():
            return
        speaker = 0 if speaker is None else int(speaker)
        if speaker not in (0, 1):
            raise ValueError('Unknown Tiny-Voca fixed speaker')
        original = str(text)
        if re.search(r'[+−-]\s*\d|\d[.,:/%]\d|\d\s*[%‰]', original):
            raise ValueError('Structured Tiny-Voca number must use the driver fallback')
        expanded = re.sub(r'\d+', lambda match: ' '.join(self.digits[str(unicodedata.decimal(d))] for d in match[0]), original)
        if not re.search(r'[.!?;:…]$', expanded.strip()):
            expanded = expanded.rstrip()+'.'
        try:
            phones = self.text.phonemize(expanded)
        except self.text.NothingToPronounce:
            return
        if phones.unknown or len(phones.ids) > self.max_tokens:
            raise ValueError('Unsupported Tiny-Voca phones/token budget')
        one = lambda value: np.array([value], dtype=np.float32)
        audio, _ = self.session.run(None, dict(tokens=np.array([phones.ids], np.int64),
            stress=np.array([phones.stress], np.int64), voice=np.array([speaker], np.int64),
            speed=one(1.), pitch_shift=one(0.), pitch_range=one(1.)))
        samples = np.asarray(audio, np.float32).reshape(-1)
        if not len(samples) or len(samples) > 24000*32 or not np.isfinite(samples).all():
            raise ValueError('Invalid or beyond-bound Tiny-Voca audio')
        peak = float(np.max(np.abs(samples)))
        samples = samples*min(1., .99/max(peak, 1e-12))
        if not stopped():
            yield (samples*32767).astype('<i2').tobytes()

    def close(self):
        self.session = None
