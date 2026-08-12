# coding: utf-8

# This file is covered by the GNU General Public License.

"""Native helper engine for embedded-vocoder Mixer-TTS ONNX voices."""

import ctypes
import os
from pathlib import Path

import numpy as np
import onnxruntime as ort


_AUDIO_OUTPUT_SYNCHRONOUS = 2
_INITIALIZE_DONT_EXIT = 0x8000
_CHARS_UTF8 = 1
_IPA = 2
_SEPARATOR = ord("|") << 8


class MixerTTSEngine:
    def __init__(self, config_path, espeak_dll, espeak_data_parent):
        import json

        self.voice_path = Path(config_path).resolve()
        config = json.loads(self.voice_path.read_text(encoding="utf-8"))
        self._split_engine = None
        if config.get("pipeline") == "arabic_split":
            from sonata_helper_fastpitch import FastPitchEngine

            self._split_engine = FastPitchEngine(self.voice_path)
            self.sample_rate = self._split_engine.sample_rate
            self.language = str(config.get("lang") or "ar")
            return
        model_path = self.voice_path.parent / config.get("model", "model.onnx")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(
            os.fspath(model_path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        metadata = self.session.get_modelmeta().custom_metadata_map
        symbols = metadata.get("symbols")
        if not symbols:
            raise RuntimeError("The Mixer-TTS model has no symbols metadata")
        if metadata.get("output_type", "mel") != "audio":
            raise RuntimeError("Mixer-TTS requires an embedded-vocoder audio model")
        self.symbols_to_id = {symbol: index for index, symbol in enumerate(symbols)}
        self.sample_rate = int(metadata.get("sample_rate") or config.get("sample_rate") or 22050)
        self.language = str(metadata.get("phonemizer_language") or config.get("lang") or "en-us")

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
            _AUDIO_OUTPUT_SYNCHRONOUS, 300, os.fsencode(espeak_data_parent), _INITIALIZE_DONT_EXIT
        )
        if rate <= 0:
            raise RuntimeError(f"eSpeak initialization failed with code {rate}")
        if self._espeak.espeak_SetVoiceByName(self.language.encode("utf-8")) != 0:
            raise RuntimeError(f"eSpeak has no voice for {self.language}")

    def close(self):
        if self._split_engine is not None:
            self._split_engine = None
            return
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

    def generate(self, text, speaker=0):
        if self._split_engine is not None:
            return self._split_engine.generate(text, speaker=speaker)
        ipa = self._phonemize(text)
        token_ids = np.asarray(
            [[self.symbols_to_id[ch] for ch in f" {ipa} " if ch in self.symbols_to_id]],
            dtype=np.int64,
        )
        if token_ids.shape[1] == 0:
            return b""
        output = self.session.run(None, {
            "token_ids": token_ids,
            "pace": np.asarray([1.0], dtype=np.float32),
            "speaker": np.asarray([int(speaker)], dtype=np.int32),
            "emotion": np.asarray([0], dtype=np.int32),
            "pitch_mul": np.asarray([1.0], dtype=np.float32),
            "pitch_add": np.asarray([0.0], dtype=np.float32),
        })[0]
        audio = np.clip(np.asarray(output).reshape(-1).astype(np.float32), -1.0, 1.0)
        return (audio * 32767.0).astype("<i2").tobytes()
