"""Vaniq-Edge's pinned English VITS contract, hosted in the existing helper.

GPL-3.0-or-later. Cleaner/vocabulary provenance and upstream notices: _vaniq/NOTICE.txt.
No Torch or downloaded executable code. Number/letter expansion belongs to the
driver's shared text processing, not a second model-specific normalizer here.
"""
import ctypes
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import threading

import numpy as np
import onnxruntime as ort
from unidecode import unidecode

from _piper_frontends.phonemize_espeak import EspeakPhonemizer, ESPEAK_LOCK
from piper_frontend_engine import _asset
from piper_hebrew_engine import _session_options, text_chunks

# Exact order from Vaniq-Edge b44ba210/vits_core/text/symbols.py. Duplicate
# apostrophes intentionally retain upstream's last-ID-wins dictionary behavior.
SYMBOLS = ('_' + ';:,.!?¡¿—…"«»“” ' + 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'
           + "ɑɐɒæɓʙβɔɕçɗɖðʤəɘɚɛɜɝɞɟʄɡɠɢʛɦɧħɥʜɨɪʝɭɬɫɮʟɱɯɰŋɳɲɴøɵɸθœɶʘɹɺɾɻʀʁɽʂʃʈʧʉʊʋⱱʌɣɤʍχʎʏʑʐʒʔʡʕʢǀǁǂǃˈˌːˑʼʴʰʱʲʷˠˤ˞↓↑→↗↘'̩'ᵻ")
VOCABULARY = {symbol: index for index, symbol in enumerate(SYMBOLS)}
ABBREVIATIONS = tuple((re.compile(r'\b' + key + r'\.', re.I), value) for key, value in (
    ('mrs','misess'),('mr','mister'),('dr','doctor'),('st','saint'),('co','company'),
    ('jr','junior'),('maj','major'),('gen','general'),('drs','doctors'),('rev','reverend'),
    ('lt','lieutenant'),('hon','honorable'),('sgt','sergeant'),('capt','captain'),
    ('esq','esquire'),('ltd','limited'),('col','colonel'),('ft','fort')))
PUNCTUATION = re.compile(r'(\s*[;:,.!?¡¿—…"«»“”(){}\[\]]+\s*)+')


class VaniqEngine:
    def __init__(self, config_path, espeak_data_parent=None):
        self.session = self.phonemizer = None
        self._phonemes = lru_cache(maxsize=512)(self.phonemize)
        root = Path(config_path).resolve().parent
        config = json.loads(Path(config_path).read_text(encoding='utf-8'))
        if config.get('pipeline') != 'vaniq_vits' or not espeak_data_parent:
            raise ValueError('Vaniq requires its explicit pipeline and paired NVDA eSpeak data')
        model = _asset(root, config, 'model')
        model_config = json.loads(_asset(root, config, 'model_config').read_text(encoding='utf-8'))
        data = model_config['data']
        if data.get('sampling_rate') != 24000 or data.get('n_speakers') != 0 or data.get('add_blank') is not True:
            raise ValueError('Unsupported Vaniq acoustic configuration')
        self.sample_rate = 24000
        try:
            self.phonemizer = EspeakPhonemizer(Path(espeak_data_parent)/'espeak-ng-data')
            self.session = ort.InferenceSession(os.fspath(model), sess_options=_session_options(), providers=['CPUExecutionProvider'])
            expected = {'text':'tensor(int64)', 'text_lengths':'tensor(int64)',
                        'noise_scale':'tensor(float)', 'length_scale':'tensor(float)', 'noise_scale_w':'tensor(float)'}
            if {x.name:x.type for x in self.session.get_inputs()} != expected:
                raise ValueError('Unsupported Vaniq graph input contract')
        except BaseException:
            self.close()
            raise

    def phonemize(self, text):
        # Equivalent to english_cleaners2: ASCII transliteration, lowercase,
        # abbreviation expansion, eSpeak IPA+stress, punctuation restoration.
        text = unidecode(text).lower()
        for pattern, replacement in ABBREVIATIONS:
            text = pattern.sub(replacement, text)
        with ESPEAK_LOCK:
            dll = self.phonemizer._dll
            if dll.espeak_SetVoiceByName(b'en-us') != 0:
                raise RuntimeError('Vaniq needs the en-us eSpeak voice')
            function = dll.espeak_TextToPhonemes
            function.argtypes = (ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_int)
            function.restype = ctypes.c_char_p
            result = []
            position = 0
            for match in PUNCTUATION.finditer(text):
                result.extend((self._ipa(text[position:match.start()], function), match.group()))
                position = match.end()
            result.append(self._ipa(text[position:], function))
        return re.sub(r'\s+', ' ', ''.join(result)).strip()

    @staticmethod
    def _ipa(text, function):
        if not text.strip():
            return text
        storage = ctypes.create_string_buffer(text.encode('utf-8') + b'\0')
        pointer = ctypes.c_void_p(ctypes.addressof(storage))
        parts = []
        while pointer.value:
            value = function(ctypes.byref(pointer), 1, (ord('_') << 8) | 2)
            if value:
                parts.append(value.decode('utf-8'))
        line = ' '.join(parts).strip().replace('\n', ' ').replace('  ', ' ')
        line = re.sub(r'_+', '_', line)
        line = re.sub(r'_ ', ' ', line)
        return ' '.join(word.strip().replace('_','') for word in line.split(' '))

    def stream(self, text, cancel_check=None, speaker=None):
        if speaker is not None and int(speaker) != 0:
            raise ValueError('Vaniq has one fixed voice')
        cancelled = cancel_check or (lambda: False)
        for chunk in text_chunks(text, cancel_check=cancelled):
            if cancelled():
                return
            phonemes = self._phonemes(chunk)
            # Match the original symbol filter (punctuation such as brackets
            # has no acoustic token); never use Piper BOS/EOS framing.
            ids = [VOCABULARY[symbol] for symbol in phonemes if symbol in VOCABULARY]
            if not ids:
                continue
            tokens = np.zeros((1, len(ids)*2+1), dtype=np.int64)
            tokens[0,1::2] = ids
            feed = {'text':tokens, 'text_lengths':np.asarray([tokens.shape[1]], dtype=np.int64),
                    'noise_scale':np.asarray([.333], dtype=np.float32),
                    'length_scale':np.asarray([1.0], dtype=np.float32),
                    'noise_scale_w':np.asarray([.8], dtype=np.float32)}
            options = ort.RunOptions()
            finished = threading.Event()
            def monitor():
                while not finished.wait(.01):
                    if cancelled():
                        options.terminate = True
                        return
            watcher = threading.Thread(target=monitor, name='VaniqCancel', daemon=True)
            watcher.start()
            try:
                if cancelled():
                    return
                try:
                    output = self.session.run(None, feed, options)[0]
                except Exception:
                    if cancelled() and options.terminate:
                        return
                    raise
            finally:
                finished.set()
                watcher.join()
            if cancelled():
                return
            audio = np.asarray(output, dtype=np.float32).reshape(-1)
            if not np.isfinite(audio).all():
                raise ValueError('Vaniq returned nonfinite audio')
            if audio.size:
                yield (np.clip(audio,-1,1)*32767).astype('<i2').tobytes()

    def close(self):
        self._phonemes.cache_clear()
        self.session = None
        if self.phonemizer is not None:
            self.phonemizer.close()
            self.phonemizer = None
