"""Klein Flash ONNX contract, using Sonata's existing Misaki/IPA frontends.

Duration expansion/style conditioning follows klein-ml's Apache-2.0 export.
Weights and source notices remain separate user-initiated downloads.
"""
import ctypes
import json
from pathlib import Path
import threading
import unicodedata
import weakref

import numpy as np
from ipa_frontend import IPAFrontend
from lightweight_runtime import Cancelled, bounded_run, pcm, session, verified_profile

_models = weakref.WeakValueDictionary()
_lock = threading.Lock()


class _Graphs:
    def __init__(self, root):
        self.meta = json.loads((root/'model.json').read_text('utf8'))
        if (self.meta['sample_rate'], self.meta['hop'], self.meta['noise_channels'],
                self.meta['frames_per_duration']) != (24000, 300, 9, 2):
            raise ValueError('Klein audio contract mismatch')
        if len(self.meta['styles']) != 5 or any(len(row) != 128 for row in self.meta['styles']):
            raise ValueError('Klein speaker style contract mismatch')
        self.encoder, self.decoder = session(root/'encoder.onnx'), session(root/'decoder.onnx')
        for graph, names in ((self.encoder, ['tokens', 'style', 'speed']),
                             (self.decoder, ['frames', 'style', 'noise'])):
            if [v.name for v in graph.get_inputs()] != names:
                raise ValueError('Klein graph input contract mismatch')


class KleinEngine:
    sample_rate = 24000

    def __init__(self, config_path, espeak_data_parent=None):
        self.frontend = self.graphs = None
        root, self.config = verified_profile(config_path, 'klein-tts-x15-flash')
        language = self.config.get('lightweight_language')
        self.speakers = {'en': (0, 1, 2), 'fr': (3,), 'it': (4,)}.get(language)
        if not self.speakers:
            raise ValueError('Unknown Klein language')
        with _lock:
            self.graphs = _models.get(str(root))
            if self.graphs is None:
                self.graphs = _Graphs(root)
                _models[str(root)] = self.graphs
        try:
            if language == 'en':
                self.misaki = ctypes.CDLL(str(Path(__file__).with_name('sonata-misaki.dll')))
                for name in ('SonataMisakiPhonemizeUtf8', 'SonataMisakiPhonemizeBritishUtf8'):
                    function = getattr(self.misaki, name)
                    function.argtypes, function.restype = [ctypes.c_char_p], ctypes.c_void_p
                self.misaki.SonataMisakiFree.argtypes = [ctypes.c_void_p]
                self.misaki.SonataMisakiFree.restype = None
            else:
                parent = Path(espeak_data_parent) if espeak_data_parent else None
                self.frontend = IPAFrontend(parent/'espeak.dll' if parent else None, parent,
                                            'fr-fr' if language == 'fr' else 'it', kokoro=True)
        except BaseException:
            self.close()
            raise

    def phones(self, text, speaker):
        if self.frontend is not None:
            return self.frontend(text)
        function = self.misaki.SonataMisakiPhonemizeBritishUtf8 if speaker == 2 else self.misaki.SonataMisakiPhonemizeUtf8
        pointer = function(text.encode('utf8'))
        if not pointer:
            raise ValueError('Klein Misaki returned no phonemes')
        try:
            return ctypes.string_at(pointer).decode('utf8')
        finally:
            self.misaki.SonataMisakiFree(pointer)

    def stream(self, text, cancel_check=None, speaker=None):
        stopped = cancel_check or (lambda: False)
        if stopped() or not any(ch.isalnum() for ch in str(text)):
            return
        if len(text) > 8192:
            raise ValueError('Klein text budget exceeded')
        speaker = self.speakers[0] if speaker is None else int(speaker)
        if speaker not in self.speakers:
            raise ValueError('Unknown Klein speaker for this language')
        try:
            with bounded_run(stopped) as (options, check):
                phones = self.phones(text, speaker)
                check()
                meta = self.graphs.meta
                unknown = {ch for ch in phones if ch not in meta['vocab'] and
                           ch not in ('\u0361', '\u035c', '\u200d') and
                           not unicodedata.category(ch).startswith(('P', 'C'))}
                if unknown:
                    raise ValueError('Klein received unsupported speech sounds')
                ids = [meta['vocab'][ch] for ch in phones if ch in meta['vocab']]
                if not 0 < len(ids) <= 510:
                    raise ValueError('Klein token budget exceeded')
                style = np.array([meta['styles'][speaker]], np.float32)
                duration, features = self.graphs.encoder.run(None, dict(
                    tokens=np.array([[0, *ids, 0]], np.int64), style=style,
                    speed=np.array([1.], np.float32)), options)
                check()
                if (not np.isfinite(duration).all() or duration.shape != (1, len(ids)+2)
                        or np.any(duration > 1400) or np.any(duration < 0)):
                    raise ValueError('Invalid Klein durations')
                repetitions = np.maximum(1, np.floor(duration[0]+.5)).astype(np.int64)*2
                frames_count = int(repetitions.sum())
                if not 0 < frames_count <= 2800 or features.shape != (1, len(ids)+2, 128):
                    raise ValueError('Klein output duration/feature bound exceeded')
                frames = np.repeat(features, repetitions, axis=1)
                noise = np.random.default_rng(0).standard_normal((1, 9, frames_count*300), dtype=np.float32)
                audio = self.graphs.decoder.run(None, dict(frames=frames, style=style, noise=noise), options)[0]
                check()
                yield pcm(audio)
        except Cancelled:
            return

    def close(self):
        self.graphs = None
        if self.frontend is not None:
            self.frontend.close()
            self.frontend = None
