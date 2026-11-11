"""Paradis French through Sonata's existing helper; no Torch or Python Misaki.

GPL-3.0-or-later adapter. Apache DSP/provenance: _paradis/NOTICE.txt.
Number/letter expansion stays at the common driver boundary.
"""
import ctypes
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import threading

import numpy as np
import onnxruntime as ort

from _paradis.audio import PostProcessing, process_audio, soften_audio
from _piper_frontends.phonemize_espeak import EspeakPhonemizer
from piper_hebrew_engine import _session_options, text_chunks

PUNCTUATION = re.compile(r'(\s*[;:,.!?¡¿—…"«»“”(){}\[\]]+\s*)+')
MAPPING = sorted({'a^ɪ':'I', 'a^ʊ':'W', 'd^z':'ʣ', 'd^ʒ':'ʤ', 'e^ɪ':'A',
                  'o^ʊ':'O', 'ə^ʊ':'Q', 's^s':'S', 't^s':'ʦ', 't^ʃ':'ʧ', 'ɔ^ɪ':'Y'}.items())


class FrenchFrontend:
    def __init__(self, parent):
        self.phonemizer = EspeakPhonemizer(Path(parent)/'espeak-ng-data')
        try:
            with self.phonemizer.operation() as dll:
                dll.espeak_Info.argtypes = (ctypes.POINTER(ctypes.c_char_p),)
                dll.espeak_Info.restype = ctypes.c_char_p
                if dll.espeak_Info(None).decode().split()[0] != '1.52.0':
                    raise RuntimeError('Paradis requires the exported eSpeak1.52.0 frontend')
        except BaseException:
            self.close()
            raise

    def _ipa(self, text, dll):
        if not text.strip():
            return text
        storage = ctypes.create_string_buffer(text.encode('utf-8') + b'\0')
        pointer = ctypes.c_void_p(ctypes.addressof(storage))
        fn = dll.espeak_TextToPhonemes
        fn.argtypes = (ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_int)
        fn.restype = ctypes.c_char_p
        lines = []
        while pointer.value:
            value = fn(ctypes.byref(pointer), 1, 2 | (1 << 7) | (ord('͡') << 8))
            if value:
                lines.append(value.decode('utf-8'))
        line = ' '.join(lines).strip().replace('\n', ' ').replace('  ', ' ')
        line = re.sub(r'\([^)]*\)', '', line)
        line = re.sub(r'_+', '_', line).replace('_ ', ' ')
        return ' '.join(word.strip().replace('͡', '^') for word in line.split(' ')).strip()

    def __call__(self, text):
        # Same quote/parenthesis and tied-IPA conversions as Misaki EspeakG2P.
        text = text.replace('«', '“').replace('»', '”').replace('(', '«').replace(')', '»')
        # fr-fr is the public code; eSpeak's voice identifier is roa/fr.
        with self.phonemizer.operation('roa/fr') as dll:
            result = []
            position = 0
            for match in PUNCTUATION.finditer(text):
                result.extend((self._ipa(text[position:match.start()], dll), match.group()))
                position = match.end()
            result.append(self._ipa(text[position:], dll))
        phones = ''.join(result).strip()
        for old, new in MAPPING:
            phones = phones.replace(old, new)
        return phones.replace('^', '').replace('-', '').replace('«', '(').replace('»', ')')

    def close(self):
        if self.phonemizer is not None:
            self.phonemizer.close()
            self.phonemizer = None


def harmonic_source(f0, parameters, seed=1729):
    """Exact exported PCG64/align_corners=False source, not a Torch substitute."""
    f0 = np.asarray(f0, dtype=np.float32).reshape(-1)
    count = len(f0); scale = int(parameters['upsample_scale']); n = count*scale
    harmonics = np.arange(1, int(parameters['dim'])+1, dtype=np.float32)
    increments = np.remainder(f0[:, None]*harmonics[None]/np.float32(24000), 1)
    phase = np.cumsum(increments, axis=0, dtype=np.float64).astype(np.float32)
    phase = phase*np.float32(2*np.pi)*np.float32(scale)
    positions = (np.arange(n, dtype=np.float64)+.5)/scale-.5
    left = np.floor(positions).astype(np.int64); mix = (positions-left).astype(np.float32)[:, None]
    phase = phase[np.clip(left, 0, count-1)]*(1-mix)+phase[np.clip(left+1, 0, count-1)]*mix
    voiced = (np.repeat(f0, scale)>parameters['voiced_threshold']).astype(np.float32)[:, None]
    noise = np.random.default_rng(seed).standard_normal((n, len(harmonics)), dtype=np.float32)
    noise *= voiced*parameters['noise_std']+(1-voiced)*parameters['sine_amp']/3
    sine = np.sin(phase)*parameters['sine_amp']*voiced+noise
    return np.tanh(sine@np.asarray(parameters['weight'], dtype=np.float32).reshape(-1, 1)
                   +np.asarray(parameters['bias'], dtype=np.float32)).astype(np.float32)[None]


