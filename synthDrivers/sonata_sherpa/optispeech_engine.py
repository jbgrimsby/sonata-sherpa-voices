# coding: utf-8
"""Minimal OptiSpeech ONNX inference for Sonata's persistent helper."""

import ctypes
import json
import os
from pathlib import Path

import numpy as np
import onnxruntime as ort


_INITIALIZE_DONT_EXIT = 0x8000
_AUDIO_OUTPUT_SYNCHRONOUS = 2
_CHARS_UTF8 = 1
_PHONEMES_IPA = 2


class OptiSpeechEngine:
    def __init__(self, config_path, espeak_dll, espeak_data_parent):
        config_path = Path(config_path)
        self.root = config_path.parent
        self.config = json.loads(config_path.read_text(encoding="utf-8"))
        model_config = json.loads(
            (self.root / self.config.get("model_config", "config.json")).read_text(
                encoding="utf-8"
            )
        )
        self.symbols = {
            str(symbol): int(token_id)
            for symbol, token_id in model_config["phoneme_id_map"].items()
        }
        self.sample_rate = int(
            self.config.get("sample_rate")
            or (model_config.get("audio") or {}).get("sample_rate")
            or 24000
        )
        self.language = str(self.config.get("lang") or "en-us")
        self.espeak_dll = Path(espeak_dll)
        self.espeak_data_parent = Path(espeak_data_parent)
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, min(4, os.cpu_count() or 1))
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            os.fspath(self.root / self.config.get("model", "model.onnx")),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )

    def _phonemize(self, text):
        if not self.espeak_dll.is_file():
            raise RuntimeError("NVDA's eSpeak engine is unavailable")
        if not (self.espeak_data_parent / "espeak-ng-data").is_dir():
            raise RuntimeError("The shared eSpeak language data is unavailable")
        dll_directory = os.add_dll_directory(os.fspath(self.espeak_dll.parent))
        library = ctypes.CDLL(os.fspath(self.espeak_dll))
        library.espeak_Initialize.argtypes = (
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
        )
        library.espeak_Initialize.restype = ctypes.c_int
        library.espeak_SetVoiceByName.argtypes = (ctypes.c_char_p,)
        library.espeak_SetVoiceByName.restype = ctypes.c_int
        library.espeak_TextToPhonemes.argtypes = (
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_int,
            ctypes.c_int,
        )
        library.espeak_TextToPhonemes.restype = ctypes.c_char_p
        library.espeak_Terminate.argtypes = ()
        library.espeak_Terminate.restype = ctypes.c_int
        initialized = False
        try:
            sample_rate = library.espeak_Initialize(
                _AUDIO_OUTPUT_SYNCHRONOUS,
                300,
                os.fsencode(self.espeak_data_parent),
                _INITIALIZE_DONT_EXIT,
            )
            if sample_rate <= 0:
                raise RuntimeError("eSpeak phonemizer initialization failed")
            initialized = True
            language = self.language.replace("_", "-").casefold()
            voice_result = library.espeak_SetVoiceByName(language.encode("utf-8"))
            if voice_result != 0 and "-" in language:
                voice_result = library.espeak_SetVoiceByName(
                    language.split("-", 1)[0].encode("utf-8")
                )
            if voice_result != 0:
                raise RuntimeError("eSpeak could not select the OptiSpeech language")
            encoded = str(text).encode("utf-8") + b"\0"
            storage = ctypes.create_string_buffer(encoded)
            pointer = ctypes.c_void_p(ctypes.addressof(storage))
            parts = []
            while pointer.value:
                result = library.espeak_TextToPhonemes(
                    ctypes.byref(pointer),
                    _CHARS_UTF8,
                    _PHONEMES_IPA,
                )
                if not result:
                    break
                part = result.decode("utf-8")
                if not part:
                    break
                parts.append(part)
            return " ".join(parts).strip()
        finally:
            if initialized:
                library.espeak_Terminate()
            dll_directory.close()

    def generate(self, text):
        phonemes = self._phonemize(text)
        unknown = sorted(set(phonemes) - set(self.symbols))
        if unknown:
            raise RuntimeError(
                "OptiSpeech received unsupported phonemes: "
                + " ".join(repr(value) for value in unknown)
            )
        ids = np.asarray(
            [[self.symbols[phoneme] for phoneme in phonemes]],
            dtype=np.int64,
        )
        outputs = self.session.run(
            None,
            {
                "x": ids,
                "x_lengths": np.asarray([ids.shape[1]], dtype=np.int64),
                # Native 1x. Sonata's established Sonic stage applies the
                # final NVDA rate and pitch uniformly across model families.
                "scales": np.asarray([1.0, 1.0, 1.0], dtype=np.float32),
            },
        )
        audio = np.asarray(outputs[0], dtype=np.float32).reshape(-1)
        return (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
