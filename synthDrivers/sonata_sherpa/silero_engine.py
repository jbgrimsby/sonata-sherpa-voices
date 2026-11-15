"""Sonata bridge for separately installed, validated Silero ONNX bundles.

Model-specific adapted frontend code and optional transliteration dependencies
belong to the model bundle, not to Sonata's GPL runtime distribution.
"""
import hashlib
import functools
import importlib.util
import json
import re
from pathlib import Path
import sys
import threading
import unicodedata
import weakref

import numpy as np

_RUNTIMES = weakref.WeakValueDictionary()
_IMPORT_LOCK = threading.RLock()
_INDIC_SCRIPTS = {
    "hi": "Devanagari", "bn": "Bengali", "gu": "Gujarati",
    "kn": "Kannada", "ml": "Malayalam", "mni": "Bengali",
    "raj": "Devanagari", "ta": "Tamil", "te": "Telugu",
}


class UnsupportedInputError(ValueError):
    """The selected frontend cannot preserve this request's meaningful glyphs."""

    def __init__(self, message, codepoints=()):
        super().__init__(message)
        self.unsupported_codepoints = tuple(codepoints)


def _inside(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Silero bundle path escapes its model directory")
    return path


def _prepare_supported_letters(original, data, text, speaker, lang=None):
    """Recover only the retained frontend's false-empty alphabetic input.

    Some graph alphabets encode native vowels as punctuation-like internal
    tokens. The original ASCII/Cyrillic has-text regex excludes those tokens.
    Keep its successful feeds unchanged; do not relax filtering for arbitrary
    text, digits, marks or symbols, and never add a spoken context word.
    """
    try:
        return original(data, text, speaker) if lang is None else original(data, text, speaker, lang)
    except ValueError as error:
        if str(error) != "Original frontend has no supported text":
            raise
    unit = unicodedata.normalize("NFC", text.strip()).lower()
    if (not unit or len(unit) > 256 or not any(ch.isalpha() for ch in unit)
            or any(not (ch.isalpha() or ch == " ") for ch in unit) or data["phons"]
            or speaker == "random" or speaker not in data["speaker_to_id"]):
        raise ValueError("Original frontend has no supported text")
    candidate = unit
    if data["modern"]:
        extensions = data["ext_alph"] or {}
        language = lang or speaker.split("_")[0]
        if not {ch for ch in unit if ch.isalpha()} <= set(data["alphabet"]) and language in extensions:
            candidate = "".join(extensions[language].get(ch, ch) for ch in unit)
    # Check before the original frontend's destructive filter. Unknown input
    # may not become a valid sequence merely because some characters disappear.
    if not candidate or any(ch not in data["symbols"][3:] for ch in candidate):
        raise ValueError("Original frontend has no supported text")
    candidate = re.sub(r"\s+", " ", candidate).strip()
    if not data["modern"]:
        candidate = "".join(data["symb_ascii_dict"].get(ch, ch) for ch in candidate)
    token_text = data["sos"] + candidate + data["eos"]
    if any(ch not in data["symbol_to_id"] for ch in token_text):
        raise ValueError("Original frontend has no supported text")
    sequence = np.array([[data["symbol_to_id"][ch] for ch in token_text]], dtype=np.int64)
    return {"sequence": sequence,
            "speaker_ids": np.array([data["speaker_to_id"][speaker]], dtype=np.int64),
            "durs_rate": np.ones(sequence.shape, dtype=np.float32),
            "pitch_coefs": np.ones(sequence.shape, dtype=np.float32)}


class SileroEngine:
    def __init__(self, config_path):
        config_path = Path(config_path).resolve()
        self.config = json.loads(config_path.read_text(encoding="utf-8"))
        self.root = (config_path.parent / self.config.get("model_dir", ".")).resolve()
        self.language = self.config["language"].replace("_", "-").split("-")[0]
        self.sample_rate = 48000
        self.speakers = {int(k): str(v) for k, v in self.config["speakers"].items()}
        if not self.speakers or "random" in self.speakers.values():
            raise ValueError("Silero requires a nonempty fixed-voice table")
        runtime_path = _inside(self.root, "runtime.py")
        expected = self.config["runtime_sha256"]
        if len(expected) != 64 or hashlib.sha256(runtime_path.read_bytes()).hexdigest() != expected:
            raise ValueError("Silero runtime identity does not match its installed bundle")
        key = (str(self.root), expected, bool(self.config.get("lower_memory", True)))
        with _IMPORT_LOCK:
            self.runtime = _RUNTIMES.get(key)
            if self.runtime is None:
                spec = importlib.util.spec_from_file_location("sonata_model_silero_" + expected, runtime_path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                self.runtime = module.Runtime(self.root, lower_memory=key[2])
                self.runtime.prepare_data = functools.partial(_prepare_supported_letters, self.runtime.prepare_data)
                _RUNTIMES[key] = self.runtime
        available = self.runtime.data["speaker_to_id"]
        if any(name not in available for name in self.speakers.values()):
            raise ValueError("Silero voice configuration does not match the model")
        self._transliterate = None
        self._input_words = {}
        word_data = Path(__file__).with_name("_spokenWords") / "silero-input-words.json"
        alphabet = set(self.runtime.data.get("symbols", ""))
        if word_data.is_file() and "н" in alphabet and "n" not in alphabet:
            candidate = json.loads(word_data.read_text(encoding="utf-8")).get(self.language, {}).get("words", {})
            if all(set(value) <= alphabet for value in candidate.values()):
                self._input_words = candidate

    def prepare_text(self, text):
        # Preserve word boundaries before the original frontend's character filter.
        text = unicodedata.normalize("NFC", " ".join(str(text).split()))
        # Reviewed native spellings for this frontend's script. Unknown tokens
        # remain original input; this is deliberately not generic transliteration.
        if self._input_words:
            text = re.sub(r"[^\W\d_]+", lambda m: self._input_words.get(m[0].lower(), m[0]), text)
        if not self.config.get("indic_romanization"):
            return text
        script = _INDIC_SCRIPTS.get(self.language)
        if self.language == "mni" and any("\uabc0" <= ch <= "\uabff" for ch in text):
            # The retained romanizer has an explicit MeeteiMayek script map.
            # Manipuri also uses Bengali; choose the script actually supplied.
            script = "MeeteiMayek"
        if script is None:
            raise ValueError("No Silero ISO input mapping for this language")
        dependencies = _inside(self.root, "romanizer")
        if not dependencies.is_dir():
            raise RuntimeError("Silero's native-script romanizer is not installed")
        # Imports are scoped to this operation; do not replace other families'
        # dependency search path or install anything in NVDA's Python process.
        with _IMPORT_LOCK:
            old_path = list(sys.path)
            try:
                sys.path.insert(0, str(dependencies))
                if self._transliterate is None:
                    from aksharamukha import transliterate
                    self._transliterate = transliterate.process
                options = {"pre_options": ["TamilTranscribe"]} if self.language == "ta" else {}
                return self._transliterate(script, "ISO", text, **options)
            finally:
                sys.path[:] = old_path

    def validate_text(self, text, speaker=0):
        """Validate without inference, before the original frontend drops glyphs.

        Return the bridge-prepared input. Original successful frontend feeds
        stay unchanged; the alphabetic false-empty recovery retains exact
        supported tokens when the original has-text predicate rejects them.
        """
        try:
            name = self.speakers[int(speaker)]
        except (KeyError, TypeError, ValueError):
            raise ValueError("Requested Silero voice is unavailable") from None
        source = " ".join(str(text).split())
        original = unicodedata.normalize("NFC", source)
        if self.config.get("indic_romanization"):
            # Capture opaque original tokens before the language converter can
            # alter surrounding letters. These source symbols/private/unknown
            # units have no representation in this model's input alphabet.
            # Do not apply this shortcut to letters, marks or joiners: their
            # conversion can be contextual and must never be guessed backward.
            opaque_source = {ch for ch in original
                             if unicodedata.category(ch) in ("So", "Cn", "Co", "Cs")}
            supported_source = set(self.runtime.data["symbols"][3:]) if opaque_source else set()
            opaque = sorted(ord(ch) for ch in opaque_source if ch not in supported_source)
            if opaque:
                codes = ", ".join("U+%04X" % point for point in opaque)
                raise UnsupportedInputError(
                    "Selected Silero frontend cannot preserve original opaque tokens: " + codes,
                    opaque,
                )
        text = self.prepare_text(text)
        if not text:
            return text
        # A punctuation-only request needs no inference. Unsupported alphabetic
        # input remains an explicit model error, never a successful silent reply.
        meaningful = lambda ch: unicodedata.category(ch)[0] in "LMNS" or unicodedata.category(ch) in ("Cn", "Co", "Cs") or ch in ("\u200c", "\u200d")
        if not any(meaningful(ch) for ch in text):
            return text
        data = self.runtime.data
        candidate = text.lower()
        # Apply exactly the retained modern frontend's conditional extension
        # map before checking its filter alphabet. This is not transliteration.
        applied_extensions = {}
        if data["modern"]:
            extensions = data["ext_alph"] or {}
            language = name.split("_")[0]
            letters = {ch for ch in candidate if ch.isalpha()}
            if letters and not letters <= set(data["alphabet"]) and language in extensions:
                applied_extensions = extensions[language]
                candidate = "".join(applied_extensions.get(ch, ch) for ch in candidate)
        supported = set(data["symbols"][3:])
        lost = sorted({ord(ch) for ch in candidate if meaningful(ch) and ch not in supported})
        if lost:
            codes = ", ".join("U+%04X" % code for code in lost)
            original_codes = []
            covered = set()
            if text == original:
                for ch in original:
                    mapped = ''.join(applied_extensions.get(c, c) for c in ch.lower())
                    rejected = {ord(c) for c in mapped if meaningful(c) and c not in supported}
                    if rejected:
                        original_codes.append(ord(ch));covered.update(rejected)
            # Never infer original positions through transliteration/word aliases.
            if covered != set(lost):
                # A single source scalar owns its entire conversion, even when
                # the converter produces several tokens. This is direct source
                # provenance, not a guessed reverse map for mixed text. Keep the
                # exact supplied scalar rather than a normalized replacement.
                original_codes = [ord(source)] if len(source) == 1 else []
            raise UnsupportedInputError("Selected Silero frontend cannot preserve meaningful characters: " + codes, original_codes)
        try:
            self.runtime.prepare_data(data, text, name)
        except ValueError as error:
            if str(error) == "Original frontend has no supported text":
                raise UnsupportedInputError("Selected Silero frontend has no supported text") from None
            raise
        return text

    def generate(self, text, speaker=0):
        text = self.validate_text(text, speaker)
        if not any(unicodedata.category(ch)[0] in "LMNS" for ch in text):
            return b""
        name = self.speakers[int(speaker)]
        audio, _ = self.runtime.synthesize(text, name)
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        if not audio.size or not np.isfinite(audio).all():
            raise RuntimeError("Silero produced empty or nonfinite audio")
        return (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()

    def close(self):
        self.runtime = None
        self._transliterate = None
