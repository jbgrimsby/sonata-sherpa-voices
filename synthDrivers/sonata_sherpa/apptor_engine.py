"""Reviewed Apptor German G2P/main/Vocos contract; no Torch or subprocesses.

Kernels and tail fade adapted from apptor's Apache-2.0 speak.py at 0b696227.
Only verified minimal frontend modules are imported, never its initializer.
"""
import importlib
import json
import sys
import types
import uuid

import numpy as np
from lightweight_runtime import Cancelled, bounded_run, pcm, samples, session, verified_profile


def vocos_kernels():
    n = np.arange(1024)
    k = np.arange(513)[:, None]
    window = .5-.5*np.cos(2*np.pi*n/1024)
    angle = 2*np.pi*k*n/1024
    scale = np.where((k == 0) | (k == 512), 1., 2.)/1024
    return dict(a_real=(window*np.cos(angle))[:, None].astype(np.float32),
                a_imag=(-window*np.sin(angle))[:, None].astype(np.float32),
                synth=np.concatenate((scale*np.cos(angle)*window,
                                      -scale*np.sin(angle)*window))[:, None].astype(np.float32))


def trim_tail(audio):
    hop, fade = 240, 960
    count = len(audio)//hop
    if not count:
        return audio
    energy = (audio[:count*hop].reshape(count, hop)**2).sum(1)
    if energy.max() <= 0:
        return audio
    last = int(np.nonzero(energy >= energy.max()*.001)[0][-1])
    end = (last+1)*hop+fade
    if end >= len(audio):
        return audio
    result = audio[:end].copy()
    result[-fade:] *= .5+.5*np.cos(np.pi*np.arange(1, fade+1)/fade)
    return result


class ApptorEngine:
    sample_rate = 24000

    def __init__(self, config_path):
        self.tts = self.vocos = self.g2p = None
        self.namespace = None
        root, self.config = verified_profile(config_path, 'apptor-tiny-tts-de')
        try:
            self.meta = json.loads((root/'model.json').read_text('utf8'))
            if self.meta['sample_rate'] != 24000 or self.meta['voices'] != ['F2', 'M2']:
                raise ValueError('Apptor speaker/audio contract mismatch')
            self.namespace = '_sonata_apptor_'+uuid.uuid4().hex
            package = types.ModuleType(self.namespace)
            package.__path__ = [str(root/'frontend')]
            sys.modules[self.namespace] = package
            self.text = importlib.import_module(self.namespace+'.text')
            self.normalize = importlib.import_module(self.namespace+'.normalize_de')
            self.g2p = importlib.import_module(self.namespace+'.g2p_de')
            self.g2p.MODEL = root/'g2p.onnx'
            if list(self.text.SYMBOLS) != self.meta['symbols']:
                raise ValueError('Apptor frontend symbol contract mismatch')
            self.tts, self.vocos = session(root/'model.onnx'), session(root/'vocos.onnx')
            if [v.name for v in self.tts.get_inputs()] != self.meta['inputs']:
                raise ValueError('Apptor ONNX input mismatch')
            if {v.name for v in self.vocos.get_inputs()} != {'audio', 'a_real', 'a_imag', 'synth'}:
                raise ValueError('Apptor Vocos input mismatch')
            self.kernels = vocos_kernels()
        except BaseException:
            self.close()
            raise

    def phonemize(self, text, check, options):
        normalized = self.text.normalize_text(self.normalize.normalize(
            self.text.normalize_text(self.normalize.prepare(text))))
        # A proxy applies the same utterance cancellation/deadline to each
        # learned word lookup. Restore the real session even after failure.
        state = self.g2p._load()
        original = state['session']
        class BoundedG2P:
            def run(self, names, feeds):
                check()
                result = original.run(names, feeds, options)
                check()
                return result
        state['session'] = BoundedG2P()
        try:
            pieces = []
            for punctuation, piece in self.text.chunks(normalized):
                check()
                pieces.append((True, piece) if punctuation else (False, self.g2p.words(piece, False)))
            return self.text.tokenize(pieces)
        finally:
            state['session'] = original

    def stream(self, text, cancel_check=None, speaker=None):
        stopped = cancel_check or (lambda: False)
        if stopped() or not any(ch.isalnum() for ch in str(text)):
            return
        if len(text) > 8192:
            raise ValueError('Apptor text budget exceeded')
        speaker = 0 if speaker is None else int(speaker)
        if speaker not in (0, 1):
            raise ValueError('Unknown Apptor speaker')
        try:
            with bounded_run(stopped) as (options, check):
                phones = self.phonemize(text, check, options)
                if phones.unknown or not 0 < len(phones.ids) <= 512:
                    raise ValueError('Unsupported Apptor phones/token budget')
                one = lambda value: np.array([value], np.float32)
                audio = samples(self.tts.run(['audio'], dict(
                    tokens=np.array([phones.ids], np.int64), stress=np.array([phones.stress], np.int64),
                    voice=np.array([speaker], np.int64), speed=one(1.), pitch_shift=one(0.),
                    pitch_range=one(1.)), options)[0])
                check()
                filtered = samples(self.vocos.run(None, dict(audio=audio[None], **self.kernels), options)[0])
                audio = trim_tail(filtered[:len(audio)])
                peak = float(np.abs(audio).max())
                audio *= min(1., .95/max(peak, 1e-12))
                check()
                yield pcm(audio)
        except Cancelled:
            return

    def close(self):
        self.tts = self.vocos = None
        if self.g2p is not None:
            self.g2p._state.clear()
            self.g2p = None
        if self.namespace:
            for name in list(sys.modules):
                if name == self.namespace or name.startswith(self.namespace+'.'):
                    del sys.modules[name]
            self.namespace = None
