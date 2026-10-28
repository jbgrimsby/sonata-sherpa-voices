# coding: utf-8
"""Native Misaki phonemization plus direct ONNX inference for distilled Kokoro."""
import ctypes
import json
import os
from pathlib import Path

import numpy as np
import onnxruntime as ort


class KokoroMisakiEngine:
    def __init__(self, config_path):
        self.config_path = Path(config_path).resolve()
        root = self.config_path.parent
        config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.sample_rate = int(config.get("sample_rate") or 24000)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(
            os.fspath(root / config.get("model", "model.onnx")),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        metadata = self.session.get_modelmeta().custom_metadata_map
        model_config = json.loads(metadata.get("kokoro_config") or "{}")
        vocab = model_config.get("vocab") or self._load_tokens(root / config.get("tokens", "tokens.txt"))
        self.vocab = {str(key): int(value) for key, value in vocab.items()}
        if not self.vocab:
            raise RuntimeError("The Kokoro model has no usable vocabulary")
        # Paradee embeds its one voice in the graph; existing 7M Kokoro still
        # requires its external style pack. Never substitute one for the other.
        self.fixed_voice = bool(config.get("fixed_voice", False))
        self.voice = None if self.fixed_voice else self._load_voice(root / config.get("voices", "voices.bin"))
        phonemizer = root / config.get("phonemizer", "sonata-misaki.dll")
        if not phonemizer.is_file():
            phonemizer = Path(__file__).with_name("sonata-misaki.dll")
        self._phonemizer = ctypes.CDLL(os.fspath(phonemizer))
        self._phonemizer.SonataMisakiPhonemizeUtf8.argtypes = [ctypes.c_char_p]
        self._phonemizer.SonataMisakiPhonemizeUtf8.restype = ctypes.c_void_p
        self._phonemizer.SonataMisakiFree.argtypes = [ctypes.c_void_p]

    @staticmethod
    def _load_tokens(path):
        result = {}
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            token, separator, value = line.rpartition(" ")
            if separator:
                try:
                    result[token] = int(value)
                except ValueError:
                    pass
        return result

    @staticmethod
    def _load_voice(path):
        values = np.fromfile(path, dtype="<f4")
        if values.size < 510 * 256 or values.size % 256:
            raise RuntimeError("The Kokoro speaker pack has an unexpected size")
        return values.reshape((-1, 1, 256))

    def close(self):
        self.session = None
        self._phonemizer = None

    def phonemize(self, text):
        pointer = self._phonemizer.SonataMisakiPhonemizeUtf8(str(text).encode("utf-8"))
        if not pointer:
            raise RuntimeError("The native Misaki frontend failed")
        try:
            return ctypes.string_at(pointer).decode("utf-8")
        finally:
            self._phonemizer.SonataMisakiFree(pointer)

    def generate(self, text, speed=1.0):
        phonemes = self.phonemize(text)
        ids = [self.vocab[ch] for ch in phonemes if ch in self.vocab]
        if not ids:
            return b""
        ids = ids[:510]
        inputs = {
            "input_ids": np.asarray([[0, *ids, 0]], dtype=np.int64),
            "speed": np.asarray([float(speed)], dtype=np.float32),
        }
        if not self.fixed_voice:
            inputs["style"] = np.asarray(self.voice[len(ids) - 1], dtype=np.float32)
        audio = self.session.run(None, inputs)[0]
        audio = np.clip(np.asarray(audio).reshape(-1).astype(np.float32), -1.0, 1.0)
        return (audio * 32767.0).astype("<i2").tobytes()
