# coding: utf-8
"""Minimal OptiSpeech ONNX inference for Sonata's persistent helper."""

import json
import os
from pathlib import Path

from espeak_runtime import EspeakClient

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
        # A temporary client shares ownership with retained frontends, without
        # terminating their DLL when this request finishes.
        with EspeakClient(self.espeak_dll, self.espeak_data_parent,
                          self.language, fallback=True) as client:
            return " ".join(client.phonemes(text, _PHONEMES_IPA)).strip()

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
