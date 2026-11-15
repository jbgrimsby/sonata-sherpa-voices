"""Exact Piper Hebrew frontend and acoustic-ID path in the existing helper.

GPL-3.0-or-later. Upstream notices are in _piper_hebrew/NOTICE.txt.
No model is provisioned here: the normal Voice Manager installs pinned files.
"""

import hashlib
import json
import os
import re
from pathlib import Path

import numpy as np
import onnxruntime as ort

from _piper_hebrew.phoneme_ids import phonemes_to_ids
from _piper_hebrew.phonemize_hebrew import HebrewPhonemizer
from text_boundaries import safe_cut


_BOUNDARY = re.compile(r"(?<=[.!?…])\s+")
_MAX_CHARS = 256


def _verified_file(root, config, key):
    name = config.get(key)
    expected = config.get(key + "_sha256")
    if not name or not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("The Hebrew voice has no pinned " + key)
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("The Hebrew voice asset is missing or outside its model folder")
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != expected:
        raise ValueError("The Hebrew voice asset checksum does not match: " + key)
    return path


def _session_options():
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    return options


def text_chunks(text, cancel_check=None):
    """Admit every bounded chunk before inference can emit a partial request."""
    cancelled = cancel_check or (lambda: False)
    chunks = []
    for sentence in _BOUNDARY.split(text):
        if cancelled():
            return []
        while len(sentence) > _MAX_CHARS:
            if cancelled():
                return []
            end = safe_cut(sentence, _MAX_CHARS)
            chunks.append(sentence[:end])
            sentence = sentence[end:].lstrip()
        if sentence.strip():
            chunks.append(sentence)
    return chunks


class HebrewPiperEngine:
    """Keep Hebrew-specific inference inside the existing Phoonnx helper slot."""

    def __init__(self, config_path):
        root = Path(config_path).resolve().parent
        config = json.loads(Path(config_path).read_text(encoding="utf-8"))
        if config.get("pipeline") != "piper_hebrew" or config.get("phoneme_type") != "hebrew":
            raise ValueError("An explicit Piper Hebrew pipeline is required")
        model_path = _verified_file(root, config, "model")
        model_config_path = _verified_file(root, config, "model_config")
        nakdimon_path = _verified_file(root, config, "nakdimon")
        model_config = json.loads(model_config_path.read_text(encoding="utf-8"))
        if model_config.get("phoneme_type") != "hebrew" or model_config.get("num_speakers") != 1:
            raise ValueError("Unsupported Hebrew model configuration")
        self.id_map = model_config.get("phoneme_id_map", {})
        values = list(self.id_map.values())
        if (len(self.id_map) != 166 or any(not isinstance(v, list) or len(v) != 1 or type(v[0]) is not int for v in values)
                or sorted(v[0] for v in values) != list(range(166))
                or any(self.id_map.get(key) != [value] for key, value in (("_", 0), ("^", 1), ("$", 2)))):
            raise ValueError("The Hebrew voice requires the exact 166-entry Piper ID contract")
        self.sample_rate = int(model_config.get("audio", {}).get("sample_rate") or 0)
        if self.sample_rate <= 0:
            raise ValueError("Invalid Hebrew sample rate")
        inference = model_config.get("inference", {})
        self.scales = np.asarray([inference.get("noise_scale", .667), inference.get("length_scale", 1.0), inference.get("noise_w", .8)], dtype=np.float32)
        if not np.isfinite(self.scales).all() or (self.scales < 0).any() or self.scales[1] <= 0:
            raise ValueError("Invalid Hebrew inference scales")
        self.phonemizer = HebrewPhonemizer(nakdimon_path, session_options=_session_options())
        self.session = ort.InferenceSession(os.fspath(model_path), sess_options=_session_options(), providers=["CPUExecutionProvider"])
        self.input_names = {item.name for item in self.session.get_inputs()}
        if self.input_names not in ({"input", "input_lengths", "scales"}, {"input", "input_lengths", "scales", "sid"}):
            self.close()
            raise ValueError("Unexpected Hebrew acoustic graph inputs")

    def stream(self, text, cancel_check=None):
        cancelled = cancel_check or (lambda: False)
        for chunk in text_chunks(text, cancel_check=cancelled):
            if cancelled():
                return
            # This frontend is not a Latin spelling engine or number expander.
            # Reject instead of silently dropping meaningful foreign characters.
            if any(char.isdecimal() or (char.isalpha() and not "\u0590" <= char <= "\u05ff") for char in chunk):
                raise ValueError("Hebrew frontend requires expanded Hebrew text; unsupported letters or digits remain")
            for phonemes in self.phonemizer.phonemize(chunk):
                if cancelled():
                    return
                if any(phoneme not in self.id_map for phoneme in phonemes):
                    raise ValueError("Hebrew frontend produced a phoneme absent from the model")
                ids = phonemes_to_ids(phonemes, self.id_map)
                feed = {"input": np.asarray([ids], dtype=np.int64), "input_lengths": np.asarray([len(ids)], dtype=np.int64), "scales": self.scales}
                if "sid" in self.input_names:
                    feed["sid"] = np.asarray([0], dtype=np.int64)
                audio = np.asarray(self.session.run(None, feed)[0], dtype=np.float32).reshape(-1)
                if cancelled():
                    return
                if not np.isfinite(audio).all():
                    raise ValueError("Hebrew acoustic graph returned nonfinite audio")
                if audio.size:
                    yield (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()

    def close(self):
        self.session = None
        self.phonemizer = None
