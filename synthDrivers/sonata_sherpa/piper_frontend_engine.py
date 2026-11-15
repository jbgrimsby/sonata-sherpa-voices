"""Piper-specific Japanese, Thai and Lithuanian frontend/ONNX bridge.

Runs only in Sonata's helper, using exact upstream Piper phonemes and framing.
Shared language data/dependencies are pinned and installed by the Voice Manager.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sys
import threading
from functools import lru_cache
import unicodedata

import numpy as np
import onnxruntime as ort

from _piper_hebrew.phoneme_ids import phonemes_to_ids
from piper_hebrew_engine import _session_options, text_chunks

_FRONTEND_LOCK = threading.RLock()


def _verified(path, expected):
    if not path.is_file() or not expected:
        raise ValueError("Piper asset is missing or has no checksum: " + path.name)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("Piper asset checksum mismatch: " + path.name)
    return path


def _asset(root, config, key):
    path = (root/config[key]).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Piper model asset escapes the voice folder")
    return _verified(path, config.get(key+"_sha256"))


class PiperFrontendEngine:
    def __init__(self, config_path, espeak_data_parent=None):
        root = Path(config_path).resolve().parent
        config = json.loads(Path(config_path).read_text(encoding="utf-8"))
        if config.get("pipeline") != "piper_native":
            raise ValueError("An explicit native Piper pipeline is required")
        model = _asset(root, config, "model")
        model_config = json.loads(_asset(root, config, "model_config").read_text(encoding="utf-8"))
        self.kind = model_config.get("phoneme_type")
        if self.kind not in ("text", "espeak", "japanese", "thai", "lithuanian", "pinyin") or self.kind != config.get("phoneme_type"):
            raise ValueError("Piper frontend does not match this voice")
        self.id_map = model_config["phoneme_id_map"]
        if any(self.id_map.get(k) != [v] for k,v in (("_",0),("^",1),("$",2))):
            raise ValueError("Unsupported Piper framing")
        self.sample_rate = int(model_config["audio"]["sample_rate"])
        self.speakers = {int(k):str(v) for k,v in config["speakers"].items()}
        self.default_speaker = int(config.get("default_speaker", 0))
        inference = model_config.get("inference", {})
        self.scales = np.asarray([inference.get("noise_scale", .667), inference.get("length_scale", 1), inference.get("noise_w", .8)], dtype=np.float32)
        if not np.isfinite(self.scales).all() or (self.scales < 0).any() or self.scales[1] <= 0:
            raise ValueError("Invalid Piper inference scales")
        assets = (root/config["piper_frontend_path"]).resolve() if self.kind not in ("espeak", "text") else None
        manifest = {"files": {}}
        if assets is not None:
            _verified(assets/"frontend-files.json", config.get("piper_frontend_sha256"))
            manifest = json.loads((assets/"frontend-files.json").read_text(encoding="utf-8"))
            if manifest.get("language") != self.kind or not manifest.get("files"):
                raise ValueError("Piper frontend asset manifest does not match")
        for name, expected in manifest["files"].items():
            relative = PurePosixPath(name)
            if relative.is_absolute() or ".." in relative.parts or "\\" in name or ":" in name:
                raise ValueError("Unsafe Piper frontend manifest")
            _verified(assets/name, expected)
        with _FRONTEND_LOCK:
            if self.kind == "pinyin":
                runtime = str(assets/"runtime")
                if runtime not in sys.path:
                    sys.path.insert(0, runtime)
                from _piper_frontends.phonemize_chinese import ChinesePhonemizer
                self.phonemizer = ChinesePhonemizer(assets)
            elif self.kind == "japanese":
                from _piper_frontends.phonemize_japanese import JapanesePhonemizer
                runtime = str(assets/"runtime")
                if runtime not in sys.path:
                    sys.path.insert(0, runtime)
                # The wheel includes its dictionary. No runtime download or
                # optional neural accent model is enabled.
                self.phonemizer = JapanesePhonemizer(use_marine=False)
            elif self.kind == "thai":
                from _piper_frontends import tltk_core
                from _piper_frontends.phonemize_thai import ThaiPhonemizer
                from _piper_frontends.thai_runtime import CachedRegex
                tltk_core.re = CachedRegex
                tltk_core.initial(assets)
                self.phonemizer = ThaiPhonemizer(expand_numbers=False)
            elif self.kind == "lithuanian":
                from _piper_frontends.phonemize_lithuanian import LithuanianPhonemizer
                if not espeak_data_parent:
                    raise RuntimeError("The Lithuanian frontend needs NVDA's eSpeak data")
                self.phonemizer = LithuanianPhonemizer(
                    dictionary_path=assets/"lt_kirciai.tsv", letters_path=assets/"lt_raides.tsv",
                    vocatives_path=assets/"lt_kreipiniai.tsv", espeak_data_dir=Path(espeak_data_parent)/"espeak-ng-data")
            elif self.kind == "espeak":
                from _piper_frontends.phonemize_espeak import EspeakPhonemizer
                if not espeak_data_parent:
                    raise RuntimeError("The Piper frontend needs NVDA's eSpeak data")
                self.phonemizer = EspeakPhonemizer(Path(espeak_data_parent)/"espeak-ng-data")
                self.espeak_voice = model_config["espeak"]["voice"]
                self.vowel_clusters = model_config.get("vowel_clusters")
            else:
                if config.get("catalog_id") != "vits-piper-uk_UA-ukrainian_tts-medium":
                    raise ValueError("The text frontend requires an explicitly validated model contract")
                self.phonemizer = None
        self._phonemes = lru_cache(maxsize=512)(self._phonemize)
        try:
            self.session = ort.InferenceSession(os.fspath(model), sess_options=_session_options(), providers=["CPUExecutionProvider"])
            self.input_names = {item.name for item in self.session.get_inputs()}
            if self.input_names not in ({"input","input_lengths","scales"}, {"input","input_lengths","scales","sid"}):
                raise ValueError("Unsupported Piper acoustic graph inputs")
        except BaseException:
            self.close()
            raise

    def stream(self, text, cancel_check=None, speaker=None):
        selected = self.default_speaker if speaker is None else int(speaker)
        if selected not in self.speakers:
            raise ValueError("Requested Piper speaker is unavailable")
        cancelled = cancel_check or (lambda: False)
        if self.kind == "thai":
            from _piper_frontends.thai_runtime import text_chunks as chunks
        else:
            chunks = text_chunks
        for chunk in chunks(text, cancel_check=cancelled):
            if cancelled():
                return
            with _FRONTEND_LOCK:
                phoneme_chunks = (self.phonemizer.phonemize(chunk, cancel_check=cancelled)
                                  if self.kind == "pinyin" else self._phonemes(chunk))
            if cancelled():
                return
            if not phoneme_chunks and any(ch.isalpha() for ch in chunk):
                raise ValueError("Piper frontend produced no phonemes for spoken text")
            for phonemes in phoneme_chunks:
                if cancelled():
                    return
                if any(p not in self.id_map for p in phonemes):
                    raise ValueError("Piper frontend emitted a phoneme outside its model vocabulary")
                if self.kind == "pinyin":
                    from _piper_frontends.phonemize_chinese import phonemes_to_ids as chinese_ids
                    ids = chinese_ids(phonemes, self.id_map)
                else:
                    ids = phonemes_to_ids(phonemes, self.id_map)
                feed = {"input": np.asarray([ids], dtype=np.int64), "input_lengths": np.asarray([len(ids)], dtype=np.int64), "scales": self.scales}
                if "sid" in self.input_names:
                    feed["sid"] = np.asarray([selected], dtype=np.int64)
                audio = np.asarray(self.session.run(None, feed)[0], dtype=np.float32).reshape(-1)
                if cancelled():
                    return
                if not np.isfinite(audio).all():
                    raise ValueError("Piper graph returned nonfinite audio")
                if audio.size:
                    yield (np.clip(audio,-1,1)*32767).astype("<i2").tobytes()

    def _phonemize(self, chunk):
        if self.kind == "text":
            # This model's alphabet is lowercase Cyrillic plus NFD marks.
            # Python lower() handles Cyrillic; byte-wise C tolower does not.
            return [list(unicodedata.normalize("NFD", chunk.lower()))]
        return (self.phonemizer.phonemize(self.espeak_voice, chunk, self.vowel_clusters)
                if self.kind == "espeak" else self.phonemizer.phonemize(chunk))

    def close(self):
        self._phonemes.cache_clear()
        self.session = None
        espeak = self.phonemizer if self.kind == "espeak" else getattr(self.phonemizer,"espeak",None)
        if espeak is not None:
            espeak.close()
        self.phonemizer = None
