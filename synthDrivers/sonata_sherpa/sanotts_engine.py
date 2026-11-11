"""Small NumPy-only sanoTTS voice host for Sonata's helper process."""

import json
import os
from pathlib import Path
import re
import unicodedata

from espeak_runtime import EspeakClient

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
        if dll_path is None or data_parent is None:
            raise RuntimeError("The paired eSpeak DLL and language data are unavailable")
        self._espeak = EspeakClient(
            dll_path, data_parent, self._synth.phoneme_table.espeak_voice, fallback=True
        )

    def _phonemize_espeak_chunk(self, text):
        return " ".join(part.rstrip() for part in self._espeak.phonemes(
            str(text).strip(), _PHONEMES_IPA_WITH_TIES
        ) if part.rstrip())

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
        client = getattr(self, "_espeak", None)
        if client is not None:
            client.close()
            self._espeak = None
        self._synth = None