class ParadisEngine:
    sample_rate = 24000

    def __init__(self, config_path, espeak_data_parent=None):
        self.frontend = None; self.sessions = {}
        path = Path(config_path).resolve(); root = path.parent
        config = json.loads(path.read_text(encoding='utf-8'))
        if config.get('pipeline') != 'paradis_onnx' or not espeak_data_parent:
            raise ValueError('Paradis needs its explicit pipeline and paired eSpeak data')
        bundle = (root/config['bundle']).resolve()
        if not bundle.is_relative_to(root):
            raise ValueError('Paradis bundle outside model directory')
        manifest_path = bundle/'manifest.json'
        if hashlib.sha256(manifest_path.read_bytes()).hexdigest() != config['manifest_sha256']:
            raise ValueError('Paradis manifest checksum mismatch')
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if (manifest.get('sample_rate') != 24000 or manifest.get('schema_version') != 1
                or manifest.get('variant') != config['model_variant_id']):
            raise ValueError('Unsupported Paradis bundle contract')
        for name in ('text.onnx', 'prosody.onnx', 'decoder.onnx', 'vocab.json'):
            with (bundle/name).open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != manifest['files'][name]:
                    raise ValueError('Paradis asset checksum mismatch: '+name)
        self.vocab = json.loads((bundle/'vocab.json').read_text(encoding='utf-8'))
        if not self.vocab or any(len(k)!=1 or type(v) is not int or not 1<=v<178 for k,v in self.vocab.items()):
            raise ValueError('Invalid Paradis vocabulary')
        self.source = manifest['source']
        self.settings = PostProcessing(**manifest['inference_defaults'])
        self.settings = replace(self.settings, dynamic_soften_db=0.)
        try:
            self.frontend = FrenchFrontend(espeak_data_parent)
            self.sessions = {name: ort.InferenceSession(str(bundle/(name+'.onnx')),
                sess_options=_session_options(), providers=['CPUExecutionProvider'])
                for name in ('text','prosody','decoder')}
        except BaseException:
            self.close()
            raise

    def _run(self, name, values, cancelled):
        if cancelled():
            return None
        options = ort.RunOptions(); finished = threading.Event()
        def monitor():
            while not finished.wait(.01):
                if cancelled():
                    options.terminate = True
                    return
        watcher = threading.Thread(target=monitor, daemon=True, name='ParadisCancel')
        watcher.start()
        try:
            try:
                result = self.sessions[name].run(None, values, options)
            except Exception:
                if cancelled():
                    return None
                raise
            if cancelled():
                return None
            if not all(np.isfinite(value).all() for value in result):
                raise ValueError('Nonfinite Paradis graph output')
            return result
        finally:
            finished.set(); watcher.join()

    def _segments(self, text, cancelled):
        for initial in text_chunks(text, cancel_check=cancelled):
            pending = [initial]
            while pending:
                if cancelled(): return
                chunk = pending.pop()
                phones = self.frontend(chunk)
                if len(phones)>400:
                    boundaries = [m.start() for m in re.finditer(r'\s+', chunk)]
                    if not boundaries:
                        raise ValueError('One word exceeds the Paradis phoneme limit; text was not truncated')
                    cut = min(boundaries, key=lambda x:abs(x-len(chunk)/2))
                    pending.extend([chunk[cut:].strip(), chunk[:cut].strip()])
                    continue
                unknown = set(phones)-self.vocab.keys()
                if unknown:
                    raise ValueError('Unsupported Paradis phonemes: '+repr(sorted(unknown)))
                if phones:
                    yield chunk, phones

    def stream(self, text, cancel_check=None, speaker=None):
        if speaker is not None and int(speaker) != 0:
            raise ValueError('Paradis has one fixed voice')
        cancelled = cancel_check or (lambda: False)
        for chunk, phones in self._segments(text, cancelled):
            if cancelled(): return
            values = self._run('text', {'input_ids':np.asarray([[0,*[self.vocab[c] for c in phones],0]], dtype=np.int64)}, cancelled)
            if values is None: return
            durations, prosody, features = values
            counts = np.maximum(1, np.rint(durations[0])).astype(np.int64)
            frames = int(counts.sum())
            if not 1<=frames<=4096: raise ValueError('Paradis duration budget exceeded')
            tokens = np.repeat(np.arange(len(counts)), counts)
            values = self._run('prosody', {'expanded':np.ascontiguousarray(prosody[:,:,tokens], dtype=np.float32)}, cancelled)
            if values is None: return
            f0, noise = values
            source = harmonic_source(f0, self.source)
            values = self._run('decoder', {'features':np.ascontiguousarray(features[:,:,tokens], dtype=np.float32),
                'f0':f0, 'noise':noise, 'source':source}, cancelled)
            if values is None: return
            audio = values[0][0]
            if len(audio)!=frames*600: raise ValueError('Paradis decoder length mismatch')
            phase = replace(self.settings, upper_soften_db=0.)
            audio = process_audio(audio, source=source.reshape(-1), f0=f0.reshape(-1), settings=phase)
            if cancelled(): return
            audio = soften_audio(audio, upper_db=self.settings.upper_soften_db)
            if not np.isfinite(audio).all(): raise ValueError('Nonfinite Paradis audio')
            if cancelled(): return
            yield (np.clip(audio,-1,1)*32767).astype('<i2').tobytes()

    def close(self):
        self.sessions.clear()
        if self.frontend is not None:
            self.frontend.close(); self.frontend = None
