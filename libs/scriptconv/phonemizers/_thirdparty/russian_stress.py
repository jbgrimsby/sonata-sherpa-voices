"""Compact Russian stress placement for the Vosk-TTS frontend.

Adapted from TigreGotico/stressonnx's Silero backend (Apache-2.0) and
the Silero stress models (MIT).  This local-only adapter deliberately accepts
an already-installed model directory and never downloads files at runtime.
"""
import gzip
import json
import re
import threading
import unicodedata
from pathlib import Path

import numpy as np
import onnxruntime as ort

_VOWELS = "аоуыэиеяёю"
_SPLIT = re.compile(r'([\s.,!?;:<>=()/\\«»„“”"…—–%№*@\[\]{}0-9]+)')
_CLEAN = re.compile(r"[^А-Яа-яёЁ]")
_CLITICS = frozenset({"то", "нибудь", "либо", "таки", "ка"})


def _load_gzip_map(path, columns):
    result = {}
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            fields = line.rstrip("\n").split("\t")
            if len(fields) == columns:
                result[fields[0]] = tuple(int(x) for x in fields[1:])
    return result


def _load_gzip_set(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return {line for line in stream.read().split("\n") if line}


def _lower_same_length(text):
    return "".join(c.lower() if len(c.lower()) == 1 else c.lower()[0] for c in text)


class RussianStressor:
    """Place ``+`` before stressed Russian vowels using compact ONNX data."""

    REQUIRED = (
        "accentor.onnx", "embedding.npy", "ngram_dict.txt.gz",
        "exceptions.txt.gz", "skip_stress_words.txt.gz",
        "skip_yo_words.txt.gz", "meta.json",
    )

    def __init__(self, model_dir):
        self.root = Path(model_dir)
        missing = [name for name in self.REQUIRED if not (self.root / name).is_file()]
        if missing:
            raise FileNotFoundError("Russian stress model is incomplete: " + ", ".join(missing))
        self._loaded = False
        self._lock = threading.Lock()

    def _ensure_loaded(self):
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            meta = json.loads((self.root / "meta.json").read_text(encoding="utf-8"))
            self._embedding = np.load(self.root / "embedding.npy").astype(np.float32)
            grams = _load_gzip_map(self.root / "ngram_dict.txt.gz", 2)
            self._ngrams = {key: value[0] for key, value in grams.items()}
            self._unknown = self._ngrams["UNK"]
            self._exceptions = _load_gzip_map(self.root / "exceptions.txt.gz", 3)
            self._skip_stress = _load_gzip_set(self.root / "skip_stress_words.txt.gz")
            self._skip_yo = _load_gzip_set(self.root / "skip_yo_words.txt.gz")
            self._vowels = meta.get("vowels", _VOWELS)
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            options.inter_op_num_threads = 1
            self._session = ort.InferenceSession(
                str(self.root / "accentor.onnx"), sess_options=options,
                providers=["CPUExecutionProvider"],
            )
            self._loaded = True

    @staticmethod
    def _word_ngrams(word):
        padded = "<" + word + ">"
        return [padded[start:start + size]
                for size in range(1, len(word) + 3)
                for start in range(len(padded) - size + 1)]

    def _tokenize(self, text):
        raw, clean, predict = [], [], []
        for word in _SPLIT.split(text):
            parts = word.split("-")
            tokens = parts if len(parts) == 1 else [p + "-" for p in parts[:-1]] + [parts[-1]]
            for index, token in enumerate(tokens):
                key = _CLEAN.sub("", token.lower())
                masked = len(parts) > 1 and index == len(tokens) - 1 and parts[-1] in _CLITICS
                raw.append(token); clean.append(key); predict.append(bool(key) and not masked)
        return raw, clean, predict

    def _predict(self, words):
        indices = [i for i, word in enumerate(words) if word]
        stress = np.zeros(len(words), dtype=np.int64)
        stress_prob = np.zeros(len(words), dtype=np.float32)
        yo = np.zeros(len(words), dtype=np.int64)
        yo_prob = np.zeros(len(words), dtype=np.float32)
        if not indices:
            return stress, stress_prob, yo, yo_prob
        pooled = np.zeros((len(indices), self._embedding.shape[1]), dtype=np.float32)
        for row, index in enumerate(indices):
            ids = [self._ngrams[g] for g in self._word_ngrams(words[index]) if g in self._ngrams]
            pooled[row] = self._embedding[ids or [self._unknown]].mean(axis=0)
        outputs = self._session.run(None, {"pooled": pooled})
        for target, logits in ((stress, outputs[0]), (yo, outputs[1])):
            shifted = logits - logits.max(axis=1, keepdims=True)
            probabilities = np.exp(shifted); probabilities /= probabilities.sum(axis=1, keepdims=True)
            selected = probabilities.argmax(axis=1)
            probability_target = stress_prob if target is stress else yo_prob
            for row, index in enumerate(indices):
                target[index] = selected[row]
                probability_target[index] = probabilities[row, selected[row]]
        return stress, stress_prob, yo, yo_prob

    def __call__(self, text):
        self._ensure_loaded()
        raw, clean, needed = self._tokenize(text)
        stress, stress_prob, yo, yo_prob = self._predict(clean)
        marks, yo_marks, offset = [], [], 0
        for index, (word, key, use) in enumerate(zip(raw, clean, needed)):
            start = offset; offset += len(word)
            if not use or "\u0301" in unicodedata.normalize("NFD", word):
                continue
            lower = _lower_same_length(word)
            base = key.replace("ё", "е")
            if "ё" in lower:
                if base not in self._skip_stress:
                    marks.extend(start + i for i, char in enumerate(lower) if char == "ё")
                continue
            if key in self._exceptions:
                stress_pos, yo_pos = self._exceptions[key]
                if 0 <= yo_pos < len(word) and lower[yo_pos] == "е":
                    yo_marks.append(start + yo_pos)
                if 0 <= stress_pos < len(word) and lower[stress_pos] in self._vowels:
                    marks.append(start + stress_pos)
                continue
            vowel_positions = [i for i, char in enumerate(lower) if char in self._vowels]
            if not vowel_positions:
                continue
            ordinal = int(stress[index])
            stress_pos = vowel_positions[ordinal] if ordinal < len(vowel_positions) else None
            if len(vowel_positions) == 1:
                stress_pos = vowel_positions[0]
            if stress_pos is not None and (len(vowel_positions) == 1 or
                    (stress_prob[index] > 0.5 and base not in self._skip_stress)):
                marks.append(start + stress_pos)
                ye_positions = [i for i, char in enumerate(lower) if char == "е"]
                yo_ordinal = int(yo[index]) - 1
                if (yo_prob[index] > 0.5 and base not in self._skip_yo and
                        0 <= yo_ordinal < len(ye_positions) and ye_positions[yo_ordinal] == stress_pos):
                    yo_marks.append(start + stress_pos)
        chars = list(text)
        for index in yo_marks:
            if chars[index] in "еЕ":
                chars[index] = "ё" if chars[index] == "е" else "Ё"
        for index in sorted(marks, reverse=True):
            chars.insert(index, "+")
        return "".join(chars)
