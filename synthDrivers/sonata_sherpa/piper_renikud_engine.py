"""Noa's separate renikud/157-symbol route; old Hebrew engine is unchanged."""
from functools import lru_cache
import json
from pathlib import Path

import numpy as np
import onnxruntime as ort

from _piper_hebrew.phoneme_ids import phonemes_to_ids
from _piper_renikud import HebrewPhonemizer
from noa_profile import profile, verify
from piper_hebrew_engine import _session_options, text_chunks


class NoaPiperEngine:
    def __init__(self, config_path):
        self.session = None
        self.phonemizer = None
        self._phonemes = None
        root = Path(config_path).resolve().parent
        config = json.loads(Path(config_path).read_text('utf-8'))
        expected = profile()
        for key in ('engine', 'pipeline', 'phoneme_type', 'model', 'model_config', 'renikud',
                    'sample_rate', 'language', 'speakers', 'default_speaker', 'acoustic_speaker_ids', 'model_revision'):
            if config.get(key) != expected[key]:
                raise ValueError('Noa profile mismatch: '+key)
        verify(root)
        acoustic = json.loads((root/config['model_config']).read_text('utf-8'))
        self.id_map = acoustic['phoneme_id_map']
        if (acoustic.get('phoneme_type') != 'hebrew' or acoustic.get('num_speakers') != 2
                or acoustic.get('speaker_id_map') != {'noa': 0, 'ljspeech': 1}
                or len(self.id_map) != 157
                or sorted(v[0] for v in self.id_map.values()) != list(range(157))
                or any(self.id_map.get(k) != [v] for k, v in (('_', 0), ('^', 1), ('$', 2)))):
            raise ValueError('Noa requires its original two-speaker/157-token acoustic contract')
        self.sample_rate = int(acoustic['audio']['sample_rate'])
        if self.sample_rate != expected['sample_rate']:
            raise ValueError('Noa sample rate mismatch')
        inference = acoustic['inference']
        self.scales = np.asarray([inference.get('noise_scale', .667), inference.get('length_scale', 1), inference.get('noise_w', .8)], dtype=np.float32)
        if not np.isfinite(self.scales).all() or (self.scales < 0).any() or self.scales[1] <= 0:
            raise ValueError('Invalid Noa scales')
        try:
            self.phonemizer = HebrewPhonemizer(root/config['renikud'], session_options=_session_options())
            self._phonemes = lru_cache(maxsize=256)(self.phonemizer.phonemize)
            self.session = ort.InferenceSession(str(root/config['model']), sess_options=_session_options(), providers=['CPUExecutionProvider'])
            if {i.name for i in self.session.get_inputs()} != {'input', 'input_lengths', 'scales', 'sid'}:
                raise ValueError('Unexpected Noa acoustic graph inputs')
        except BaseException:
            self.close()
            raise

    def stream(self, text, cancel_check=None, speaker=None):
        if speaker is not None and int(speaker) != 0:
            raise ValueError('This profile exposes the Noa Hebrew speaker only')
        cancelled = cancel_check or (lambda: False)
        chunks = text_chunks(text, cancel_check=cancelled)
        # Preflight the full plan: no partial native audio before a bad span.
        for chunk in chunks:
            if cancelled():
                return
            if any(c.isdecimal() or (c.isalpha() and not '\u0590' <= c <= '\u05ff') for c in chunk):
                raise ValueError('Noa requires expanded Hebrew text; root script routing must handle foreign letters')
        for chunk in chunks:
            if cancelled():
                return
            groups = self._phonemes(chunk)
            if not groups and any(c.isalpha() for c in chunk):
                raise ValueError('Noa frontend returned no phonemes')
            for phonemes in groups:
                if cancelled():
                    return
                if any(p not in self.id_map for p in phonemes):
                    raise ValueError('Noa frontend produced an unmapped phoneme')
                ids = phonemes_to_ids(phonemes, self.id_map)
                feed = {'input': np.asarray([ids], np.int64), 'input_lengths': np.asarray([len(ids)], np.int64),
                        'scales': self.scales, 'sid': np.asarray([0], np.int64)}
                audio = np.asarray(self.session.run(None, feed)[0], np.float32).reshape(-1)
                if cancelled():
                    return
                if not audio.size or not np.isfinite(audio).all():
                    raise ValueError('Noa returned empty or nonfinite audio')
                yield (np.clip(audio, -1, 1)*32767).astype('<i2').tobytes()

    def close(self):
        self.session = None
        if self._phonemes is not None:
            self._phonemes.cache_clear()
            self._phonemes = None
        if self.phonemizer is not None:
            self.phonemizer.close()
            self.phonemizer = None
