"""FP32 ONNX + NumPy SupraTTS 1.0 helper runtime; no PyTorch imports.

Model math adapted from SupraLabs microtts (MIT), pinned 1.0 Preview revision
80a6b0bd13c92e30e88b0c22183be9c2bdc7061c. Preserve the original bundle licenses.
Bundled frontend code only; model files must have installer-pinned checksums.
"""
import hashlib
import json
import math
from pathlib import Path
import re

import numpy as np
import onnxruntime as ort


def position(count):
    return np.linspace(0, 1, count, dtype=np.float32) if count > 1 else np.zeros(count, np.float32)


def reconstruct(spec, n_fft=1024, hop=256):
    """Same periodic-Hann OLA and finite 4096-tap DC filter as the reference."""
    frames = spec.shape[1]
    if spec.shape != (513, frames, 2) or frames < 2:
        raise ValueError('Invalid decoder spectrum')
    # Torch's Hann is computed in float32; use that same dtype convention.
    window = (.5 * (1 - np.cos(np.arange(n_fft, dtype=np.float32) * (2 * math.pi / n_fft)))).astype(np.float64)
    td = np.fft.irfft(spec[..., 0] + 1j * spec[..., 1], n=n_fft, axis=0).astype(np.float32)
    length = (frames - 1) * hop + n_fft
    out, norm = np.zeros(length, np.float64), np.zeros(length, np.float64)
    wsq = window * window
    for i in range(frames):
        start = i * hop
        out[start:start + n_fft] += td[:, i] * window
        norm[start:start + n_fft] += wsq
    out, norm = out[n_fft//2:-n_fft//2], norm[n_fft//2:-n_fft//2]
    np.divide(out, norm, out=out, where=norm > 1e-11)
    wav = out.astype(np.float32)
    impulse = np.zeros(4096, np.float64)
    impulse[0] = 1
    impulse[1:] = (.9973 - 1) * .9973 ** np.arange(4095, dtype=np.float64)
    size = 1 << (len(wav) + len(impulse) - 2).bit_length()
    filtered = np.fft.irfft(np.fft.rfft(wav.astype(np.float64), size) * np.fft.rfft(impulse, size), size)
    return filtered[:len(wav)].astype(np.float32)


class SupraONNX:
    def __init__(self, directory, config, threads=2):
        self.directory = Path(directory).resolve()
        required = {'duration.onnx', 'token.onnx', 'frame.onnx', 'decoder.onnx', 'tilt.npy', 'config.json', 'LICENSE'}
        files = config.get('supra_files', {})
        if set(files) != required:
            raise ValueError('Incomplete Supra asset contract')
        for name, expected in files.items():
            p = (self.directory / name).resolve()
            if not p.is_relative_to(self.directory) or not re.fullmatch('[0-9a-f]{64}', expected):
                raise ValueError('Unsafe bundle path')
            with p.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                    raise ValueError('Bundle hash mismatch: ' + name)
        meta = json.loads((self.directory/'config.json').read_text(encoding='utf-8'))
        if meta.get('sample_rate') != 24000 or meta.get('model_type') != 'supratts' or meta.get('params') != 1031754:
            raise ValueError('Unsupported Supra model configuration')
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = threads
        opt.inter_op_num_threads = 1
        opt.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.sessions = {name: ort.InferenceSession(str(self.directory / (name + '.onnx')), opt,
                          providers=['CPUExecutionProvider']) for name in ('duration', 'token', 'frame', 'decoder')}
        contracts = {'duration': {'ids':'tensor(int64)', 'features':'tensor(float)'},
                     'token': {'ids':'tensor(int64)', 'features':'tensor(float)'},
                     'frame': {'expanded':'tensor(float)', 'features':'tensor(float)'},
                     'decoder': {'mel':'tensor(float)', 'noise':'tensor(float)'}}
        for name, expected in contracts.items():
            if {x.name:x.type for x in self.sessions[name].get_inputs()} != expected:
                raise ValueError('Unsupported Supra graph inputs: '+name)
        self.tilt = np.load(self.directory / 'tilt.npy', allow_pickle=False).reshape(100, 1)
        if not np.isfinite(self.tilt).all():
            raise ValueError('Invalid Supra tilt')

    def run(self, name, **inputs):
        return self.sessions[name].run(None, inputs)[0]

    def durations(self, ids):
        n = len(ids)
        if not 1 <= n <= 207 or np.min(ids) < 0 or np.max(ids) >= 62:
            raise ValueError('Input must contain 1-207 valid phoneme IDs')
        features = np.stack([position(n), np.full(n, math.log1p(n)/math.log1p(207), np.float32), np.ones(n, np.float32)])
        log_d = self.run('duration', ids=ids, features=features)
        return np.maximum(1, np.rint(np.exp(log_d))).astype(np.int64)

    def synthesize_ids(self, ids, *, debug=False):
        ids = np.asarray(ids, np.int64)
        durs = self.durations(ids)
        frames = int(durs.sum())
        if frames > 2400:
            raise ValueError('Frame budget exceeded; split text rather than cut speech')
        n = len(ids)
        token_pos = position(n)
        duration_hint = np.log1p(durs.astype(np.float32)) / math.log1p(max(float(durs.max()), 1))
        hidden = self.run('token', ids=ids, features=np.stack([token_pos, duration_hint]))
        expanded = np.repeat(hidden, durs, axis=1)
        features = np.stack([position(frames), np.repeat(token_pos, durs), np.concatenate([position(int(d)) for d in durs])])
        mel = self.run('frame', expanded=expanded, features=features)
        spec = self.run('decoder', mel=mel + self.tilt, noise=np.zeros((4, frames), np.float32))
        wav = reconstruct(spec)
        if not np.isfinite(wav).all():
            raise ValueError('Nonfinite audio')
        return (wav, durs, mel, spec) if debug else wav

    @staticmethod
    def normalize(wav):
        return (wav / (np.sqrt(np.mean(wav**2)) + 1e-9) * .05).astype(np.float32)
