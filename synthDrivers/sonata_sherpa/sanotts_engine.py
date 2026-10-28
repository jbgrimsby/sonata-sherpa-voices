"""Small NumPy-only sanoTTS voice host for Sonata's helper process."""

import ctypes
import json
import os
from pathlib import Path
import re
import unicodedata

import numpy as np
from sanotts import Synthesizer, frontend, piper_g2p


_AUDIO_OUTPUT_SYNCHRONOUS = 2
_INITIALIZE_DONT_EXIT = 0x8000
_CHARS_UTF8 = 1
# Match phonemizer-fork's eSpeak mode exactly: IPA output, tie mode enabled,
# and U+0361 COMBINING DOUBLE INVERTED BREVE as the tie character.
_PHONEMES_IPA_WITH_TIES = 2 | 0x80 | (0x0361 << 8)


class SanoTTSEngine:
    def __init__(self, config_path, espeak_dll=None, espeak_data_parent=None):
        config_path = Path(config_path)
        config = json.loads(config_path.read_text(encoding="utf-8"))
        voice_dir = (config_path.parent / config.get("voice_dir", ".")).resolve()
        self._synth = Synthesizer(
            voice=str(config.get("sano_voice") or config.get("id") or voice_dir.name),
            voice_dir=voice_dir,
            piperlite_g2p="lexicon",
        )
        self.sample_rate = int(self._synth.sample_rate)
        self._espeak = None
        self._dll_directory = None

        # English, Indonesian, Vietnamese, and Chinese have lightweight native
        # front ends. Other PiperLite voices use NVDA's existing eSpeak NG
        # runtime, which is also the front end those voice models were trained
        # against. Nano voices never need eSpeak.
        if not self._synth.is_nano:
            try:
                piper_g2p.module_for(self._synth.phoneme_table, path="lexicon")
            except piper_g2p.PiperG2PError as error:
                if error.kind != "language":
                    raise
                self._initialize_espeak(espeak_dll, espeak_data_parent)

    def _initialize_espeak(self, dll_path, data_parent):
        dll_path = Path(dll_path) if dll_path else None
        data_parent = Path(data_parent) if data_parent else None
        if dll_path is None or not dll_path.is_file():
            raise RuntimeError("NVDA's eSpeak engine is unavailable")
        if data_parent is None or not (data_parent / "espeak-ng-data").is_dir():
            raise RuntimeError("NVDA's eSpeak language data is unavailable")
        self._dll_directory = os.add_dll_directory(os.fspath(dll_path.parent))
        library = ctypes.CDLL(os.fspath(dll_path))
        library.espeak_Initialize.argtypes = (
            ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int
        )
        library.espeak_Initialize.restype = ctypes.c_int
        library.espeak_SetVoiceByName.argtypes = (ctypes.c_char_p,)
        library.espeak_SetVoiceByName.restype = ctypes.c_int
        library.espeak_TextToPhonemes.argtypes = (
            ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_int
        )
        library.espeak_TextToPhonemes.restype = ctypes.c_char_p
        library.espeak_Terminate.argtypes = ()
        library.espeak_Terminate.restype = ctypes.c_int
        rate = library.espeak_Initialize(
            _AUDIO_OUTPUT_SYNCHRONOUS,
            300,
            os.fsencode(data_parent),
            _INITIALIZE_DONT_EXIT,
        )
        if rate <= 0:
            self._dll_directory.close()
            self._dll_directory = None
            raise RuntimeError(f"eSpeak initialization failed with code {rate}")
        voice = self._synth.phoneme_table.espeak_voice.replace("_", "-").casefold()
        result = library.espeak_SetVoiceByName(voice.encode("utf-8"))
        if result != 0 and "-" in voice:
            result = library.espeak_SetVoiceByName(
                voice.split("-", 1)[0].encode("utf-8")
            )
        if result != 0:
            library.espeak_Terminate()
            self._dll_directory.close()
            self._dll_directory = None
            raise RuntimeError(f"eSpeak has no voice for {voice}")
        self._espeak = library

    def _phonemize_espeak_chunk(self, text):
        encoded = str(text).strip().encode("utf-8") + b"\0"
        storage = ctypes.create_string_buffer(encoded)
        pointer = ctypes.c_void_p(ctypes.addressof(storage))
        parts = []
        while pointer.value:
            result = self._espeak.espeak_TextToPhonemes(
                ctypes.byref(pointer), _CHARS_UTF8, _PHONEMES_IPA_WITH_TIES
            )
            if not result:
                break
            part = result.decode("utf-8").rstrip()
            if part:
                parts.append(part)
        return " ".join(parts)

    def _native_espeak_ids(self, text):
        # phonemizer-fork hides punctuation from eSpeak and restores it after
        # each phonemized span. Reproduce that behavior so punctuation remains
        # in the exact Piper token stream without bundling the Python package.
        clean_text = str(text).strip()
        marks = re.escape(frontend.PUNCTUATION_MARKS)
        pattern = re.compile(rf"(\s*[{marks}]+\s*)+")
        pieces = []
        position = 0
        for match in pattern.finditer(clean_text):
            span = clean_text[position:match.start()]
            if span.strip():
                pieces.append(self._phonemize_espeak_chunk(span))
            pieces.append(match.group())
            position = match.end()
        tail = clean_text[position:]
        if tail.strip():
            pieces.append(self._phonemize_espeak_chunk(tail))
        phonemes = list(unicodedata.normalize("NFD", "".join(pieces).rstrip()))
        ids = frontend.phonemes_to_ids(phonemes, self._synth.phoneme_table)
        if len(ids) <= 3:
            raise RuntimeError("eSpeak produced no usable sanoTTS phonemes")
        return np.asarray(ids, dtype=np.int64)

    def generate(self, text, volume=100):
        if self._espeak is None:
            result = self._synth.synthesize(str(text))
        else:
            result = self._synth.synthesize_piper_ids(
                self._native_espeak_ids(text)
            )
        gain = max(0.0, min(2.0, float(volume) / 100.0))
        audio = np.asarray(result.audio, dtype=np.float32) * gain
        return (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()

    def close(self):
        if self._espeak is not None:
            try:
                self._espeak.espeak_Terminate()
            finally:
                self._espeak = None
        if self._dll_directory is not None:
            self._dll_directory.close()
            self._dll_directory = None
        self._synth = None
