"""Sonata's GPL3-or-later adapter for Leokani's published ONNX/phoneme contract.

Reuses the paired private eSpeak frontend, phoneme conventions and generic
NumPy overlap-add already in Sonata. No upstream noncommercial Python code,
downloaded executable code, Torch, second number normalizer or model download.
"""
import ctypes
import json
from pathlib import Path
import re
import threading

import numpy as np
import onnxruntime as ort
from audio_edges import trim_quiet_tail
from leokani_profile import MODEL_ID, contract, verify
from paradis_engine import FrenchFrontend, MAPPING, PUNCTUATION
from piper_hebrew_engine import _session_options, text_chunks
from text_boundaries import TextBoundaryError
from _vifasttts.runtime.istft import istft


class EnglishFrontend(FrenchFrontend):
    def __call__(self, text):
        with self.phonemizer.operation('en-us') as dll:
            pieces = []
            offset = 0
            for match in PUNCTUATION.finditer(text):
                pieces.extend((self._ipa(text[offset:match.start()], dll), match.group()))
                offset = match.end()
            pieces.append(self._ipa(text[offset:], dll))
        phones = ''.join(pieces)
        # American IPA and the public Kokoro single-symbol diphthong alphabet.
        for a,b in MAPPING:
            phones = phones.replace(a,b)
        for a,b in (('ɚ','əɹ'), ('ɜːɹ','ɜɹ'), ('ɜː','ɜɹ'), ('e','A'),
                    ('r','ɹ'), ('ɐ','ə'), ('x','k'), ('ç','k'), ('ɬ','l')):
            phones = phones.replace(a,b)
        phones = re.sub(r'(\S)̩',r'ᵊ\1',phones)
        phones = phones.translate(str.maketrans({'ː':'','^':'','̃':'','ʲ':'','o':'ɔ'}))
        return re.sub(r'\s+', ' ', phones).strip()


def reconstruct(magnitude, phase):
    magnitude, phase = np.asarray(magnitude), np.asarray(phase)
    if (magnitude.shape != phase.shape or magnitude.ndim != 3 or magnitude.shape[0] != 1
            or magnitude.shape[1] != 513 or not 1 <= magnitude.shape[2] <= 4800
            or not np.isfinite(magnitude).all() or not np.isfinite(phase).all()):
        raise ValueError('Invalid Leokani spectrum')
    spectrum = magnitude[0] * np.exp(1j*phase[0].astype(np.float64))
    audio = istft(spectrum.real, spectrum.imag, n_fft=1024, hop_length=300, center=False)
    # Model uses SAME padding, not the center=True convention of Vocos.
    audio = audio[362:-362]
    if not audio.size or not np.isfinite(audio).all():
        raise ValueError('Invalid Leokani waveform')
    return audio


class LeokaniEngine:
    sample_rate = 24000

    def __init__(self, config_path, espeak_data_parent=None):
        self.frontend = self.session = None
        path = Path(config_path).resolve()
        config = json.loads(path.read_text('utf8'))
        if config.get('pipeline') != 'leokani_onnx' or not espeak_data_parent:
            raise ValueError('Leokani requires its explicit pipeline and paired eSpeak data')
        model_id = config.get('catalog_id', config.get('id', MODEL_ID))
        selected = contract(model_id)
        if config.get('model') != selected['model']:
            raise ValueError('Leokani graph does not match its selected model')
        verify(path.parent, model_id)
        data = json.loads((path.parent/'config.json').read_text('utf8'))
        self.vocab = data['vocab']
        if data['sample_rate'] != self.sample_rate or data['frontend']['max_ids_per_chunk'] != 400:
            raise ValueError('Unsupported Leokani model contract')
        try:
            self.frontend = EnglishFrontend(espeak_data_parent)
            self.session = ort.InferenceSession(str(path.parent/selected['model']),
                sess_options=_session_options(), providers=['CPUExecutionProvider'])
            if {v.name:v.type for v in self.session.get_inputs()} != {'ids':'tensor(int64)', 'speed':'tensor(float)'}:
                raise ValueError('Unsupported Leokani inputs')
        except BaseException:
            self.close()
            raise

    def plan(self, text, cancelled):
        if len(text) > 16384:
            raise TextBoundaryError('Leokani input budget exceeded')
        result = []
        for chunk in text_chunks(text, cancel_check=cancelled):
            if cancelled(): return []
            phones = self.frontend(chunk)
            # Preflight every word before any inference; never truncate an ID list.
            ids = []
            for word in phones.split(' '):
                tokens = [self.vocab[ch] for ch in word if ch in self.vocab]
                if len(tokens) > 400:
                    raise TextBoundaryError('Leokani phoneme word budget exceeded')
                if len(ids)+len(tokens)+bool(ids) > 400:
                    result.append(ids)
                    ids = []
                if ids: ids.append(self.vocab[' '])
                ids.extend(tokens)
            if ids: result.append(ids)
        return result

    def stream(self, text, cancel_check=None, speaker=None):
        if speaker is not None and int(speaker) != 0:
            raise ValueError('Leokani has one fixed voice')
        cancelled = cancel_check or (lambda:False)
        for ids in self.plan(text, cancelled):
            if cancelled(): return
            options = ort.RunOptions()
            finished = threading.Event()
            def monitor():
                while not finished.wait(.01):
                    if cancelled():
                        options.terminate = True
                        return
            watcher = threading.Thread(target=monitor, daemon=True, name='LeokaniCancel')
            watcher.start()
            try:
                try:
                    output = self.session.run(None, {'ids':np.asarray([[0,*ids,0]],np.int64),
                        'speed':np.asarray([1.],np.float32)}, options)
                except Exception:
                    if cancelled(): return
                    raise
            finally:
                finished.set()
                watcher.join()
            if cancelled(): return
            audio = reconstruct(*output)
            if cancelled(): return
            pcm = (np.clip(audio,-1,1)*32767).astype('<i2').tobytes()
            yield trim_quiet_tail(pcm,self.sample_rate)

    def close(self):
        self.session = None
        if self.frontend is not None:
            self.frontend.close()
            self.frontend = None
