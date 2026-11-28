"""Pinned Inflect v3 ONNX with native Misaki and NumPy waveform generation.

No Torch, downloaded Python, model-specific environment or queue replacement.
The adapter emits full chunks; the helper owns lookahead, indexes and playback.
"""
import ctypes
import hashlib
import json
from pathlib import Path
import re
from threading import RLock

import numpy as np
import onnxruntime as ort

from _inflect.atom import waveform
from _inflect.dsp import micro_waveform, mini_source, stft, istft
from _inflect.control import Cancelled, Utterance, checkpoint
from piper_hebrew_engine import text_chunks

VOICES = ('Hope', 'Sophia', 'Cassidy', 'James', 'Jasper', 'Mark')
_front_lock = RLock()


def required_files(family):
    graphs = ('encoder', 'decoder') if family == 'atom' else ('tokens', 'prosody', 'spectrum')
    if family == 'mini':
        graphs += ('pitch',)
    return {n + '.onnx' for n in graphs} | {'vocab.json', 'assets.npz', 'bundle.json'}


class InflectEngine:
    sample_rate = 24000
    supports_streaming_output = False

    def __init__(self, config_path):
        path = Path(config_path).resolve()
        config = json.loads(path.read_text('utf-8'))
        self.family = config.get('inflect_model')
        self.sessions = {}
        self.frontend = None
        if config.get('pipeline') != 'inflect_v3_onnx' or self.family not in ('atom', 'micro', 'mini'):
            raise ValueError('Unsupported Inflect pipeline/model')
        names = set()
        for asset in config['inflect_files']:
            name = asset['path']
            target = (path.parent / name).resolve()
            if (not name or '\\' in name or ':' in name or name.casefold() in names
                    or not target.is_relative_to(path.parent) or not target.is_file()
                    or not re.fullmatch('[0-9a-f]{64}', asset['sha256'])):
                raise ValueError('Unsafe Inflect model manifest')
            names.add(name.casefold())
            with target.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != asset['sha256']:
                    raise ValueError('Inflect model checksum mismatch')
        if not required_files(self.family) <= names:
            raise ValueError('Incomplete Inflect model manifest')
        meta = json.loads((path.parent / 'bundle.json').read_text('utf-8'))
        if meta != {'format': 1, 'model': self.family, 'sample_rate': 24000, 'speakers': list(VOICES)}:
            raise ValueError('Unsupported Inflect model configuration')
        self.vocab = json.loads((path.parent / 'vocab.json').read_text('utf-8'))
        if not self.vocab or any(len(k) != 1 or type(v) is not int or v < 0 for k, v in self.vocab.items()):
            raise ValueError('Invalid Inflect phoneme vocabulary')
        with np.load(path.parent / 'assets.npz', allow_pickle=False) as data:
            self.assets = dict(data)
        if self.family != 'atom' and self.assets['styles'].shape != (6, 510, 128):
            raise ValueError('Invalid Inflect speaker styles')
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        graph_names = ('encoder', 'decoder') if self.family == 'atom' else ('tokens', 'prosody', 'spectrum')
        if self.family == 'mini':
            graph_names += ('pitch',)
        try:
            for name in graph_names:
                self.sessions[name] = ort.InferenceSession(str(path.parent / (name + '.onnx')),
                    sess_options=options, providers=['CPUExecutionProvider'])
            self.frontend = ctypes.CDLL(str(Path(__file__).with_name('sonata-misaki.dll')))
            self.frontend.SonataMisakiPhonemizeUtf8.argtypes = [ctypes.c_char_p]
            self.frontend.SonataMisakiPhonemizeUtf8.restype = ctypes.c_void_p
            self.frontend.SonataMisakiFree.argtypes = [ctypes.c_void_p]
            self.frontend.SonataMisakiFree.restype = None
        except BaseException:
            self.close()
            raise
        self.rng = np.random.default_rng()

    def phonemize(self, text):
        checkpoint()
        with _front_lock:
            pointer = self.frontend.SonataMisakiPhonemizeUtf8(str(text).encode('utf-8'))
            if not pointer:
                raise RuntimeError('Inflect native frontend failed')
            try:
                result = ctypes.string_at(pointer).decode('utf-8')
            finally:
                self.frontend.SonataMisakiFree(pointer)
        checkpoint()
        return result

    def phoneme_chunks(self, text):
        """Split source words and rephonemize, never truncate phonemes or text."""
        phones = self.phonemize(text)
        if len(phones) <= 200:
            if phones:
                yield phones
            return
        boundaries = [m.start() for m in re.finditer(r'\s+', text) if 0 < m.start() < len(text)-1]
        if not boundaries:
            raise ValueError('Inflect word exceeds its phoneme limit')
        split = min(boundaries, key=lambda n: abs(n-len(text)/2))
        yield from self.phoneme_chunks(text[:split].rstrip())
        yield from self.phoneme_chunks(text[split:].lstrip())

    @staticmethod
    def _counts(duration, limit):
        if not np.isfinite(duration).all():
            raise ValueError('Nonfinite Inflect duration')
        counts = np.maximum(np.round(duration), 1)
        if counts.size == 0 or np.max(counts) > limit or not 2 <= counts.sum() <= limit:
            raise ValueError('Inflect frame limit exceeded')
        return counts.astype(np.int64)

    def render(self, phones, sid, utterance):
        if set(phones) - self.vocab.keys():
            raise ValueError('Inflect frontend produced an unsupported phoneme')
        ids = np.array([[0, *(self.vocab[c] for c in phones), 0]], dtype=np.int64)
        speaker = np.array([sid], dtype=np.int64)
        run = lambda name, feed: utterance.run(self.sessions[name], feed)
        if self.family == 'atom':
            encoded, ld, tp = run('encoder', dict(ids=ids, lengths=np.array([ids.shape[1]], dtype=np.int64), speaker=speaker))
            with np.errstate(over='ignore', invalid='ignore'):
                durations = self._counts(np.expm1(ld), 4096)
            values = run('decoder', dict(encoded=encoded, durations=durations, token_pitch=tp))
            features = dict(zip(('f0_norm', 'voiced_logits', 'harmonic_log', 'noise_log', 'frame_lengths'), values))
            features['speaker_ids'] = speaker
            return waveform(features, self.assets, self.rng.standard_normal(int(durations.sum())*300).astype(np.float32))
        duration, d, asr, style, context = run('tokens', dict(ids=ids, speaker=speaker))
        counts = self._counts(duration, 1200)[0]
        frames = int(counts.sum())
        f0, noise = run('prosody', dict(expanded=np.repeat(d, counts, axis=2), style=style))
        if self.family == 'mini' and sid == 2:
            mark = np.zeros_like(ids)
            distance = np.full_like(ids, 64)
            next_mark, next_at = 0, ids.shape[1]+64
            for i in range(ids.shape[1]-1, -1, -1):
                if int(ids[0, i]) in (1, 2, 3, 4, 5, 6):
                    next_mark, next_at = int(ids[0, i]), i
                mark[0, i], distance[0, i] = next_mark, min(64, next_at-i)
            alignment = np.zeros((1, ids.shape[1], frames), dtype=np.float32)
            alignment[0, np.repeat(np.arange(ids.shape[1]), counts), np.arange(frames)] = 1
            raw = run('pitch', dict(context=context, style=style, alignment=alignment, ids=ids, mark=mark, distance=distance))[0]
            voiced = (f0 > 60) & (f0 < 600)
            if np.isfinite(raw).all() and (voiced & ((raw < 50) | (raw > 600))).sum()/max(voiced.sum(), 1) < .01:
                f0 = np.where(voiced, np.clip(raw, 50, 600), f0)
        feed = dict(asr=np.repeat(asr, counts, axis=2), f0=f0, noise=noise,
                    style=self.assets['styles'][sid, ids.shape[1]-3][None], speaker=speaker)
        if self.family == 'micro':
            return micro_waveform(*run('spectrum', feed), f0,
                self.rng.standard_normal(f0.shape[1]*300).astype(np.float32))
        source = mini_source(f0, self.rng.standard_normal((1, f0.shape[1]*300, 9)).astype(np.float32),
                             self.assets['source_weight'], self.assets['source_bias'])
        checkpoint()
        source = stft(source, 20, 5)
        feed['har'] = np.concatenate((np.abs(source), np.angle(source)), 0)[None]
        magnitude, phase = run('spectrum', feed)
        return istft(magnitude[0]*(np.cos(phase[0])+1j*np.sin(phase[0])), 20, 5)

    def stream(self, text, cancel_check=None, speaker=None):
        sid = 0 if speaker is None else int(speaker)
        if not 0 <= sid < len(VOICES):
            raise ValueError('Inflect speaker is unavailable')
        try:
            with Utterance(cancel_check, ort) as utterance:
                for chunk in text_chunks(text, cancel_check=utterance.cancelled):
                    for phones in self.phoneme_chunks(chunk):
                        checkpoint()
                        audio = self.render(phones, sid, utterance)
                        checkpoint()
                        if not np.isfinite(audio).all() or not audio.size:
                            raise ValueError('Inflect returned invalid audio')
                        yield (np.clip(audio, -1, 1)*32767).astype('<i2').tobytes()
        except Cancelled:
            return

    def close(self):
        self.sessions.clear()
        self.frontend = None
        self.assets = {}
