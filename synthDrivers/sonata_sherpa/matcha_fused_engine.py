# coding: utf-8

# This file is covered by the GNU General Public License.

"""Native helper engine for fused Matcha/WaveNeXt ONNX voices."""

import ctypes
import json
import os
import re
from pathlib import Path

import numpy as np
import onnxruntime as ort


_AUDIO_OUTPUT_SYNCHRONOUS = 2
_INITIALIZE_DONT_EXIT = 0x8000
_CHARS_UTF8 = 1
_IPA = 2
_SEPARATOR = ord("|") << 8
_SENTENCES = re.compile(r"(?<=[.!?…])\s+")


def _repair_key(value):
    """Repair mojibake found in the upstream exported vocabulary."""
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


class MatchaFusedEngine:
    def __init__(self, config_path, espeak_dll, espeak_data_parent):
        self.voice_path = Path(config_path).resolve()
        self.voice_dir = self.voice_path.parent
        self.metadata = json.loads(self.voice_path.read_text(encoding="utf-8"))
        model_config_path = self.voice_dir / self.metadata.get("model_config", "config.json")
        self.config = json.loads(model_config_path.read_text(encoding="utf-8"))
        model_path = self.voice_dir / self.metadata.get("model", "model.onnx")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(
            os.fspath(model_path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.sample_rate = int((self.config.get("audio") or {}).get("sample_rate") or 22050)
        inference = self.config.get("inference") or {}
        self.default_temperature = float(inference.get("temperature", 0.667))
        self.default_length_scale = float(inference.get("length_scale", 1.0))
        self.language = str(self.metadata.get("lang") or self.config.get("lang_code") or "ca")
        self.vocab = {
            _repair_key(str(key)): int(value)
            for key, value in (self.config.get("phoneme_id_map") or {}).items()
        }
        self.blank_id = int(self.vocab.get(str(self.config.get("blank") or "_"), 0))

        self.phoneme_type = str(
            self.metadata.get("phoneme_type")
            or self.config.get("phoneme_type")
            or "espeak"
        ).casefold()
        self._cotovia = None
        if self.phoneme_type == "cotovia":
            from pycotovia import Phonemizer

            self._cotovia = Phonemizer()
            return
        if self.phoneme_type == "graphemes":
            return

        self._dll_directory = os.add_dll_directory(os.fspath(Path(espeak_dll).parent))
        self._espeak = ctypes.CDLL(os.fspath(espeak_dll))
        self._espeak.espeak_Initialize.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int)
        self._espeak.espeak_Initialize.restype = ctypes.c_int
        self._espeak.espeak_SetVoiceByName.argtypes = (ctypes.c_char_p,)
        self._espeak.espeak_SetVoiceByName.restype = ctypes.c_int
        self._espeak.espeak_TextToPhonemes.argtypes = (
            ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_int
        )
        self._espeak.espeak_TextToPhonemes.restype = ctypes.c_char_p
        self._espeak.espeak_Terminate.argtypes = ()
        self._espeak.espeak_Terminate.restype = ctypes.c_int
        rate = self._espeak.espeak_Initialize(
            _AUDIO_OUTPUT_SYNCHRONOUS,
            300,
            os.fsencode(espeak_data_parent),
            _INITIALIZE_DONT_EXIT,
        )
        if rate <= 0:
            raise RuntimeError(f"eSpeak initialization failed with code {rate}")
        if self._espeak.espeak_SetVoiceByName(self.language.encode("utf-8")) != 0:
            raise RuntimeError(f"eSpeak has no voice for {self.language}")

    def close(self):
        espeak = getattr(self, "_espeak", None)
        if espeak is not None:
            try:
                espeak.espeak_Terminate()
            finally:
                self._espeak = None
        directory = getattr(self, "_dll_directory", None)
        if directory is not None:
            directory.close()
            self._dll_directory = None

    def _phonemize(self, text):
        if self._cotovia is not None:
            return self._cotovia.phonemize(str(text))
        if self.phoneme_type == "graphemes":
            return str(text)
        encoded = str(text).encode("utf-8", errors="ignore") + b"\0"
        buffer = ctypes.create_string_buffer(encoded)
        pointer = ctypes.c_void_p(ctypes.addressof(buffer))
        parts = []
        while pointer.value:
            result = self._espeak.espeak_TextToPhonemes(
                ctypes.byref(pointer), _CHARS_UTF8, _IPA | _SEPARATOR
            )
            if not result:
                break
            parts.append(result.decode("utf-8").replace("|", ""))
        return " ".join(part.strip() for part in parts if part.strip())

    def _ids(self, text):
        phonemes = self._phonemize(text)
        plain = [self.vocab[ch] for ch in phonemes if ch in self.vocab]
        ids = [self.blank_id] * (len(plain) * 2 + 1)
        ids[1::2] = plain
        return np.asarray([ids], dtype=np.int64)

    def generate(self, text, speaker=0, temperature=None, length_scale=None):
        ids = self._ids(text)
        feed = {
            "x": ids,
            "x_lengths": np.asarray([ids.shape[1]], dtype=np.int64),
            "scales": np.asarray([
                self.default_temperature if temperature is None else float(temperature),
                self.default_length_scale if length_scale is None else float(length_scale),
            ], dtype=np.float32),
        }
        if any(item.name == "spks" for item in self.session.get_inputs()):
            feed["spks"] = np.asarray([int(speaker)], dtype=np.int64)
        outputs = self.session.run(None, feed)
        signal = max((np.asarray(value) for value in outputs), key=lambda value: value.size)
        audio = np.clip(signal.reshape(-1).astype(np.float32), -1.0, 1.0)
        return (audio * 32767.0).astype("<i2").tobytes()

    def sentences(self, text):
        return [part.strip() for part in _SENTENCES.split(str(text)) if part.strip()]
